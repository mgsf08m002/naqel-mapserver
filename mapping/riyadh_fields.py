"""Shared Riyadh road field and tag conventions for API + approval."""

from __future__ import annotations

import math

# Sidebar controls: name + closure. UI-only keys are omitted from tag rows:
# common_name is a legacy mirror of name; multilingual_names is obsolete payload noise.
RIYADH_SIDEBAR_EXCLUSIVE_FIELD_KEYS = frozenset({"name", "road_closure"})
RIYADH_FIELDS_UI_ONLY = frozenset({"common_name", "multilingual_names"})
RIYADH_FIELDS_OMIT_FROM_TAGS = RIYADH_SIDEBAR_EXCLUSIVE_FIELD_KEYS | RIYADH_FIELDS_UI_ONLY | frozenset({"fclass"})

# DB identifiers / internal snapshots present in payloads but not reviewable edits.
RIYADH_FIELDS_NON_REVIEWABLE = frozenset(
    {
        "gid",
        "id",
        "objectid",
        "_original_feature_label",
        "_original_road_name",
    }
)


def riyadh_decimal_eq(a, b) -> bool:
    """Compare numeric road attributes from client payloads vs DB decimals."""
    try:
        fa = None if a is None or a == "" else float(a)
        fb = None if b is None else float(b)
    except (TypeError, ValueError):
        return str(a or "").strip() == str(b or "").strip()
    if fa is None and fb is None:
        return True
    if fa is None or fb is None:
        return False
    return math.isclose(fa, fb, rel_tol=0, abs_tol=1e-5)


def normalized_field(value) -> str:
    return "" if value is None else str(value).strip()


def road_attributes_match(fields_data, road) -> bool:
    """Compare road attributes shared by edit submission and approval review.

    Callers check the label, road class and closure separately.
    """
    fields = fields_data or {}
    for key in ("ref", "oneway", "osm_id", "bridge", "tunnel"):
        if normalized_field(fields.get(key)) != normalized_field(getattr(road, key, None)):
            return False
    return all(
        riyadh_decimal_eq(fields.get(key), getattr(road, key, None))
        for key in ("maxspeed", "code", "layer")
    )
