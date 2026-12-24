from django.urls import path

from auth.access import REVIEWER_ROLES, portal_page
from system_admin.account import account_information_view
from system_admin.security_page import security_view

from . import portal_views as views


def portal_patterns(role):
    """The pages every portal has. Only ``role`` may open them."""
    only_role = portal_page(role)
    patterns = [
        path("", only_role(views.map_view), name="map"),
        path(
            "my-edits/",
            portal_page(role, permission="my_edits")(views.my_edits_view),
            name="my_edits",
        ),
        path("account-information/", only_role(account_information_view), name="account_information"),
        path("security/", only_role(security_view), name="security"),
    ]
    if role in REVIEWER_ROLES:
        patterns.append(
            path("review-history/", only_role(views.review_history_view), name="review_history")
        )
    return patterns
