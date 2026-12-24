"""The Security page: everyone manages their own password and signed-in devices here."""

from django.contrib import messages
from django.shortcuts import redirect, render

from auth import throttle
from auth.access import portal_namespace
from auth.passwords import password_errors
from config.ui_strings import t

from .models import PasswordChangeEvent
from .password_admin import set_own_password


def current_password_error(request, password: str) -> str:
    """UI string key for a wrong or over-tried current password, or an empty string."""
    user = request.user
    if not password:
        return "msg_sec_current_required"
    if not throttle.allow(throttle.PASSWORD_CHECK_PER_USER, user.pk):
        return "too_many_attempts"
    if not user.check_password(password):
        return "msg_sec_current_incorrect"
    throttle.clear(throttle.PASSWORD_CHECK_PER_USER, user.pk)
    return ""


def _password_change_errors(request, new_password: str, lang: str) -> list[str]:
    if error := current_password_error(request, request.POST.get("current_password", "")):
        return [t(lang, error)]
    return password_errors(
        new_password,
        request.POST.get("confirm_password", ""),
        user=request.user,
        lang=lang,
        must_differ=True,
    )


def security_view(request):
    lang = request.ui_language
    if request.method == "POST":
        new_password = request.POST.get("new_password", "")
        errors = _password_change_errors(request, new_password, lang)
        if not errors:
            set_own_password(
                request, new_password, source=PasswordChangeEvent.Source.SELF_SECURITY
            )
            messages.success(request, t(lang, "msg_sec_password_updated"))
            return redirect(request.path)
        for error in errors:
            messages.error(request, error)

    role = portal_namespace(request.user)
    return render(
        request,
        "mapping/security.html",
        {
            "page_title": t(lang, f"sec_doc_title_{role}"),
            "security_subtitle": t(lang, f"sec_subtitle_{role}"),
        },
    )
