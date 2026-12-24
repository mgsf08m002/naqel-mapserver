import json
import re

from django.db import connections
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from auth.access import REVIEWER_ROLES, portal_api
from config.api_errors import client_message, json_api_error
from config.http import json_object
from config.ui_strings import t

from .approval_api import (
    approval_queue_item,
    approval_request_detail,
    my_edit_item,
    outcome_notification_item,
    review_history_item,
)
from .edit_list_query import apply_my_edits_filters, apply_review_history_filters, edit_list_page
from .models import LineEditRequest
from .pending_road_locks import serialize_pending_road_locks
from .riyadh_fclass import feature_label_from_riyadh_fclass
from .riyadh_network import riyadh_map_sync_payload
from .road_edits import RoadEditError, approve_request, delete_road, reject_request, save_road
from .road_labels import road_display_name
from .road_network import ROADS_DB, find_road, road_geometry, road_version

RIYADH_ROAD_SEARCH_MIN_QUERY_LEN = 2
RIYADH_ROAD_SEARCH_DEFAULT_LIMIT = 12
RIYADH_ROAD_SEARCH_MAX_LIMIT = 20

reviewer_api = portal_api(*REVIEWER_ROLES)


def _lang(request) -> str:
    return getattr(request, "ui_language", None) or "en"


def _msg(request, key: str, **kwargs) -> str:
    if kwargs:
        return t(_lang(request), key, **kwargs)
    return client_message(request, key)


def _edit_response(request, action, *args, error_key: str, **kwargs) -> JsonResponse:
    """Run one road edit and turn its result, or the rule that stopped it, into JSON."""
    try:
        result = action(request.user, *args, **kwargs)
    except RoadEditError as exc:
        return json_api_error(
            request, status=exc.status, message_key=exc.message_key, extra=exc.extra, log=False
        )
    except Exception as exc:
        return json_api_error(request, exc=exc, message_key=error_key)
    message = _msg(request, result.pop("message_key"))
    return JsonResponse({"success": True, "message": message, **result})


@require_http_methods(["GET"])
def riyadh_roads_map_sync(request):
    """
    Public sync endpoint for GeoTrak Maps companion clients.

    Returns global tiles_version (bumps on every riyadh_roads edit) and
    symbology_version (symbology.json / labeling.json changes).
    """
    response = JsonResponse(riyadh_map_sync_payload())
    response["Cache-Control"] = "no-store, max-age=0"
    response["Access-Control-Allow-Origin"] = "*"
    return response


