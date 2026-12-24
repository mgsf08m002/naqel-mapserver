"""Small request helpers shared by every app."""

from __future__ import annotations

import json

from django.utils.http import url_has_allowed_host_and_scheme


def client_ip(request) -> str:
    """Caller address. The shared Nginx overwrites X-Forwarded-For, so it can be trusted."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (forwarded.split(",")[0] or request.META.get("REMOTE_ADDR") or "").strip()


def json_object(request) -> dict | None:
    """The JSON object in the request body, or None when the body is anything else."""
    try:
        data = json.loads(request.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def wants_json(request) -> bool:
    return (
        request.content_type == "application/json"
        or "application/json" in request.headers.get("Accept", "")
        or "/api/" in request.path
    )


def safe_redirect_path(request, candidate) -> str:
    """``candidate`` when it stays on this site, otherwise an empty string."""
    if isinstance(candidate, str) and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return ""
