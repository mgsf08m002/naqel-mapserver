from django.contrib.sessions.models import Session
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from auth.access import portal_api
from config.api_errors import json_api_error
from config.http import json_object
from config.ui_strings import t

from .models import UserSession
from .session_meta import (
    browser_display_name,
    browser_has_icon,
    end_sessions,
    sync_user_session_record,
)

_DEVICE_LABEL_KEYS = {
    UserSession.DeviceType.DESKTOP: "sec_device_desktop",
    UserSession.DeviceType.MOBILE: "sec_device_mobile",
    UserSession.DeviceType.TABLET: "sec_device_tablet",
    UserSession.DeviceType.UNKNOWN: "sec_device_unknown",
}


def _browser_label(browser: str, lang: str) -> str:
    if not browser or browser == "other":
        return t(lang, "sec_unknown_browser")
    return browser_display_name(browser)


def _session_payload(record: UserSession, *, current_key: str, lang: str) -> dict:
    """Session keys are sign-in credentials, so clients only ever see the record id."""
    return {
        "id": record.pk,
        "is_current": record.session_key == current_key,
        "ip_address": record.client_ip,
        "browser": record.browser,
        "browser_label": _browser_label(record.browser, lang),
        "browser_has_icon": browser_has_icon(record.browser),
        "os_name": record.os_name,
        "device_type_label": t(lang, _DEVICE_LABEL_KEYS[record.device_type]),
        "created_at": record.created_at.isoformat(),
        "last_seen_at": record.last_seen_at.isoformat(),
    }


@portal_api()
@require_GET
def active_sessions_api(request):
    """The signed-in user's devices, this one first, then the most recently active."""
    sync_user_session_record(request)
    current_key = request.session.session_key
    live_keys = Session.objects.filter(expire_date__gt=timezone.now()).values("session_key")
    records = sorted(
        UserSession.objects.filter(user=request.user, session_key__in=live_keys),
        key=lambda record: (record.session_key == current_key, record.last_seen_at),
        reverse=True,
    )
    return JsonResponse(
        {
            "success": True,
            "sessions": [
                _session_payload(record, current_key=current_key, lang=request.ui_language)
                for record in records
            ],
        }
    )


@portal_api()
@require_POST
def terminate_session_api(request):
    """Sign out one other device. This device uses the normal logout button."""
    record_id = (json_object(request) or {}).get("id")
    if not isinstance(record_id, int):
        return json_api_error(request, status=400, message_key="toast_refresh_try_again")
    record = (
        UserSession.objects.filter(user=request.user, pk=record_id)
        .exclude(session_key=request.session.session_key)
        .first()
    )
    if record is None:
        return json_api_error(request, status=404, message_key="toast_refresh_try_again")
    Session.objects.filter(session_key=record.session_key).delete()
    record.delete()
    return JsonResponse({"success": True})


@portal_api()
@require_POST
def terminate_other_sessions_api(request):
    ended = end_sessions(request.user, keep_key=request.session.session_key)
    return JsonResponse({"success": True, "sessions_terminated": ended})
