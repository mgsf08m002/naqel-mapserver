"""Attribute values from uploaded layers, turned into what the riyadh_roads columns accept."""

from __future__ import annotations

import math
import re
from typing import Any

from .models import RiyadhRoad

_ONEWAY = {
    # Along the line, against it, or both ways: the codes the network already uses.
    **dict.fromkeys(("f", "yes", "y", "true", "1"), "F"),
    **dict.fromkeys(("t", "-1", "reverse"), "T"),
    **dict.fromkeys(("b", "no", "n", "false", "0"), "B"),
}
_FALSE_WORDS = {"f", "false", "no", "n", "0"}
_KM_PER_MILE = 1.609344
_LAYER_LIMIT = 1e8


def clean_road_columns(fields: dict[str, Any]) -> dict[str, Any]:
    """Column values for a new road. A value the column cannot hold becomes empty."""
    return {
        "fclass": _text(fields.get("fclass"), "fclass").lower(),
        "ref": _text(fields.get("ref"), "ref"),
        "osm_id": _text(_whole(fields.get("osm_id")), "osm_id"),
        "oneway": _ONEWAY.get(_word(fields.get("oneway")), ""),
        "bridge": _flag(fields.get("bridge")),
        "tunnel": _flag(fields.get("tunnel")),
        "maxspeed": _speed(fields.get("maxspeed")),
        "layer": _layer(fields.get("layer")),
    }


def _word(value: Any) -> str:
    return _text(_whole(value)).lower()


def _whole(value: Any) -> Any:
    """Numeric fields arrive as 1.0; the text form should be 1."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _text(value: Any, column: str | None = None) -> str:
    text = "" if value is None else str(value).replace("\x00", "").strip()
    if column and len(text) > RiyadhRoad._meta.get_field(column).max_length:
        return ""
    return text


def _flag(value: Any) -> str:
    word = _word(value)
    if not word:
        return ""
    return "F" if word in _FALSE_WORDS else "T"


def _speed(value: Any) -> float | None:
    """km/h. OpenStreetMap writes other units as text, for example "50 mph"."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(mph|km/?h|kph)?", _word(value))
    if not match:
        return None
    speed = float(match[1])
    return round(speed * _KM_PER_MILE) if match[2] == "mph" else speed


def _layer(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and abs(number) < _LAYER_LIMIT else None
