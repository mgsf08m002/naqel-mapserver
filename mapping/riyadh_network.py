"""Shared helpers for the live Riyadh road network (PostGIS + MVT tiles)."""

from __future__ import annotations

import time
from pathlib import Path

from django.conf import settings
from django.db.models import F
from django.db.models.functions import Greatest

from .models import MapDataVersion


def publish_riyadh_tiles_version() -> int:
    """Move the shared map version forward after a change to riyadh_roads.

    It is stored in the database because every server process and every open map must see it.
    """
    MapDataVersion.objects.get_or_create(pk=1, defaults={"tiles_version": 0})
    MapDataVersion.objects.filter(pk=1).update(
        tiles_version=Greatest(F("tiles_version") + 1, time.time_ns() // 1_000_000)
    )
    return current_riyadh_tiles_version()


def current_riyadh_tiles_version() -> int:
    version, _created = MapDataVersion.objects.get_or_create(
        pk=1, defaults={"tiles_version": time.time_ns() // 1_000_000}
    )
    return version.tiles_version


def symbology_sync_version_ms() -> int:
    """Version stamp for symbology.json / labeling.json used by companion map apps."""
    stamps: list[int] = []
    base = Path(settings.BASE_DIR)
    for rel in ("symbology/symbology.json", "symbology/labeling.json"):
        path = base / rel
        if path.is_file():
            stamps.append(int(path.stat().st_mtime * 1000))
    try:
        from symbology.feature_catalog import get_catalog

        catalog_version = get_catalog().get("version")
        if catalog_version is not None:
            stamps.append(int(catalog_version))
    except Exception:
        pass
    return max(stamps) if stamps else 0


def riyadh_map_sync_payload() -> dict[str, int]:
    """Public sync payload for GeoTrak Maps companion clients (soft MVT reload on change)."""
    return {
        "tiles_version": current_riyadh_tiles_version(),
        "symbology_version": symbology_sync_version_ms(),
    }


def riyadh_tiles_absolute_url(request) -> str:
    """
    Absolute same-origin tile URL template for MapLibre ({z}/{x}/{y} placeholders).

    Nginx serves it: auth_request checks the session cookie (tile_access), then
    proxies to Martin. MapLibre workers need an absolute URL, not a relative one.
    """
    base_path = getattr(settings, "TILES_PUBLIC_PATH", "")
    if not base_path:
        return ""
    return (
        f"{request.scheme}://{request.get_host()}"
        f"{base_path}/riyadh_roads/{{z}}/{{x}}/{{y}}"
    )
