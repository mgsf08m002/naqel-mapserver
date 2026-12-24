from auth.access import can_review_edits, has_permission, portal_namespace
from config.ui_strings import t

from .models import UserProfile


def user_profile(request):
    """Supply the profile, localized role and visible features for the signed-in user."""
    user = request.user
    if not user.is_authenticated:
        return {"user_profile": None}

    profile = getattr(user, "profile", None)
    if profile is None:
        profile, _ = UserProfile.objects.get_or_create(user=user)
    namespace = portal_namespace(user)
    return {
        "user_profile": profile,
        "portal_namespace": namespace,
        "portal_title": t(request.ui_language, f"role_{namespace}") if namespace else "",
        "can_review_edits": can_review_edits(user),
        "can_upload_layers": has_permission(user, "layer_uploader"),
        "can_view_my_edits": has_permission(user, "my_edits"),
    }
