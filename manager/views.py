from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from mapping.portal_views import check_page_access
from mapping.presentation import review_history_page_context


@login_required(login_url="/login/")
def review_history_view(request):
    """Approved and rejected editor submissions for managers."""
    denied = check_page_access(request, "manager", require_password=True)
    if denied:
        return denied
    return render(request, "manager/review_history.html", review_history_page_context())
