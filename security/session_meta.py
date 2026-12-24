"""Shared session metadata helpers for Active Sessions."""

from __future__ import annotations

from datetime import timedelta

from django.contrib.sessions.models import Session
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from config.http import client_ip
from security.models import UserSession

USER_AGENT_MAX_LEN = 512
LAST_SEEN_MIN_INTERVAL = timedelta(seconds=60)
IP_UA_REFRESH_INTERVAL = timedelta(minutes=5)

ICON_BROWSERS = frozenset(
    {"chrome", "edge", "firefox", "opera", "safari", "brave", "samsung", "chromium"}
)

_BROWSER_LABELS = {
    "chrome": "Chrome",
    "edge": "Edge",
    "firefox": "Firefox",
    "opera": "Opera",
    "safari": "Safari",
    "brave": "Brave",
    "samsung": "Samsung Internet",
    "chromium": "Chromium",
    "other": "Unknown browser",
}


def get_user_agent(request) -> str:
    return (request.META.get("HTTP_USER_AGENT") or "")[:USER_AGENT_MAX_LEN]


def detect_browser(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    if not ua:
        return "other"
    if "edg/" in ua or "edgios" in ua or "edga/" in ua:
        return "edge"
    if "opr/" in ua or "opera" in ua:
        return "opera"
    if "brave" in ua:
        return "brave"
    if "samsungbrowser" in ua:
        return "samsung"
    if "firefox/" in ua or "fxios/" in ua:
        return "firefox"
    if "chrome/" in ua or "crios/" in ua:
        return "chrome"
    if "chromium" in ua:
        return "chromium"
    if "safari/" in ua and "chrome" not in ua and "chromium" not in ua:
        return "safari"
    return "other"


def browser_display_name(browser_key: str) -> str:
    return _BROWSER_LABELS.get((browser_key or "other").lower(), _BROWSER_LABELS["other"])


def browser_has_icon(browser_key: str) -> bool:
    return (browser_key or "").lower() in ICON_BROWSERS


def detect_os(user_agent: str) -> str:
    ua = user_agent or ""
    low = ua.lower()
    if not low:
        return "Unknown OS"
    if "android" in low:
        return "Android"
    if "iphone" in low or "ipad" in low or "ipod" in low or "ios" in low:
        return "iOS"
    if "mac os x" in low or "macintosh" in low:
        return "macOS"
    if "windows nt 10" in low or "windows nt 11" in low:
        return "Windows"
    if "windows" in low:
        return "Windows"
    if "cros" in low:
        return "Chrome OS"
    if "linux" in low:
        return "Linux"
    return "Unknown OS"


def detect_device_type(user_agent: str) -> str:
    low = (user_agent or "").lower()
    if not low:
        return UserSession.DeviceType.UNKNOWN
    if "ipad" in low or ("android" in low and "mobile" not in low) or "tablet" in low:
        return UserSession.DeviceType.TABLET
    if (
        "mobi" in low
        or "iphone" in low
        or "ipod" in low
        or "android" in low
        or "windows phone" in low
    ):
        return UserSession.DeviceType.MOBILE
    return UserSession.DeviceType.DESKTOP


def _parse_iso(value: str | None):
    return parse_datetime(value) if value else None


def _stale(previous_iso: str | None, interval: timedelta) -> bool:
    previous = _parse_iso(previous_iso)
    if previous is None:
        return True
    return timezone.now() - previous >= interval


def _ensure_session_key(request) -> str | None:
    if not request.session.session_key:
        request.session.save()
    return request.session.session_key


def sync_user_session_record(request) -> None:
    """Copy the current session's metadata to its UserSession row."""
    session = request.session
    session_key = _ensure_session_key(request)
    user_agent = session.get("user_agent", "")
    now = timezone.now()
    UserSession.objects.update_or_create(
        session_key=session_key,
        defaults={
            "user": request.user,
            "client_ip": session.get("client_ip", ""),
            "user_agent": user_agent,
            "browser": detect_browser(user_agent),
            "os_name": detect_os(user_agent),
            "device_type": detect_device_type(user_agent),
            "created_at": _parse_iso(session.get("session_created_at")) or now,
            "last_seen_at": _parse_iso(session.get("last_seen_at")) or now,
        },
    )


def stamp_session_metadata(request) -> None:
    """Record the device on a session that was just created or given a new key."""
    session = request.session
    now_iso = timezone.now().isoformat()
    session["client_ip"] = client_ip(request)
    session["user_agent"] = get_user_agent(request)
    session.setdefault("session_created_at", now_iso)
    session["last_seen_at"] = now_iso
    session["session_meta_refreshed_at"] = now_iso
    sync_user_session_record(request)


def touch_session_activity(request) -> None:
    """Throttled activity + identity refresh, then sync UserSession when writing."""
    session = request.session
    now_iso = timezone.now().isoformat()

    if "session_created_at" not in session:
        session["session_created_at"] = now_iso

    missing_ip = not session.get("client_ip")
    missing_ua = not session.get("user_agent")
    refresh_identity = missing_ip or missing_ua or _stale(
        session.get("session_meta_refreshed_at"),
        IP_UA_REFRESH_INTERVAL,
    )
    refresh_seen = _stale(session.get("last_seen_at"), LAST_SEEN_MIN_INTERVAL)

    if not refresh_identity and not refresh_seen:
        return

    if refresh_identity:
        session["client_ip"] = client_ip(request)
        session["user_agent"] = get_user_agent(request)
        session["session_meta_refreshed_at"] = now_iso

    if refresh_seen or refresh_identity:
        session["last_seen_at"] = now_iso

    sync_user_session_record(request)


def delete_user_session_record(session_key: str | None) -> None:
    if not session_key:
        return
    UserSession.objects.filter(session_key=session_key).delete()


def end_sessions(user, *, keep_key: str | None = None) -> int:
    """Sign ``user`` out everywhere, except in the session ``keep_key``."""
    records = UserSession.objects.filter(user=user).exclude(session_key=keep_key)
    keys = list(records.values_list("session_key", flat=True))
    Session.objects.filter(session_key__in=keys).delete()
    records.filter(session_key__in=keys).delete()
    return len(keys)


def purge_expired_sessions() -> None:
    """Drop expired sessions and the device records they leave behind."""
    Session.objects.filter(expire_date__lt=timezone.now()).delete()
    UserSession.objects.exclude(session_key__in=Session.objects.values("session_key")).delete()
