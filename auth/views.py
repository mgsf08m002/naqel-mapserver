from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import connection, transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from config.api_errors import json_api_error
from config.http import client_ip, json_object
from config.ui_strings import t
from security.session_meta import (
    delete_user_session_record,
    purge_expired_sessions,
    stamp_session_metadata,
)
from system_admin.models import PasswordChangeEvent
from system_admin.password_admin import set_own_password, submit_password_reset_request
from system_admin.user_accounts import clean_identity, create_account, draft_user

from . import throttle
from .access import home_url, landing_url_after_login, needs_password_setup, portal_namespace
from .identity import normalize_email
from .passwords import password_errors


def has_system_admin():
    return User.objects.filter(is_superuser=True).exists()


def login_view(request):
    next_url = request.GET.get("next", "")
    if portal_namespace(request.user):
        return redirect(landing_url_after_login(request, request.user, next_url))
    return render(request, "auth/login.html", {"next_url": next_url})


@require_POST
def login_api(request):
    """Sign in with email and password. One message covers every kind of wrong credentials."""
    data = json_object(request) or {}
    email = normalize_email(data.get("email"))
    password = data.get("password")
    if not email or not password or not isinstance(password, str):
        return json_api_error(request, status=400, message_key="email_password_required")

    address = client_ip(request)
    if not throttle.allow_login(email, address):
        return json_api_error(request, status=429, message_key="too_many_attempts")

    user = authenticate(request, username=email, password=password)
    if user is None:
        return json_api_error(request, status=401, message_key="invalid_credentials")
    if portal_namespace(user) is None:
        return json_api_error(request, status=403, message_key="account_no_role")

    throttle.clear_login(email, address)
    login(request, user)
    stamp_session_metadata(request)
    purge_expired_sessions()
    throttle.purge_expired()
    return JsonResponse(
        {
            "success": True,
            "redirect_url": landing_url_after_login(request, user, data.get("next")),
        }
    )


def onetime_view(request):
    """Registration page for the first system administrator."""
    if has_system_admin():
        messages.info(request, t(request.ui_language, "admin_already_exists"))
        return redirect("auth:login")
    return render(request, "auth/onetime.html")


@require_POST
@transaction.atomic
def onetime_api(request):
    """Create the first system administrator."""
    lang = request.ui_language
    with connection.cursor() as cursor:
        # Two simultaneous registrations must not both see "no administrator yet".
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext('auth.first_admin'))")
    if has_system_admin():
        return json_api_error(request, status=403, message_key="admin_route_closed")

    data = json_object(request) or {}
    full_name, email, errors = clean_identity(data, lang)
    if not errors:
        user = draft_user(full_name, email, is_staff=True, is_superuser=True)
        password = str(data.get("password") or "")
        errors = password_errors(
            password, str(data.get("confirm_password") or ""), user=user, lang=lang
        )
    if errors:
        return json_api_error(request, status=400, message=errors[0])

    create_account(user, password)
    return JsonResponse({"success": True, "message": t(lang, "admin_created")})


def forgot_password_view(request):
    """
    Ask an administrator for a password reset.

    The answer is the same whether or not the account exists.
    """
    lang = request.ui_language
    context = {"email": "", "form_error": "", "request_submitted": False}
    if request.method == "POST":
        email = normalize_email(request.POST.get("email"))
        context["email"] = email
        address = client_ip(request)
        if not email:
            context["form_error"] = t(lang, "email_required")
        elif not throttle.allow(throttle.RESET_REQUEST_PER_ADDRESS, address):
            context["form_error"] = t(lang, "too_many_attempts")
        else:
            submit_password_reset_request(email, requester_ip=address)
            context["request_submitted"] = True
    return render(request, "auth/forgot_password.html", context)


@login_required
def password_setup_view(request):
    """Replace an administrator's temporary password before using anything else."""
    user = request.user
    if not needs_password_setup(user):
        return redirect(home_url(user))

    lang = request.ui_language
    if request.method == "POST":
        password = request.POST.get("new_password", "")
        errors = password_errors(
            password,
            request.POST.get("confirm_password", ""),
            user=user,
            lang=lang,
            must_differ=True,
        )
        if not errors:
            set_own_password(request, password, source=PasswordChangeEvent.Source.FIRST_LOGIN)
            messages.success(request, t(lang, "setup_saved_toast"))
            return redirect(home_url(user))
        for error in errors:
            messages.error(request, error)

    role = t(lang, f"role_{portal_namespace(user)}")
    return render(
        request, "auth/password_setup.html", {"setup_welcome": t(lang, "setup_welcome", role=role)}
    )


@require_POST
def logout_view(request):
    session_key = request.session.session_key
    logout(request)
    delete_user_session_record(session_key)
    return redirect(f"{reverse('auth:login')}?signed_out=1")
