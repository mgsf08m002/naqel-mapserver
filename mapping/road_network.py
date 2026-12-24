"""Every read and write of a single road in the live riyadh_roads table.

A road is identified by ``id``, the number the map tiles carry. ``gid`` is only the table's
primary key and must not be used to look up a road.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from contextlib import contextmanager
from typing import Any

from django.db import connections, transaction

from .models import RiyadhRoad
from .riyadh_fclass import fclass_code
from .road_geometry import (
    NETWORK_SRID,
    SAME_ROAD_CORRIDOR_LENGTH_SHARE,
    SAME_ROAD_CORRIDOR_M,
    SAME_ROAD_SHARE,
    network_geometry,
    wgs84_geojson,
)
from .road_labels import split_road_label

ROADS_DB = "riyadh_roads"

_COMPARE_BATCH_SIZE = 1000
# Nearby roads are clipped to the candidate's surroundings, so a long highway stays cheap.
_NOT_ON_NETWORK_SQL = """
WITH candidate AS (
    SELECT position, geom, ST_Length(geom) AS length,
           LEAST(%(corridor)s, ST_Length(geom) * %(corridor_share)s) AS corridor
    FROM (
        SELECT position, ST_GeomFromWKB(wkb, %(srid)s) AS geom
        FROM unnest(%(wkbs)s::bytea[]) WITH ORDINALITY AS input (wkb, position)
    ) AS shapes
)
SELECT c.position
FROM candidate c
WHERE NOT EXISTS (
    SELECT
    FROM riyadh_roads r
    WHERE r.geom && ST_Expand(c.geom, c.corridor)
    HAVING ST_Length(ST_Intersection(c.geom, ST_Buffer(
        ST_Collect(ST_ClipByBox2D(r.geom, ST_Expand(c.geom, c.corridor * 2)::box2d)), c.corridor
    ))) >= c.length * %(same_share)s
)
ORDER BY c.position
"""


@contextmanager
def roads_transaction():
    """One transaction over both databases.

    The road network commits first, so a failed road write also undoes the local rows.
    """
    with transaction.atomic(), transaction.atomic(using=ROADS_DB):
        yield


def find_road(road_id: int) -> RiyadhRoad | None:
    return RiyadhRoad.objects.filter(id=float(road_id)).first()


def road_geometry(road: RiyadhRoad) -> dict[str, Any]:
    return wgs84_geojson(road.geom)


def road_version(road: RiyadhRoad) -> str:
    """Changes whenever the road's name, type or shape changes.

    The editor sends it back on save, so an old tab cannot overwrite newer work. Closure is
    left out because closing a road is live at once and must not interrupt someone's edit.
    """
    state = "\x1f".join([road.name or "", road.name_en or "", road.name_ar or "", road.fclass or ""])
    return hashlib.sha256(state.encode() + bytes(road.geom.wkb)).hexdigest()[:20]


def road_already_on_network(geometry: dict[str, Any]) -> bool:
    """True when the live network already has a road along this path."""
    return not roads_not_on_network([geometry])


def roads_not_on_network(geometries: Sequence[dict[str, Any]]) -> list[int]:
    """Positions of the shapes that the live network does not have yet.

    A road that only touches, crosses or partly follows existing roads is new. The rule is the
    same as road_geometry.is_same_road; here the database applies it to many roads at once.
    """
    new: list[int] = []
    with connections[ROADS_DB].cursor() as cursor:
        for start in range(0, len(geometries), _COMPARE_BATCH_SIZE):
            batch = geometries[start : start + _COMPARE_BATCH_SIZE]
            cursor.execute(
                _NOT_ON_NETWORK_SQL,
                {
                    "wkbs": [bytes(network_geometry(geometry).wkb) for geometry in batch],
                    "srid": NETWORK_SRID,
                    "corridor": SAME_ROAD_CORRIDOR_M,
                    "corridor_share": SAME_ROAD_CORRIDOR_LENGTH_SHARE,
                    "same_share": SAME_ROAD_SHARE,
                },
            )
            new.extend(start + position - 1 for (position,) in cursor.fetchall())
    return new


def label_columns(label: str | None) -> dict[str, Any]:
    """Name columns for one typed label.

    The other language is cleared, so a renamed road never shows its old name there.
    """
    text = (label or "").strip()
    name_en, name_ar = split_road_label(text)
    return {"name": text, "name_en": name_en or None, "name_ar": name_ar or None}


def add_road(geometry: dict[str, Any], columns: dict[str, Any]) -> int:
    """Insert a road and return its id.

    The number comes from the table's sequence, so parallel inserts never collide and the
    number of a deleted road is never given to a new one.
    """
    geom = network_geometry(geometry)
    columns = {**columns, "code": fclass_code(columns["fclass"])}
    road_id = _next_road_id()
    RiyadhRoad.objects.create(
        gid=road_id, id=float(road_id), geom=geom, shape_length=round(geom.length, 6), **columns
    )
    return road_id


def _next_road_id() -> int:
    with connections[ROADS_DB].cursor() as cursor:
        while True:
            cursor.execute("SELECT nextval(pg_get_serial_sequence('riyadh_roads', 'gid'))")
            road_id = cursor.fetchone()[0]
            # Older roads were numbered separately from the sequence.
            cursor.execute(
                "SELECT EXISTS (SELECT FROM riyadh_roads WHERE id = %s OR gid = %s)",
                [road_id, road_id],
            )
            if not cursor.fetchone()[0]:
                return road_id


def update_road(
    road: RiyadhRoad, *, geometry: dict[str, Any] | None = None, columns: dict[str, Any]
) -> None:
    """Write only what changed; every other column keeps its value. The code follows the type."""
    changes = dict(columns)
    if "fclass" in changes:
        changes["code"] = fclass_code(changes["fclass"])
    if geometry is not None:
        changes["geom"] = network_geometry(geometry)
        changes["shape_length"] = round(changes["geom"].length, 6)
    if not changes:
        return
    for name, value in changes.items():
        setattr(road, name, value)
    road.save(update_fields=list(changes))
