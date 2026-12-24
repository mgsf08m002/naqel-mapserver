"""Roads with an edit waiting for review. They stay locked until it is approved or rejected."""

from __future__ import annotations

from typing import Any

from .models import LineEditRequest
from .road_geometry import SAME_ROAD_CORRIDOR_M, is_same_road, network_geometry


def find_pending_edit(road_id: int) -> LineEditRequest | None:
    """The request that locks this road, if any."""
    return (
        LineEditRequest.objects.filter(
            status="pending", is_riyadh_road=True, riyadh_road_id=road_id
        )
        .order_by("id")
        .first()
    )


def find_pending_new_road(geometry: dict[str, Any]) -> LineEditRequest | None:
    """A new road along the same path that already waits for review, if any."""
    drawn = network_geometry(geometry)
    nearby = drawn.buffer(SAME_ROAD_CORRIDOR_M)
    pending = LineEditRequest.objects.filter(status="pending", is_riyadh_road=False)
    for request in pending.order_by("id").only("geometry").iterator():
        other = network_geometry(request.geometry)
        if other.intersects(nearby) and is_same_road(drawn, other):
            return request
    return None


def serialize_pending_road_locks() -> dict[str, Any]:
    """What the map highlights: ``roads`` on the network and drawn ``new_roads``."""
    roads: dict[int, dict[str, Any]] = {}
    new_roads: list[dict[str, Any]] = []
    for request in LineEditRequest.objects.filter(status="pending").order_by("id"):
        lock = {
            "request_id": request.id,
            "category": request.request_category or "road_attribute_edit",
            "geometry": request.geometry,
        }
        if not request.is_riyadh_road:
            new_roads.append(lock)
        elif request.riyadh_road_id is not None:
            roads.setdefault(
                request.riyadh_road_id, {"road_id": request.riyadh_road_id, **lock}
            )
    return {"roads": list(roads.values()), "new_roads": new_roads}
