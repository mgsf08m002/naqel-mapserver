"""Template and URL helpers for layer upload pages."""

from django.urls import reverse

from config.ui_locale import resolve
from config.ui_strings import t
from mapping.presentation import user_edits_apply_immediately

from .constants import LARGE_LAYER_FEATURE_THRESHOLD
from .models import Layer


def upload_flow_context(request, **extra) -> dict:
    """Shared template context for upload, validate, and success pages."""
    return {
        "upload_reset_url": reverse("upload"),
        **extra,
    }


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
        "can_submit": layer.status == Layer.Status.DRAFT,
        "upload_applies_immediately": user_edits_apply_immediately(request.user),
        "review_large_layer": staged_count > LARGE_LAYER_FEATURE_THRESHOLD,
    }
