from django.urls import path

from mapping.portal_urls import portal_patterns

from . import views

app_name = "manager"
urlpatterns = [
    *portal_patterns(app_name),
    path("review-history/", views.review_history_view, name="review_history"),
]
