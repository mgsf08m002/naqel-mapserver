from datetime import datetime

from django.contrib import messages
from django.contrib.auth.models import User
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.html import format_html

from auth.access import EDITOR, MANAGER, SYSTEM_ADMIN, portal_api, portal_namespace, portal_page
from auth.identity import find_user_by_email
from auth.passwords import password_errors
from config.api_errors import json_api_error
from config.riyadh_time import start_of_previous_riyadh_month, start_of_riyadh_month
from config.ui_strings import t
from security.session_meta import end_sessions

from .models import PasswordChangeEvent, PasswordResetRequest, UserProfile
from .password_admin import (
    apply_admin_temporary_password,
    dismiss_password_reset_request,
    password_changes_this_month_count,
    pending_request_count,
)
from .presentation import (
    account_created_display,
    format_date,
    format_datetime,
    format_time,
    role_label,
)
from .user_accounts import (
    clean_identity,
    create_account,
    draft_user,
    has_work_history,
    set_full_name,
)

admin_page = portal_page(SYSTEM_ADMIN)
admin_api = portal_api(SYSTEM_ADMIN)

ASSIGNABLE_ROLES = (MANAGER, EDITOR)
PERMISSION_FIELDS = ("can_access_layer_uploader", "can_access_my_edits")


# ---------------------------------------------------------------- shared helpers


def _managed_user(request, admin_error_key: str, *, user_id=None) -> User | None:
    """
    The manager or editor this page works on, from the URL, the submitted id or an email search.

    Returns None, with a message where one helps, when there is nobody to work on.
    """
    lang = request.ui_language
    user_id = request.POST.get("user_id") or user_id
    if request.POST.get("intent") == "search_user":
        email = request.POST.get("search_email", "")
        if not email.strip():
            messages.error(request, t(lang, "msg_users_search_email_required"))
            return None
        user = find_user_by_email(email)
        missing_key = "msg_users_not_found_email"
    elif user_id:
        user = User.objects.filter(pk=user_id).first() if str(user_id).isdigit() else None
        missing_key = "msg_users_not_found"
    else:
        return None

    if user is None:
        messages.error(request, t(lang, missing_key))
        return None
    if user.is_superuser:
        messages.warning(request, t(lang, admin_error_key))
        return None
    UserProfile.objects.get_or_create(user=user)
    return user


def _user_details(user: User, lang: str) -> dict:
    return {
        "role_display": role_label(portal_namespace(user), lang),
        "account_created_display": account_created_display(user.profile, lang),
        "last_login_display": format_datetime(user.last_login, lang),
    }


def _show_errors(request, errors: list[str]) -> None:
    for error in errors:
        messages.error(request, error)


def _submitted_permissions(data) -> dict[str, bool]:
    return {field: data.get(field) == "on" for field in PERMISSION_FIELDS}


# ---------------------------------------------------------------- users


def _users_stat_trend(delta: int, lang: str) -> dict:
    """Month-over-month trend label for Users dashboard stat cards."""
    if delta > 0:
        return {"direction": "up", "label": f"+{delta}"}
    if delta < 0:
        return {"direction": "down", "label": str(delta)}
    return {"direction": "flat", "label": t(lang, "no_change")}


@admin_page
def users_view(request):
    """User statistics and the most recently active accounts."""
    lang = request.ui_language
    # Calendar month bounds in Asia/Riyadh (not UTC).
    this_month = {"date_joined__gte": start_of_riyadh_month()}
    last_month = {
        "date_joined__gte": start_of_previous_riyadh_month(),
        "date_joined__lt": start_of_riyadh_month(),
    }
    active_users = User.objects.filter(is_active=True)
    users_this_month = User.objects.filter(**this_month).count()
    joined_trend = _users_stat_trend(
        users_this_month - User.objects.filter(**last_month).count(), lang
    )
    active_trend = _users_stat_trend(
        active_users.filter(**this_month).count() - active_users.filter(**last_month).count(), lang
    )

    recent_users = []
    for user in User.objects.select_related("profile").order_by(
        F("last_login").desc(nulls_last=True), "-date_joined"
    )[:50]:
        full_name = user.get_full_name() or user.username
        recent_users.append(
            {
                "id": user.id,
                "full_name": full_name,
                "email": user.email,
                "role": role_label(portal_namespace(user), lang),
                "is_active": user.is_active,
                "is_superuser": user.is_superuser,
                "last_login_display": format_datetime(user.last_login, lang),
                "initial": (full_name or user.email or "?")[:1].upper(),
                "profile_image": _photo_url(user),
            }
        )

    return render(
        request,
        "system_admin/users.html",
        {
            "all_users_count": User.objects.count(),
            "active_users_count": active_users.count(),
            "users_this_month": users_this_month,
            "all_users_trend": joined_trend,
            "active_users_trend": active_trend,
            "users_this_month_trend": joined_trend,
            "recent_users": recent_users,
        },
    )


