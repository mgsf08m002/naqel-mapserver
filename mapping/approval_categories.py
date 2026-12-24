"""Categories of road edits, shown in the review queue and the edit lists."""

from __future__ import annotations

EDIT_TYPE_DELETE = "DELETE"
EDIT_TYPE_LAYER_UPLOAD = "Layer Upload"
UPLOAD_SHAPEFILE_FIELD_KEY = "layer_name"

CATEGORY_LABELS = {
    "layer_upload": "Layer Upload",
    "delete_road": "Delete Road",
    "new_road": "New Road",
    "add_road_label": "Add Road Label",
    "change_road_label": "Change Road Label",
    "new_road_geometry": "New Road Geometry",
    "new_feature_type": "New Feature Type",
    "road_attribute_edit": "Road Attribute Edit",
}

EDIT_FILTER_CATEGORIES = (
    ("new_road", "New Road"),
    ("add_road_label", "Add Label"),
    ("change_road_label", "Change Label"),
    ("new_road_geometry", "Geometry"),
    ("new_feature_type", "Road Type"),
    ("delete_road", "Delete Road"),
    ("layer_upload", "Layer Upload"),
    ("road_attribute_edit", "Attributes"),
)


def road_change_category(*, reshaped: bool, renamed: bool, had_name: bool, retyped: bool) -> str:
    """The main category of an edit to an existing road; a closure alone is an attribute edit."""
    if reshaped:
        return "new_road_geometry"
    if renamed:
        return "change_road_label" if had_name else "add_road_label"
    if retyped:
        return "new_feature_type"
    return "road_attribute_edit"


def is_layer_upload_request(request) -> bool:
    return request.request_category == "layer_upload" or bool(request.layer_upload_feature_id)


def is_delete_road_request(request) -> bool:
    return request.request_category == "delete_road" or request.edit_type == EDIT_TYPE_DELETE


def request_category_key(request) -> str:
    """The stored category; rows from before it was stored are classified by what they are."""
    if request.request_category:
        return request.request_category
    if is_layer_upload_request(request):
        return "layer_upload"
    if is_delete_road_request(request):
        return "delete_road"
    return "road_attribute_edit" if request.is_riyadh_road else "new_road"


def category_label_for_key(key: str) -> str:
    return CATEGORY_LABELS.get(key, CATEGORY_LABELS["road_attribute_edit"])
