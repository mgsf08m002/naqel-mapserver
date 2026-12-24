"""Road names: one name in the editor, separate English and Arabic names in the network."""

from __future__ import annotations

import re

ROAD_NAME_MAX_LENGTH = 100

_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_LATIN = re.compile(r"[A-Za-z]")


def split_road_label(label: str | None) -> tuple[str, str]:
    """(English, Arabic) name for one typed label. A mixed label counts as English."""
    text = (label or "").strip()
    if _ARABIC.search(text) and not _LATIN.search(text):
        return "", text
    return text, ""


def road_display_name(road, language: str | None = "en") -> str:
    """The name shown in this UI language, falling back to the other language."""
    names = [road.name_en, road.name_ar, road.name]
    if (language or "en").startswith("ar"):
        names = [road.name_ar, road.name_en, road.name]
    return next((name.strip() for name in names if name and name.strip()), "")


def is_road_label(road, label: str | None) -> bool:
    """True when ``label`` is already one of the road's names, in either language."""
    text = (label or "").strip()
    names = {(name or "").strip() for name in (road.name, road.name_en, road.name_ar)}
    return text in names if text else not any(names)