@admin_page
def add_user_view(request):
    lang = request.ui_language
    if request.method != "POST":
        return render(request, "system_admin/add_user.html")

    full_name, email, errors = clean_identity(request.POST, lang)
    role = request.POST.get("role")
    if role not in ASSIGNABLE_ROLES:
        errors.append(t(lang, "add_user_select_role"))
    user = draft_user(full_name, email)
    password = request.POST.get("password", "")
    errors += password_errors(
        password, request.POST.get("confirm_password", ""), user=user, lang=lang
    )
    if errors:
        _show_errors(request, errors)
        return render(request, "system_admin/add_user.html", {"submitted": request.POST})

    create_account(user, password, role=role, **_submitted_permissions(request.POST))
    messages.success(request, t(lang, "msg_users_added_as", role=role_label(role, lang)))
    return redirect("system_admin:add_user")


def _update_user(request, user: User, lang: str) -> list[str]:
    """Save the edit form. The account is signed out when its email changes or it is deactivated."""
    full_name, email, errors = clean_identity(request.POST, lang, owner=user)
    status = request.POST.get("account_status")
    role = request.POST.get("role")
    if status not in ("active", "inactive"):
        errors.append(t(lang, "msg_users_invalid_status"))
    if role not in ASSIGNABLE_ROLES:
        errors.append(t(lang, "add_user_select_role"))
    if errors:
        return errors

    email_changed = email != user.email
    set_full_name(user, full_name)
    user.email = email
    user.is_active = status == "active"
    user.save()
    if user.profile.role != role:
        user.profile.role = role
        user.profile.save(update_fields=["role", "updated_at"])
    if email_changed or not user.is_active:
        end_sessions(user)
    return []


@admin_page
def edit_user_view(request, user_id=None):
    lang = request.ui_language
    user = _managed_user(request, "msg_users_admin_cannot_edit_page", user_id=user_id)
    if user is None:
        return render(request, "system_admin/edit_user.html")

    if request.POST.get("intent") == "update_user":
        errors = _update_user(request, user, lang)
        if not errors:
            messages.success(request, t(lang, "msg_users_updated"))
            return redirect("system_admin:edit_user_selected", user_id=user.pk)
        _show_errors(request, errors)

    return render(
        request,
        "system_admin/edit_user.html",
        {"user_to_edit": user, "managed_profile": user.profile, **_user_details(user, lang)},
    )


@admin_page
def delete_user_view(request, user_id=None):
    """Delete an unused account. Accounts with work history can only be deactivated."""
    lang = request.ui_language
    user = _managed_user(request, "msg_users_admin_cannot_delete_page", user_id=user_id)
    if user is None:
        return render(request, "system_admin/delete_user.html")

    keep_account = has_work_history(user)
    intent = request.POST.get("intent")
    if intent == "deactivate_user":
        user.is_active = False
        user.save(update_fields=["is_active"])
        end_sessions(user)
        messages.success(request, t(lang, "msg_users_deactivated"))
        return redirect("system_admin:users")
    if intent == "delete_user" and not keep_account:
        user.delete()
        messages.success(request, t(lang, "msg_users_deleted"))
        return redirect("system_admin:users")

    return render(
        request,
        "system_admin/delete_user.html",
        {"user_to_delete": user, "keep_account": keep_account, **_user_details(user, lang)},
    )


@admin_page
def all_users_view(request):
    return render(request, "system_admin/all_users.html")


