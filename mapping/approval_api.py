"""JSON rows for the review queue, My Edits, Review History and the editor's bell."""

from __future__ import annotations

from .approval_categories import (
    UPLOAD_SHAPEFILE_FIELD_KEY,
    category_label_for_key,
    is_delete_road_request,
    request_category_key,
)


def _request_summary(request) -> dict:
    """Fields every list shows."""
    category = request_category_key(request)
    fields = request.fields_data or {}
    summary = {
        "id": request.id,
        "request_category": category,
        "request_category_label": category_label_for_key(category),
        # The road's own name, never its type.
        "road_name": fields.get("name") or fields.get("_original_road_name") or "",
        "current_feature_label": (request.current_feature_label or "").strip(),
        "created_at": request.created_at.isoformat(),
    }
    shapefile = fields.get(UPLOAD_SHAPEFILE_FIELD_KEY)
    if category == "layer_upload" and shapefile:
        summary["shapefile_name"] = str(shapefile)
    return summary


def _outcome(request, language: str) -> dict:
    """Status, reason, and the road to open on the map when it is still there to open."""
    rejected = request.status == "rejected"
    reason = request.rejection_reason_for(language) if rejected else ""
    road_id = None
    if request.status == "approved" and not is_delete_road_request(request):
        road_id = request.published_road_id
    return {
        "status": request.status,
        "rejection_reason": reason,
        "no_reason": rejected and not reason,
        "can_open_on_map": road_id is not None,
        "map_road_id": road_id,
    }


def approval_queue_item(request) -> dict:
    requester = request.requester
    profile = getattr(requester, "profile", None)
    image = profile.profile_image if profile else None
    return {
        **_request_summary(request),
        "requester_name": requester.get_full_name() or requester.username,
        "requester_email": requester.email or "",
        "requester_role": request.get_requester_role(),
        "profile_image_url": image.url if image else None,
    }


def approval_request_detail(request) -> dict:
    return {
        **approval_queue_item(request),
        "geometry": request.geometry,
        "original_geometry": request.original_geometry,
        "geometry_changed": request.geometry_changed,
        "fields_data": request.fields_data or {},
        "road_closure": request.road_closure,
        "is_riyadh_road": request.is_riyadh_road,
        "riyadh_road_id": request.riyadh_road_id,
    }


def my_edit_item(request, *, language: str) -> dict:
    reviewer = request.reviewed_by
    return {
        **_request_summary(request),
        **_outcome(request, language),
        "reviewer": reviewer
        and {"name": reviewer.get_full_name() or reviewer.username, "username": reviewer.username},
    }


def review_history_item(request, *, language: str) -> dict:
    requester = request.requester
    return {
        **_request_summary(request),
        **_outcome(request, language),
        "requester": {
            "name": requester.get_full_name() or requester.username,
            "username": requester.username,
        },
    }


def outcome_notification_item(request, *, language: str) -> dict:
    """An approve or reject outcome the editor has not read yet."""
    item = {**_request_summary(request), **_outcome(request, language)}
    if request.status == "rejected" and request.is_riyadh_road and not is_delete_road_request(request):
        # The road itself is still on the map, unchanged.
        item["map_road_id"] = request.riyadh_road_id
        item["can_open_on_map"] = request.riyadh_road_id is not None
    return item
