"""Template context for the edit history pages."""

from django.urls import reverse

from auth.access import can_review_edits, home_url


def my_edits_page_context(user) -> dict:
    return {
        "my_edits_api_url": reverse("mapping:list_my_edit_requests"),
        "my_edits_map_url": home_url(user),
        # Reviewers' edits apply immediately, so theirs are never pending or rejected.
        "my_edits_show_pending_rejected_filters": not can_review_edits(user),
    }


def review_history_page_context(user) -> dict:
    return {
        "review_history_api_url": reverse("mapping:list_manager_review_history"),
        "review_history_map_url": home_url(user),
    }
