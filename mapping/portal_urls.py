from django.urls import path

from . import portal_views as views


def portal_patterns(role):
    """Bind the required role at URL configuration time."""
    return [
        path("", views.map_view, {"role": role}, name="map"),
        path("my-edits/", views.my_edits_view, {"role": role}, name="my_edits"),
        path("account-information/", views.account_information_view, {"role": role}, name="account_information"),
        path("security/", views.security_view, {"role": role}, name="security"),
        path(
            "upload-profile-image/", views.profile_image_view,
            {"role": role, "action": "upload"}, name="upload_profile_image",
        ),
        path(
            "remove-profile-image/", views.profile_image_view,
            {"role": role, "action": "remove"}, name="remove_profile_image",
        ),
    ]
