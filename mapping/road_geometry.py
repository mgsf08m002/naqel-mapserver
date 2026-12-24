"""Road shapes: checks on incoming GeoJSON (WGS84) and conversion for the road network."""

from __future__ import annotations

import json
import math
from typing import Any

from django.contrib.gis.geos import GEOSGeometry, LineString, MultiLineString

NETWORK_SRID = 3857

# Roads must lie inside the Riyadh area (west, south, east, north): the network plus about 60 km.
ROAD_AREA_BOUNDS = (45.4, 23.7, 48.0, 25.8)

# Two roads are the same road when this share of one lies within the corridor of the other.
# The corridor shrinks for very short roads, so a link between two roads is not taken for a copy.
SAME_ROAD_CORRIDOR_M = 3.0
SAME_ROAD_CORRIDOR_LENGTH_SHARE = 0.1
SAME_ROAD_SHARE = 0.8

# About 1 cm: absorbs rounding between the server and the browser, never a real move.
_COORDINATE_TOLERANCE = 1e-7


class RoadGeometryError(ValueError):
    """The shape cannot be a road. ``message_key`` is the UI string that explains why."""

    def __init__(self, message_key: str):
        super().__init__(message_key)
        self.message_key = message_key


def line_parts(geometry: Any) -> list[list[tuple[float, float]]]:
    """Every part of a LineString or MultiLineString as 2D points; empty when malformed."""
    if not isinstance(geometry, dict):
        return []
    coordinates = geometry.get("coordinates")
    if geometry.get("type") == "LineString":
        coordinates = [coordinates]
    elif geometry.get("type") != "MultiLineString":
        return []
    try:
        return [[(float(p[0]), float(p[1])) for p in part] for part in coordinates]
    except (TypeError, ValueError, IndexError):
        return []


def checked_road_geometry(geometry: Any) -> dict[str, Any]:
    """The shape as clean 2D GeoJSON, or RoadGeometryError when it cannot be a road."""
    parts = line_parts(geometry)
    if not parts or any(len(set(part)) < 2 for part in parts):
        raise RoadGeometryError("toast_invalid_geometry")
    points = [point for part in parts for point in part]
    if not all(math.isfinite(value) for point in points for value in point):
        raise RoadGeometryError("toast_invalid_geometry")
    west, south, east, north = ROAD_AREA_BOUNDS
    if not all(west <= lng <= east and south <= lat <= north for lng, lat in points):
        raise RoadGeometryError("road_outside_area")
    if len(parts) == 1:
        return {"type": "LineString", "coordinates": [list(p) for p in parts[0]]}
    return {
        "type": "MultiLineString",
        "coordinates": [[list(p) for p in part] for part in parts],
    }


def same_road_geometry(first: Any, second: Any) -> bool:
    """True when both shapes have the same parts and points."""
    parts_a, parts_b = line_parts(first), line_parts(second)
    return [len(part) for part in parts_a] == [len(part) for part in parts_b] and all(
        abs(a - b) <= _COORDINATE_TOLERANCE
        for part_a, part_b in zip(parts_a, parts_b)
        for point_a, point_b in zip(part_a, part_b)
        for a, b in zip(point_a, point_b)
    )


def network_geometry(geometry: Any) -> MultiLineString:
    """WGS84 GeoJSON as the MultiLineString stored in riyadh_roads."""
    lines = [LineString(part, srid=4326) for part in line_parts(geometry)]
    geom = MultiLineString(lines, srid=4326)
    geom.transform(NETWORK_SRID)
    return geom


def wgs84_geojson(geom: GEOSGeometry) -> dict[str, Any]:
    if geom.srid and geom.srid != 4326:
        geom = geom.transform(4326, clone=True)
    return json.loads(geom.geojson)


def is_same_road(candidate: GEOSGeometry, others: GEOSGeometry) -> bool:
    """True when ``candidate`` runs along ``others`` for almost its whole length."""
    length = candidate.length
    if not length:
        return False
    corridor = min(SAME_ROAD_CORRIDOR_M, length * SAME_ROAD_CORRIDOR_LENGTH_SHARE)
    covered = candidate.intersection(others.buffer(corridor)).length
    return covered / length >= SAME_ROAD_SHARE