@admin_page
def view_user_view(request, user_id):
    return render(request, "system_admin/view_user.html", {"user_id": user_id})


def _photo_url(user: User) -> str:
    profile = getattr(user, "profile", None)
    return profile.profile_image.url if profile and profile.profile_image else ""


def _user_payload(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.get_full_name() or None,
        "is_active": user.is_active,
        "is_superuser": user.is_superuser,
        "role": portal_namespace(user),
        "profile_image": _photo_url(user) or None,
    }


@admin_api
def users_api_view(request):
    """All users for the All Users page."""
    lang = request.ui_language
    users = []
    for user in User.objects.select_related("profile").order_by("-date_joined"):
        profile = getattr(user, "profile", None)
        if profile and profile.account_creation_date:
            created = datetime.combine(
                profile.account_creation_date, profile.account_creation_time or datetime.min.time()
            )
        else:
            created = user.date_joined
        users.append(
            {
                **_user_payload(user),
                "created_display": format_datetime(created, lang),
                "last_login_display": format_datetime(user.last_login, lang),
            }
        )
    return JsonResponse({"success": True, "users": users})


@admin_api
def user_detail_api_view(request, user_id):
    lang = request.ui_language
    user = User.objects.select_related("profile").filter(pk=user_id).first()
    if user is None:
        return json_api_error(request, status=404, message_key="msg_users_not_found")
    profile = getattr(user, "profile", None)
    return JsonResponse(
        {
            "success": True,
            "user": {
                **_user_payload(user),
                "account_creation_date": format_date(
                    getattr(profile, "account_creation_date", None), lang, full=True
                ),
                "account_creation_time": format_time(
                    getattr(profile, "account_creation_time", None), lang
                ),
            },
        }
    )


# ---------------------------------------------------------------- passwords


@admin_page
def manage_passwords_view(request):
    return render(
        request,
        "system_admin/manage_passwords.html",
        {
            "pending_requests": pending_request_count(),
            "password_changes_this_month": password_changes_this_month_count(),
        },
    )


def _set_temporary_password(request, user: User, **kwargs) -> str:
    """Validate and apply the submitted temporary password. Returns it, or "" after showing errors."""
    lang = request.ui_language
    password = request.POST.get("new_password", "")
    errors = password_errors(
        password, request.POST.get("confirm_password", ""), user=user, lang=lang
    )
    if errors:
        _show_errors(request, errors)
        return ""
    apply_admin_temporary_password(
        target=user, new_password=password, changed_by=request.user, lang=lang, **kwargs
    )
    messages.success(request, t(lang, "msg_pwd_temp_set"))
    return password


@admin_page
def change_user_password_view(request):
    """Find a manager or editor and set a temporary password."""
    lang = request.ui_language
    user = _managed_user(request, "msg_users_admin_cannot_reset_page")
    if user is None:
        return render(request, "system_admin/change_password.html")

    temporary_password = ""
    if request.POST.get("intent") == "set_password":
        temporary_password = _set_temporary_password(
            request, user, source=PasswordChangeEvent.Source.ADMIN_DIRECT
        )
    return render(
        request,
        "system_admin/change_password.html",
        {
            "user_to_change": user,
            "role_display": role_label(portal_namespace(user), lang),
            "temporary_password": temporary_password,
            "pwd_success_copy": t(
                lang, "pwd_success_copy", name=user.get_full_name() or user.username
            ),
        },
    )