@portal_api()
@require_http_methods(["GET"])
def riyadh_road_search(request):
    """
    Find Riyadh roads by English (name_en / name) or Arabic (name_ar) labels.
    Returns tile network id, display names, and WGS84 geometry for map zoom.
    """
    query = (request.GET.get("q") or "").replace("\x00", "").strip()
    if len(query) < RIYADH_ROAD_SEARCH_MIN_QUERY_LEN:
        return JsonResponse(
            {
                "success": False,
                "message": _msg(
                    request,
                    "road_search_min_chars",
                    n=RIYADH_ROAD_SEARCH_MIN_QUERY_LEN,
                ),
                "results": [],
            },
            status=400,
        )

    try:
        limit = int(request.GET.get("limit", str(RIYADH_ROAD_SEARCH_DEFAULT_LIMIT)))
    except (TypeError, ValueError):
        limit = RIYADH_ROAD_SEARCH_DEFAULT_LIMIT
    limit = max(1, min(limit, RIYADH_ROAD_SEARCH_MAX_LIMIT))

    # "%" and "_" are ordinary characters in a road name, not wildcards.
    literal = re.sub(r"([\\%_])", r"\\\1", query)
    pattern = f"%{literal}%"
    prefix = f"{literal}%"
    query_lower = query.lower()

    sql = """
        SELECT
            CAST(id AS BIGINT) AS road_id,
            COALESCE(NULLIF(TRIM(name_en), ''), '') AS name_en,
            COALESCE(NULLIF(TRIM(name_ar), ''), '') AS name_ar,
            COALESCE(NULLIF(TRIM(name), ''), '') AS name,
            ST_AsGeoJSON(ST_Transform(geom, 4326)) AS geometry_geojson,
            CASE
                WHEN LOWER(COALESCE(name_en, '')) = %s THEN 0
                WHEN LOWER(COALESCE(name_ar, '')) = %s THEN 0
                WHEN LOWER(COALESCE(name, '')) = %s THEN 0
                WHEN COALESCE(name_en, '') ILIKE %s THEN 1
                WHEN COALESCE(name_ar, '') ILIKE %s THEN 1
                WHEN COALESCE(name, '') ILIKE %s THEN 1
                ELSE 2
            END AS rank_key
        FROM public.riyadh_roads
        WHERE
            (
                COALESCE(name_en, '') ILIKE %s
                OR COALESCE(name_ar, '') ILIKE %s
                OR COALESCE(name, '') ILIKE %s
            )
            AND id IS NOT NULL
        ORDER BY rank_key,
            length(COALESCE(NULLIF(TRIM(name_en), ''), NULLIF(TRIM(name_ar), ''), name, ''))
        LIMIT %s
    """

    params = [
        query_lower,
        query_lower,
        query_lower,
        prefix,
        prefix,
        prefix,
        pattern,
        pattern,
        pattern,
        limit,
    ]

    try:
        with connections[ROADS_DB].cursor() as cursor:
            cursor.execute(sql, params)
            rows = cursor.fetchall()
    except Exception as exc:
        return json_api_error(
            request,
            exc=exc,
            status=500,
            message_key="toast_search_unavailable",
            extra={"results": []},
        )

    arabic = _lang(request).startswith("ar")
    results = [
        {
            "id": road_id,
            "name_en": name_en,
            "name_ar": name_ar,
            "display_name": (name_ar or name_en if arabic else name_en or name_ar) or name,
            "geometry": json.loads(geometry),
        }
        for road_id, name_en, name_ar, name, geometry, _rank in rows
    ]
    return JsonResponse({"success": True, "results": results})


@portal_api()
@require_http_methods(["POST"])
def save_line_edit_request(request):
    """Save a drawn or edited road: live for reviewers, sent for review for editors."""
    data = json_object(request)
    if data is None:
        return json_api_error(request, status=400, message_key="toast_invalid_json")
    return _edit_response(
        request, save_road, data, language=_lang(request), error_key="toast_couldnt_save"
    )


@portal_api()
@require_http_methods(["POST"])
def create_delete_request(request):
    """Delete a road: at once for reviewers, sent for review for editors."""
    data = json_object(request)
    if data is None:
        return json_api_error(request, status=400, message_key="toast_invalid_json")
    return _edit_response(
        request,
        delete_road,
        data.get("road_id"),
        language=_lang(request),
        error_key="toast_couldnt_delete",
    )


@portal_api(permission="my_edits")
@require_http_methods(["GET"])
def list_my_edit_requests(request):
    """The signed-in user's own edits, newest first, one page at a time."""
    edits = LineEditRequest.objects.filter(requester=request.user).select_related("reviewed_by")
    edits = apply_my_edits_filters(edits, request).order_by("-created_at", "-id")
    return JsonResponse(edit_list_page(request, edits, my_edit_item, language=_lang(request)))


@reviewer_api
@require_http_methods(["GET"])
def list_manager_review_history(request):
    """Edits that a reviewer approved or rejected, newest decision first."""
    edits = (
        LineEditRequest.objects.filter(status__in=["approved", "rejected"])
        # Reviewers' own edits apply immediately and were never up for review.
        .exclude(reviewed_by=F("requester"))
        .select_related("requester")
    )
    edits = apply_review_history_filters(edits, request, request.user)
    edits = edits.order_by("-reviewed_at", "-id")
    return JsonResponse(
        edit_list_page(request, edits, review_history_item, language=_lang(request))
    )


