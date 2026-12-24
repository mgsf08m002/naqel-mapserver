"""
Who may open what. Every signed-in page and API is guarded by this module.

A refusal never signs anyone out: pages redirect to sign-in or show the "Access denied"
page, and APIs answer 401/403 with a JSON ``code`` that static/js/api.js understands.
"""

from __future__ import annotations

from functools import wraps
from urllib.parse import urlsplit

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse

from config.api_errors import client_message
from config.http import safe_redirect_path

SYSTEM_ADMIN = "system_admin"
MANAGER = "manager"
EDITOR = "editor"
PORTAL_ROLES = (SYSTEM_ADMIN, MANAGER, EDITOR)
REVIEWER_ROLES = (SYSTEM_ADMIN, MANAGER)

_API_REFUSALS = {
    "login_required": (401, "session_ended"),
    "password_setup_required": (403, "setup_required"),
    "forbidden": (403, "access_denied"),
}


def portal_namespace(user) -> str | None:
    """The user's role, which is also the URL namespace of their portal."""
    if user.is_superuser:
        return SYSTEM_ADMIN
    role = getattr(getattr(user, "profile", None), "role", None)
    return role if role in (MANAGER, EDITOR) else None


def home_url(user) -> str:
    namespace = portal_namespace(user)
    return reverse(f"{namespace}:map" if namespace else "home:landing")


def can_review_edits(user) -> bool:
    """Reviewers decide on editors' work, and their own edits apply immediately."""
    return portal_namespace(user) in REVIEWER_ROLES


def has_permission(user, name: str) -> bool:
    """Optional work features (``layer_uploader``, ``my_edits``) granted per user."""
    namespace = portal_namespace(user)
    if namespace == SYSTEM_ADMIN:
        return True
    return namespace is not None and getattr(user.profile, f"can_access_{name}")


def needs_password_setup(user) -> bool:
    """True while a manager or editor still signs in with an administrator's password."""
    return (
        portal_namespace(user) in (MANAGER, EDITOR)
        and not user.profile.password_setup_completed
    )


def landing_url_after_login(request, user, next_url) -> str:
    """Password setup first, then the requested page, then the user's own map."""
    if needs_password_setup(user):
        return reverse("auth:password_setup")
    next_url = safe_redirect_path(request, next_url)
    if next_url:
        try:
            namespace = resolve(urlsplit(next_url).path).namespace
        except Resolver404:
            namespace = "auth"
        other_portal = namespace in PORTAL_ROLES and namespace != portal_namespace(user)
        if namespace not in ("auth", "home") and not other_portal:
            return next_url
    return home_url(user)


def _refusal(user, roles, permission) -> str | None:
    if not user.is_authenticated:
        return "login_required"
    if needs_password_setup(user):
        return "password_setup_required"
    if portal_namespace(user) not in roles:
        return "forbidden"
    if permission and not has_permission(user, permission):
        return "forbidden"
    return None


def portal_page(*roles, permission=None):
    """Guard an HTML page. No roles means any portal role."""
    roles = roles or PORTAL_ROLES

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            refusal = _refusal(request.user, roles, permission)
            if refusal == "login_required":
                return redirect_to_login(request.get_full_path())
            if refusal == "password_setup_required":
                return redirect("auth:password_setup")
            if refusal:
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


def portal_api(*roles, permission=None):
    """Guard a JSON endpoint. No roles means any portal role."""
    roles = roles or PORTAL_ROLES

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            refusal = _refusal(request.user, roles, permission)
            if refusal:
                status, message_key = _API_REFUSALS[refusal]
                message = client_message(request, message_key)
                return JsonResponse(
                    {"success": False, "code": refusal, "message": message, "detail": message},
                    status=status,
                )
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
