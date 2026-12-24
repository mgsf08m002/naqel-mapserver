"""Submit, publish, approve and reject road edits.

Every function runs in one transaction over both databases, so an edit is either fully saved
or not saved at all. A rule that stops an edit raises RoadEditError.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from django.db import connection

from auth.access import can_review_edits
from layer_uploader.map_review import close_upload_feature

from .approval_categories import (
    EDIT_TYPE_DELETE,
    is_delete_road_request,
    is_layer_upload_request,
    road_change_category,
)
from .models import LineEditRequest, RiyadhRoad
from .pending_road_locks import find_pending_edit, find_pending_new_road
from .riyadh_fclass import feature_label_from_riyadh_fclass, riyadh_fclass_for_persistence
from .riyadh_network import publish_riyadh_tiles_version
from .road_attributes import clean_road_columns
from .road_geometry import (
    RoadGeometryError,
    checked_road_geometry,
    line_parts,
    same_road_geometry,
)
from .road_labels import ROAD_NAME_MAX_LENGTH, is_road_label, road_display_name
from .road_network import (
    add_road,
    find_road,
    label_columns,
    road_already_on_network,
    road_geometry,
    road_version,
    roads_transaction,
    update_road,
)

_FCLASS_MAX_LENGTH = RiyadhRoad._meta.get_field("fclass").max_length
_LOCK_NAMESPACE = 7101
_NEW_ROADS_LOCK = 0


class RoadEditError(Exception):
    """An edit that cannot go through. ``message_key`` is the UI string shown to the user."""

    def __init__(self, message_key: str, status: int = 409, **extra: Any):
        super().__init__(message_key)
        self.message_key = message_key
        self.status = status
        self.extra = extra


@dataclass(frozen=True)
class RoadChanges:
    """What an edit really changes on an existing road. None means unchanged."""

    name: str | None = None
    feature_label: str | None = None
    geometry: dict[str, Any] | None = None

    def __bool__(self) -> bool:
        return any(value is not None for value in (self.name, self.feature_label, self.geometry))


def save_road(user, data: dict[str, Any], *, language: str) -> dict[str, Any]:
    """Save one road from the editor and return the fields of the JSON response."""
    if data.get("is_riyadh_road"):
        return _save_existing_road(user, _road_id(data.get("riyadh_road_id")), data, language)
    return _save_new_road(user, data)


def delete_road(user, road_id: Any, *, language: str) -> dict[str, Any]:
    road_id = _road_id(road_id)
    with roads_transaction():
        _lock_changes(road_id)
        road = _road_or_error(road_id)
        _refuse_while_pending(road_id)
        label = feature_label_from_riyadh_fclass(road.fclass)
        request = LineEditRequest(
            requester=user,
            request_category="delete_road",
            edit_type=EDIT_TYPE_DELETE,
            geometry=road_geometry(road),
            current_feature_label=label,
            fields_data={"name": road_display_name(road, language)},
            road_closure=road.road_closure,
            is_riyadh_road=True,
            riyadh_road_id=road_id,
        )
        if not can_review_edits(user):
            request.save()
            return _sent_for_review(request, "toast_delete_sent_for_review")
        road.delete()
        request.approve(user)
        return {
            **_published("toast_road_deleted", request),
            "deleted_road_id": road_id,
            "tiles_version": publish_riyadh_tiles_version(),
        }


def approve_request(reviewer, request_id: int) -> dict[str, Any]:
    with roads_transaction():
        request = _pending_request(request_id)
        existing = request.is_riyadh_road and request.riyadh_road_id is not None
        _lock_changes(request.riyadh_road_id if existing else _NEW_ROADS_LOCK)
        if is_delete_road_request(request):
            result = _approve_delete(request)
        elif existing:
            result = _approve_road_change(request)
        else:
            result = _approve_new_road(request)
        request.published_road_id = result.get("remote_road_id")
        request.approve(reviewer)
        return {**result, "tiles_version": publish_riyadh_tiles_version()}


def reject_request(reviewer, request_id: int, *, reason: str, language: str) -> dict[str, Any]:
    with roads_transaction():
        request = _pending_request(request_id)
        request.reject(reviewer, reason=reason, language=language)
        if is_layer_upload_request(request):
            close_upload_feature(request)
            return {"message_key": "toast_layer_rejected"}
        return {"message_key": "toast_rejected"}


def lock_new_roads() -> None:
    """Add new roads one save at a time, so the same road cannot be added twice."""
    _lock_changes(_NEW_ROADS_LOCK)


def publish_new_road(request: LineEditRequest, reviewer) -> dict[str, Any]:
    """Add a road that needs no review and keep its approved request as the record."""
    result = _add_requested_road(request)
    request.published_road_id = result["remote_road_id"]
    request.approve(reviewer)
    return result


def _save_existing_road(user, road_id: int, data: dict[str, Any], language: str) -> dict[str, Any]:
    with roads_transaction():
        _lock_changes(road_id)
        road = _road_or_error(road_id)
        changes = _submitted_changes(road, data)
        if changes:
            if data.get("road_version") != road_version(road):
                raise RoadEditError("road_changed_elsewhere", road_changed=True)
            _refuse_while_pending(road_id)

        # Closing or opening a road is live at once for everyone and is never reviewed.
        closure = _closure(data) if data.get("closure_changed") else road.road_closure
        closure_applied = closure != road.road_closure
        if closure_applied:
            update_road(road, columns={"road_closure": closure})

        live = {
            "closure_applied": closure_applied,
            "road_closure": closure,
            "tiles_version": publish_riyadh_tiles_version() if closure_applied else None,
        }
        reviewer = can_review_edits(user)
        if changes and not reviewer:
            request = _change_request(user, road, changes, language)
            request.save()
            return {**live, **_sent_for_review(request, "toast_sent_for_review")}
        if not changes and not closure_applied:
            return {**live, "message_key": "toast_no_changes", "no_changes": True}
        if not changes and not reviewer:
            return {**live, "message_key": "toast_saved"}

        request = _change_request(user, road, changes, language)
        _apply_changes(road, changes)
        request.published_road_id = road_id
        request.approve(user)
        return {
            **live,
            **_published("toast_changes_live", request),
            **_road_result(road, changes),
            "tiles_version": publish_riyadh_tiles_version(),
        }


def _save_new_road(user, data: dict[str, Any]) -> dict[str, Any]:
    geometry = _checked_geometry(data.get("geometry"))
    label, fclass = _feature_type(data)
    name = _submitted_name(data) or ""
    with roads_transaction():
        lock_new_roads()
        if road_already_on_network(geometry):
            raise RoadEditError("road_already_on_map")
        pending = find_pending_new_road(geometry)
        if pending is not None:
            raise RoadEditError(
                "pending_new_road_locked",
                pending_request_id=pending.id,
                pending_new_road_locked=True,
            )
        request = LineEditRequest(
            requester=user,
            request_category="new_road",
            geometry=geometry,
            current_feature_label=label,
            fields_data={"name": name, "fclass": fclass},
            road_closure=_closure(data),
        )
        live = {"closure_applied": False, "road_closure": request.road_closure}
        if not can_review_edits(user):
            request.save()
            return {**live, **_sent_for_review(request, "toast_sent_for_review")}
        result = publish_new_road(request, user)
        return {
            **live,
            **_published("toast_changes_live", request),
            **result,
            "tiles_version": publish_riyadh_tiles_version(),
        }


def _approve_delete(request: LineEditRequest) -> dict[str, Any]:
    _road_or_error(request.riyadh_road_id).delete()
    return {"message_key": "toast_road_deleted", "deleted_road_id": request.riyadh_road_id}


def _approve_road_change(request: LineEditRequest) -> dict[str, Any]:
    road = _road_or_error(request.riyadh_road_id)
    changes = _requested_changes(road, request)
    _apply_changes(road, changes)
    return {"message_key": "toast_approved", **_road_result(road, changes)}


def _approve_new_road(request: LineEditRequest) -> dict[str, Any]:
    if road_already_on_network(_checked_geometry(request.geometry)):
        raise RoadEditError("request_road_already_on_map")
    result = _add_requested_road(request)
    if is_layer_upload_request(request):
        close_upload_feature(request)
        return {**result, "message_key": "toast_layer_published"}
    return {**result, "message_key": "toast_approved"}


def _add_requested_road(request: LineEditRequest) -> dict[str, Any]:
    fields = request.fields_data or {}
    columns = {**_new_road_names(fields), **clean_road_columns(fields)}
    fclass = riyadh_fclass_for_persistence(request.current_feature_label) or columns.get("fclass")
    columns.update(fclass=fclass or "unclassified", road_closure=request.road_closure)
    road_id = add_road(_checked_geometry(request.geometry), columns)
    return {"remote_road_id": road_id, "fclass": columns["fclass"], "geometry_changed": True}


def _new_road_names(fields: dict[str, Any]) -> dict[str, Any]:
    """Uploaded roads can carry both languages; a drawn road has the one name that was typed."""
    name_en, name_ar = fields.get("name_en"), fields.get("name_ar")
    if name_en and name_ar:
        return {"name": name_en, "name_en": name_en, "name_ar": name_ar}
    return label_columns(fields.get("name"))


def _apply_changes(road: RiyadhRoad, changes: RoadChanges) -> None:
    columns: dict[str, Any] = {}
    if changes.name is not None:
        columns.update(label_columns(changes.name))
    if changes.feature_label is not None:
        columns["fclass"] = riyadh_fclass_for_persistence(changes.feature_label)
    update_road(road, geometry=changes.geometry, columns=columns)


def _road_result(road: RiyadhRoad, changes: RoadChanges) -> dict[str, Any]:
    return {
        "remote_road_id": int(road.id),
        "fclass": road.fclass or "",
        "geometry_changed": changes.geometry is not None,
        "label_changed": changes.name is not None,
        "road_version": road_version(road),
    }


def _submitted_changes(road: RiyadhRoad, data: dict[str, Any]) -> RoadChanges:
    """Compare what the editor sent with the road as it is now."""
    name = _submitted_name(data)
    if name is not None and is_road_label(road, name):
        name = None

    label, fclass = _feature_type(data, required=False)
    if not fclass or fclass == (road.fclass or "").strip().lower():
        label = None

    geometry = None
    if data.get("geometry") is not None:
        geometry = _checked_geometry(data["geometry"])
        geometry = _reshaped(road, geometry)
    return RoadChanges(name=name, feature_label=label, geometry=geometry)


def _requested_changes(road: RiyadhRoad, request: LineEditRequest) -> RoadChanges:
    """The changes a reviewer approves: only what the editor changed, never the whole row."""
    fields = request.fields_data or {}
    name = fields.get("name")
    if name is not None and (
        name == fields.get("_original_road_name") or is_road_label(road, name)
    ):
        name = None

    label = request.current_feature_label
    if label == fields.get("_original_feature_label") or not riyadh_fclass_for_persistence(label):
        label = None

    geometry = None
    if request.geometry_changed:
        geometry = _reshaped(road, _checked_geometry(request.geometry))
    return RoadChanges(name=name, feature_label=label, geometry=geometry)


def _reshaped(road: RiyadhRoad, geometry: dict[str, Any]) -> dict[str, Any] | None:
    """The new shape, or None when the road keeps its shape."""
    current = road_geometry(road)
    if same_road_geometry(current, geometry):
        return None
    if len(line_parts(geometry)) != len(line_parts(current)):
        # A road in several parts must come back with all of them, or the rest would be lost.
        raise RoadEditError("road_parts_missing")
    return geometry


def _change_request(user, road: RiyadhRoad, changes: RoadChanges, language: str) -> LineEditRequest:
    """The record of an edit: the proposed values next to the original ones."""
    original_name = road_display_name(road, language)
    original_label = feature_label_from_riyadh_fclass(road.fclass)
    original_geometry = road_geometry(road)
    proposed = replace(
        changes,
        name=original_name if changes.name is None else changes.name,
        feature_label=changes.feature_label or original_label,
        geometry=changes.geometry or original_geometry,
    )
    return LineEditRequest(
        requester=user,
        request_category=road_change_category(
            reshaped=changes.geometry is not None,
            renamed=changes.name is not None,
            had_name=bool(original_name),
            retyped=changes.feature_label is not None,
        ),
        geometry=proposed.geometry,
        original_geometry=original_geometry,
        geometry_changed=changes.geometry is not None,
        current_feature_label=proposed.feature_label,
        fields_data={
            "name": proposed.name,
            "fclass": riyadh_fclass_for_persistence(proposed.feature_label) or "",
            "_original_road_name": original_name,
            "_original_feature_label": original_label,
        },
        road_closure=road.road_closure,
        is_riyadh_road=True,
        riyadh_road_id=int(road.id),
    )


def _sent_for_review(request: LineEditRequest, message_key: str) -> dict[str, Any]:
    return {
        "message_key": message_key,
        "request_id": request.id,
        "request_category": request.request_category,
        "pending_submitted": True,
    }


def _published(message_key: str, request: LineEditRequest) -> dict[str, Any]:
    return {
        "message_key": message_key,
        "request_id": request.id,
        "request_category": request.request_category,
        "auto_approved": True,
    }


def _pending_request(request_id: int) -> LineEditRequest:
    request = LineEditRequest.objects.select_for_update().filter(pk=request_id).first()
    if request is None:
        raise RoadEditError("msg_approval_not_found", 404)
    if request.status != "pending":
        raise RoadEditError("request_already_reviewed", already_reviewed=True)
    return request


def _lock_changes(road_id: int) -> None:
    """Let one save, delete or approval of this road finish before the next one starts."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [_LOCK_NAMESPACE, road_id])


