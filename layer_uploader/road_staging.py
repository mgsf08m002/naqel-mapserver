"""Read the roads of an uploaded shapefile and keep the ones the network does not have."""

from __future__ import annotations

import json
import math
from collections import Counter
from typing import Any

from django.contrib.gis.geos import GEOSGeometry
from fiona.transform import transform_geom

from mapping.road_geometry import RoadGeometryError, checked_road_geometry, line_parts
from mapping.road_labels import ROAD_NAME_MAX_LENGTH
from mapping.road_network import roads_not_on_network

from .shapefile_io import open_shapefile
from .shapefile_properties import resolve_road_name_fields

ALREADY_ON_MAP = "already_on_map"
OUTSIDE_AREA = "outside_area"
NOT_A_LINE = "not_a_line"
NAME_TOO_LONG = "name_too_long"
REPEATED = "repeated"
# In the order the review page lists them.
SKIP_REASONS = (ALREADY_ON_MAP, OUTSIDE_AREA, NOT_A_LINE, NAME_TOO_LONG, REPEATED)


class _Skip(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def new_roads_in_shapefile(path: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Roads to review as ``{"geometry", "properties"}``, and how many were left out and why."""
    roads: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    seen: set[str] = set()
    with open_shapefile(path) as source:
        crs = source.crs
        for feature in source:
            try:
                road = _read_road(feature, crs)
            except _Skip as skip:
                skipped[skip.reason] += 1
                continue
            shape = json.dumps(road["geometry"])
            if shape in seen:
                skipped[REPEATED] += 1
                continue
            seen.add(shape)
            roads.append(road)

    new = roads_not_on_network([road["geometry"] for road in roads])
    if len(new) < len(roads):
        skipped[ALREADY_ON_MAP] = len(roads) - len(new)
    return [roads[index] for index in new], dict(skipped)


def _read_road(feature, crs) -> dict[str, Any]:
    properties = {key: _json_value(value) for key, value in feature.properties.items()}
    names = resolve_road_name_fields(properties)
    if any(len(names[key]) > ROAD_NAME_MAX_LENGTH for key in ("name_en", "name_ar")):
        raise _Skip(NAME_TOO_LONG)
    return {"geometry": _road_line(feature.geometry, crs), "properties": properties}


def _road_line(geometry, crs) -> dict[str, Any]:
    """The feature as a WGS84 road line. The outline of an area counts as a road."""
    if geometry is None:
        raise _Skip(NOT_A_LINE)
    shape = transform_geom(crs, "EPSG:4326", geometry).__geo_interface__
    if shape["type"] in ("Polygon", "MultiPolygon"):
        shape = json.loads(GEOSGeometry(json.dumps(shape)).boundary.geojson)
    parts = [part for part in line_parts(shape) if len(set(part)) > 1]
    try:
        return checked_road_geometry({"type": "MultiLineString", "coordinates": parts})
    except RoadGeometryError as exc:
        reason = OUTSIDE_AREA if exc.message_key == "road_outside_area" else NOT_A_LINE
        raise _Skip(reason) from exc


def _json_value(value: Any) -> Any:
    """Attribute values as JSON types. Dates and decimals become text."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return str(value)
