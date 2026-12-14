from config.ui_strings import t
from mapping.presentation import portal_namespace

from .models import UserProfile


def user_profile(request):
    """Supply the profile and localized navigation for the signed-in user."""
    user = request.user
    if not user.is_authenticated:
        return {"user_profile": None}

    profile = getattr(user, "profile", None)
    if profile is None:
        profile, _ = UserProfile.objects.get_or_create(user=user)
    namespace = portal_namespace(user)
    lang = getattr(request, "ui_language", None) or "en"
    return {
        "user_profile": profile,
        "portal_namespace": namespace,
        "portal_title": t(lang, f"role_{namespace}") if namespace else "",
    }