def _refuse_while_pending(road_id: int) -> None:
    pending = find_pending_edit(road_id)
    if pending is not None:
        raise RoadEditError(
            "pending_road_locked", pending_locked=True, pending_request_id=pending.id
        )


def _road_or_error(road_id: int) -> RiyadhRoad:
    road = find_road(road_id)
    if road is None:
        raise RoadEditError("road_not_found", 404)
    return road


def _road_id(value: Any) -> int:
    try:
        road_id = int(value)
    except (TypeError, ValueError):
        raise RoadEditError("toast_invalid_target_id", 400) from None
    if not 0 < road_id < 2**31:
        raise RoadEditError("road_not_found", 404)
    return road_id


def _checked_geometry(geometry: Any) -> dict[str, Any]:
    try:
        return checked_road_geometry(geometry)
    except RoadGeometryError as exc:
        raise RoadEditError(exc.message_key, 400) from exc


def _submitted_name(data: dict[str, Any]) -> str | None:
    fields = data.get("fields_data")
    if not isinstance(fields, dict) or fields.get("name") is None:
        return None
    name = str(fields["name"]).replace("\x00", "").strip()
    if len(name) > ROAD_NAME_MAX_LENGTH:
        raise RoadEditError("road_name_too_long", 400)
    return name


def _feature_type(data: dict[str, Any], *, required: bool = True) -> tuple[str | None, str | None]:
    label = str(data.get("current_feature_label") or "").replace("\x00", "").strip()
    fclass = riyadh_fclass_for_persistence(label)
    if required and not fclass or fclass and len(fclass) > _FCLASS_MAX_LENGTH:
        raise RoadEditError("toast_pick_road_type", 400)
    return label, fclass


def _closure(data: dict[str, Any]) -> int:
    return 1 if data.get("road_closure") in (1, "1", True) else 0
