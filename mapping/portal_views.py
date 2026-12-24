"""Pages shared by every portal. ``portal_patterns`` guards each route with its role."""

from django.shortcuts import render

from .presentation import my_edits_page_context, review_history_page_context


def map_view(request):
    return render(request, "mapping/map.html")


def my_edits_view(request):
    return render(request, "mapping/my_edits.html", my_edits_page_context(request.user))


def review_history_view(request):
    """Submissions that a reviewer approved or rejected."""
    return render(request, "mapping/review_history.html", review_history_page_context(request.user))
