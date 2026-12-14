"""Shared editor and manager pages. Each route supplies its required role."""

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from config.ui_strings import t
from system_admin.account import remove_profile_image, render_account_page, upload_profile_image
from system_admin.security_page import render_security_page

from .presentation import enforce_my_edits_access, my_edits_page_context, portal_namespace


def check_page_access(request, role, *, permission=None, require_password=False):
    if portal_namespace(request.user) != role:
        logout(request)
        return redirect(f"{reverse('auth:login')}?session_ended=1")

    profile = request.user.profile
    if permission and not getattr(profile, f"can_access_{permission}"):
        logout(request)
        return redirect(f"{reverse('auth:login')}?no_permission=1&permission_type={permission}")
    if require_password and not profile.password_setup_completed:
        messages.info(request, "Set your password to finish signing in.")
        return redirect("auth:password_setup")
    return None


@login_required(login_url="/login/")
def map_view(request, role):
    denied = check_page_access(request, role, require_password=True)
    if denied:
        return denied
    return render(request, "mapping/map.html")


@login_required(login_url="/login/")
def account_information_view(request, role):
    denied = check_page_access(request, role, permission="account_information")
    if denied:
        return denied
    return render_account_page(request, role)


@login_required(login_url="/login/")
def security_view(request, role):
    denied = check_page_access(request, role, permission="security")
    if denied:
        return denied
    return render_security_page(request, role)


@login_required(login_url="/login/")
def profile_image_view(request, role, action):
    if portal_namespace(request.user) != role:
        lang = getattr(request, "ui_language", None) or "en"
        return JsonResponse({"success": False, "message": t(lang, "toast_couldnt_load")}, status=403)
    if action == "upload":
        return upload_profile_image(request)
    return remove_profile_image(request)


@login_required(login_url="/login/")
def my_edits_view(request, role):
    denied = check_page_access(request, role) or enforce_my_edits_access(request)
    if denied:
        return denied
    return render(request, "mapping/my_edits.html", my_edits_page_context(request.user))