@portal_api()
@require_http_methods(["GET"])
def list_pending_road_locks(request):
    """Roads with a pending edit, for the map highlight and the editor's locks."""
    return JsonResponse({"success": True, **serialize_pending_road_locks()})


@reviewer_api
@require_http_methods(["GET"])
def list_pending_requests(request):
    """Return every submission that waits for a reviewer."""
    pending = (
        LineEditRequest.objects.filter(status="pending")
        .select_related("requester", "requester__profile")
        .order_by("-created_at")
    )
    return JsonResponse({"success": True, "requests": [approval_queue_item(r) for r in pending]})


@reviewer_api
@require_http_methods(["GET"])
def get_edit_request_details(request, request_id):
    """Full details of one request in the approval queue."""
    edit_request = (
        LineEditRequest.objects.filter(pk=request_id)
        .select_related("requester", "requester__profile")
        .first()
    )
    if edit_request is None:
        return json_api_error(
            request, status=404, message_key="msg_approval_not_found", log=False
        )
    if edit_request.status != "pending":
        return json_api_error(
            request,
            status=409,
            message_key="request_already_reviewed",
            extra={"already_reviewed": True},
            log=False,
        )
    return JsonResponse({"success": True, "request": approval_request_detail(edit_request)})


@reviewer_api
@require_http_methods(["POST"])
def approve_edit_request(request, request_id):
    return _edit_response(request, approve_request, request_id, error_key="toast_couldnt_approve")


@reviewer_api
@require_http_methods(["POST"])
def reject_edit_request(request, request_id):
    """Reject a pending edit. The reviewer gives a reason or picks "No reason"."""
    data = json_object(request) or {}
    reason = "" if data.get("no_reason") else str(data.get("reason") or "")
    reason = reason.replace("\x00", "").strip()
    if not reason and not data.get("no_reason"):
        return json_api_error(
            request, status=400, message_key="reject_reason_required", log=False
        )
    return _edit_response(
        request,
        reject_request,
        request_id,
        reason=reason,
        language=_lang(request),
        error_key="toast_couldnt_reject",
    )


@portal_api()
@require_http_methods(["GET"])
def list_editor_outcome_notifications(request):
    """Unread approve/reject outcomes for the signed-in editor's header bell."""
    outcomes = LineEditRequest.objects.filter(
        requester=request.user,
        status__in=("approved", "rejected"),
        outcome_read_at__isnull=True,
    ).order_by("-reviewed_at", "-id")[:50]
    items = [outcome_notification_item(r, language=_lang(request)) for r in outcomes]
    return JsonResponse({"success": True, "notifications": items, "count": len(items)})


@portal_api()
@require_http_methods(["POST"])
def mark_editor_outcome_notification_read(request, request_id):
    """Mark one approve/reject outcome as read for the requesting editor."""
    edit_request = get_object_or_404(
        LineEditRequest,
        id=request_id,
        requester=request.user,
        status__in=("approved", "rejected"),
    )
    if edit_request.outcome_read_at is None:
        edit_request.outcome_read_at = timezone.now()
        edit_request.save(update_fields=["outcome_read_at", "updated_at"])
    return JsonResponse({"success": True})


@portal_api()
@require_http_methods(["GET"])
def get_riyadh_road_details(request, road_id):
    """One road for the editor. ``road_version`` comes back with the save."""
    road = find_road(road_id)
    if road is None:
        return json_api_error(request, status=404, message_key="road_not_found", log=False)
    return JsonResponse(
        {
            "success": True,
            "road": {
                "id": road_id,
                "riyadh_road_id": road_id,
                "is_riyadh_road": True,
                "road_version": road_version(road),
                "geometry": road_geometry(road),
                "road_closure": road.road_closure,
                "current_feature_label": feature_label_from_riyadh_fclass(road.fclass),
                "fields_data": {
                    "name": road_display_name(road, _lang(request)),
                    "fclass": road.fclass or "",
                },
            },
        }
    )
