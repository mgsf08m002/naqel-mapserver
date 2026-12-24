"""The Account Information page: everyone manages their own name and email here."""

from django.contrib import messages
from django.shortcuts import redirect, render

from auth.access import portal_namespace
from config.ui_strings import t
from security.session_meta import end_sessions

from .models import UserProfile
from .presentation import format_date, format_time
from .security_page import current_password_error
from .user_accounts import clean_identity, set_full_name


def _update_own_account(request, lang: str) -> tuple[str, str, list[str]]:
    """Save the submitted name and email. A new email needs the current password."""
    user = request.user
    full_name, email, errors = clean_identity(request.POST, lang, owner=user)
    email_changed = email != user.email
    if not errors and email_changed:
        error = current_password_error(request, request.POST.get("current_password", ""))
        if error:
            errors.append(t(lang, error))
    if errors:
        return full_name, email, errors

    set_full_name(user, full_name)
    user.email = email
    user.save()
    if email_changed:
        end_sessions(user, keep_key=request.session.session_key)
        messages.success(request, t(lang, "msg_acct_email_updated"))
    else:
        messages.success(request, t(lang, "msg_acct_profile_updated"))
    return full_name, email, []


def account_information_view(request):
    lang = request.ui_language
    user = request.user
    profile, _ = UserProfile.objects.get_or_create(user=user)
    full_name, email, errors = user.get_full_name() or user.username, user.email, []

    if request.method == "POST":
        full_name, email, errors = _update_own_account(request, lang)
        if not errors:
            return redirect(request.path)
        for error in errors:
            messages.error(request, error)

    role = portal_namespace(user)
    return render(
        request,
        "mapping/account_information.html",
        {
            "profile": profile,
            "account_full_name": full_name,
            "account_email": email,
            "account_saved_email": user.email,
            "account_initials": (full_name[:1] or "A").upper(),
            "page_title": t(lang, f"acct_doc_title_{role}"),
            "account_role_label": t(lang, f"role_{role}"),
            "account_subtitle": t(lang, f"acct_subtitle_{role}"),
            "account_created_date_display": format_date(profile.account_creation_date, lang, full=True)
            or t(lang, "not_set"),
            "account_created_time_display": format_time(profile.account_creation_time, lang)
            or t(lang, "not_set"),
            "is_editing": bool(errors),
        },
    )
