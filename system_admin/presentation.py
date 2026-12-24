"""Localized dates and role names for the account and user pages."""

from config.riyadh_time import to_riyadh
from config.ui_strings import t


_MONTHS_EN_SHORT = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)
_MONTHS_EN_FULL = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_MONTHS_AR = (
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
)


def format_date(value, lang: str, *, full: bool = False) -> str | None:
    """Localized calendar date (Asia/Riyadh wall clock)."""
    value = to_riyadh(value)
    if value is None:
        return None
    day = value.day
    month_index = value.month - 1
    year = value.year
    if lang == "ar":
        return f"{day} {_MONTHS_AR[month_index]} {year}"
    months = _MONTHS_EN_FULL if full else _MONTHS_EN_SHORT
    return f"{months[month_index]} {day}, {year}"


def format_time(value, lang: str) -> str | None:
    """Localized clock time (Asia/Riyadh wall clock)."""
    value = to_riyadh(value)
    if value is None:
        return None
    hour = value.hour
    minute = value.minute
    hour12 = hour % 12 or 12
    if lang == "ar":
        suffix = "ص" if hour < 12 else "م"
        return f"{hour12}:{minute:02d} {suffix}"
    suffix = "AM" if hour < 12 else "PM"
    return f"{hour12}:{minute:02d} {suffix}"


def format_datetime(value, lang: str) -> str | None:
    """Localized date + time (Asia/Riyadh)."""
    if value is None:
        return None
    return (
        f"{format_date(value, lang)} "
        f"{t(lang, 'date_at')} "
        f"{format_time(value, lang)}"
    )


def account_created_display(profile, lang: str) -> str | None:
    if not profile or not profile.account_creation_date:
        return None
    date_part = format_date(profile.account_creation_date, lang)
    if not profile.account_creation_time:
        return date_part
    return (
        f"{date_part} {t(lang, 'date_at')} "
        f"{format_time(profile.account_creation_time, lang)}"
    )


def role_label(role: str | None, lang: str) -> str:
    return t(lang, f"role_{role}") if role else t(lang, "not_assigned")
