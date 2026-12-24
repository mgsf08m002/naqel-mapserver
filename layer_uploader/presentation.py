"""Template and URL helpers for layer upload pages."""

from django.db.models import Count
from django.urls import reverse

from auth.access import can_review_edits
from config.ui_locale import resolve
from config.ui_strings import t

from .constants import LARGE_LAYER_FEATURE_THRESHOLD
from .models import Layer
from .road_staging import SKIP_REASONS


def upload_flow_context(request, **extra) -> dict:
    """Shared template context for upload, validate, and success pages."""
    return {
        "upload_reset_url": reverse("upload"),
        **extra,
    }


def upload_page_context(request, **extra) -> dict:
    """The upload page, with the user's unfinished uploads."""
    drafts = (
        Layer.objects.filter(uploaded_by=request.user, status=Layer.Status.DRAFT)
        .annotate(roads=Count("features"))
        .filter(roads__gt=0)
        .order_by("-uploaded_at")
    )
    return upload_flow_context(request, drafts=drafts, **extra)


def skipped_summary(request, layer: Layer) -> list[str]:
    """Why some roads of the file are not up for review, for example "12 already on the map"."""
    language = resolve(request)
    skipped = layer.skipped or {}
    return [
        t(language, f"lu_skip_{reason}", n=skipped[reason])
        for reason in SKIP_REASONS
        if skipped.get(reason)
    ]


def localize_detected_shapefiles(request, shapefiles: list[dict]) -> list[dict]:
    """Resolve shapefile discovery keys into the active UI language."""
    language = resolve(request)
    localized: list[dict] = []
    for row in shapefiles:
        item = dict(row)
        error_key = item.pop("error_key", None)
        if error_key:
            item["error"] = t(language, error_key)
        if "epsg" in item and not item["epsg"]:
            item["epsg"] = t(language, "lu_epsg_not_defined")
        localized.append(item)
    return localized


def review_page_context(request, layer: Layer) -> dict:
    """Layer review template context (tile URL / MapTiler key come from context processors)."""
    staged_count = layer.features.count()
    return {
        "layer": layer,
        "skipped": skipped_summary(request, layer),
        "upload_applies_immediately": can_review_edits(request.user),
        "review_large_layer": staged_count > LARGE_LAYER_FEATURE_THRESHOLD,
    }