@admin_page
def password_requests_view(request):
    """Review forgot-password requests."""
    lang = request.ui_language
    context = {}

    if request.method == "POST":
        request_id = request.POST.get("request_id", "")
        reset_request = (
            PasswordResetRequest.objects.select_related("user__profile")
            .filter(
                pk=request_id if request_id.isdigit() else None,
                status=PasswordResetRequest.Status.PENDING,
            )
            .first()
        )
        intent = request.POST.get("intent")
        admin_note = request.POST.get("admin_note", "").strip()
        if reset_request is None:
            messages.error(request, t(lang, "msg_pwd_request_not_pending"))
        elif intent == "dismiss_request":
            dismiss_password_reset_request(
                reset_request=reset_request, dismissed_by=request.user, admin_note=admin_note
            )
            messages.success(request, t(lang, "msg_pwd_request_dismissed"))
        elif intent == "reset_password":
            user = reset_request.user
            temporary_password = _set_temporary_password(
                request,
                user,
                source=PasswordChangeEvent.Source.FORGOT_REQUEST,
                reset_request=reset_request,
                admin_note=admin_note,
            )
            if temporary_password:
                context["temporary_password"] = temporary_password
                context["pwd_resolved_copy"] = t(
                    lang, "pwd_req_resolved_copy", name=user.get_full_name() or user.username
                )
            else:
                context["active_request_id"] = reset_request.pk

    pending = list(
        PasswordResetRequest.objects.filter(
            status=PasswordResetRequest.Status.PENDING
        ).select_related("user__profile")
    )
    for item in pending:
        item.role_display = role_label(portal_namespace(item.user), lang)
        item.requested_display = format_datetime(item.requested_at, lang)
    context["pending_requests"] = pending
    context["pending_title"] = t(lang, "pwd_req_pending_title", count=len(pending))
    return render(request, "system_admin/password_requests.html", context)


# ---------------------------------------------------------------- permissions


@admin_page
def permissions_view(request):
    return render(request, "system_admin/permissions.html")


@admin_api
def permissions_api_view(request):
    """Managers and editors, and whether they hold any optional permission."""
    users = (
        User.objects.filter(is_superuser=False, profile__role__in=ASSIGNABLE_ROLES)
        .select_related("profile")
        .order_by("-date_joined")
    )
    return JsonResponse(
        {
            "success": True,
            "users": [
                {
                    "id": user.id,
                    "email": user.email,
                    "full_name": user.get_full_name() or None,
                    "role": user.profile.role,
                    "has_permissions": any(
                        getattr(user.profile, field) for field in PERMISSION_FIELDS
                    ),
                }
                for user in users
            ],
        }
    )


def _perm_role_word(role: str, lang: str) -> str:
    """Role word for copy: English keeps lowercase role keys; Arabic uses labels."""
    return role_label(role, lang) if lang == "ar" else role


def _perm_subtitle_html(lang: str, key: str, name: str):
    before, after = t(lang, key).split("{name}", 1)
    return format_html("{}<strong>{}</strong>{}", before, name, after)


def _permissions_form_view(request, user_id, *, mode: str):
    lang = request.ui_language
    user = User.objects.select_related("profile").filter(pk=user_id).first()
    role = portal_namespace(user) if user else None
    if role not in ASSIGNABLE_ROLES:
        messages.error(request, t(lang, "msg_perm_role_only" if user else "msg_users_not_found"))
        return redirect("system_admin:permissions")

    display_name = user.get_full_name() or user.email
    if request.method == "POST":
        for field, granted in _submitted_permissions(request.POST).items():
            setattr(user.profile, field, granted)
        user.profile.save(update_fields=[*PERMISSION_FIELDS, "updated_at"])
        success_key = "msg_perm_granted" if mode == "grant" else "msg_perm_updated"
        messages.success(request, t(lang, success_key, name=display_name))
        return redirect("system_admin:permissions")

    role_word = _perm_role_word(role, lang)
    return render(
        request,
        "system_admin/edit_permissions.html",
        {
            "managed_profile": user.profile,
            "doc_title": t(lang, f"perm_{mode}_doc_title"),
            "page_heading": t(lang, f"perm_{mode}_heading"),
            "submit_label": t(lang, f"perm_{mode}_btn"),
            "page_subtitle": _perm_subtitle_html(lang, f"perm_{mode}_subtitle", display_name),
            "role_heading": t(lang, "perm_role_heading", role=role_label(role, lang)),
            "role_desc": t(lang, f"perm_role_{mode}_desc", role=role_word),
            "uploader_desc": t(lang, "perm_uploader_desc", role=role_word),
            "edits_desc": t(lang, "perm_edits_desc", role=role_word),
        },
    )


@admin_page
def grant_permission_view(request, user_id):
    return _permissions_form_view(request, user_id, mode="grant")


@admin_page
def check_permission_view(request, user_id):
    return _permissions_form_view(request, user_id, mode="check")
