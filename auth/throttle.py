"""
Attempt limits for sign-in, reset requests and password checks.

Counters live in PostgreSQL because the default cache is private to each worker process.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import timedelta

from django.db import connection
from django.utils import timezone

from .models import AuthThrottle


@dataclass(frozen=True)
class Limit:
    name: str
    attempts: int
    window: timedelta


# One person mistyping hits the first limit. The account limit slows guessing spread over many
# addresses, and stays high enough that a single address cannot lock the owner out.
LOGIN_PER_ACCOUNT_AND_ADDRESS = Limit("login-pair", 5, timedelta(minutes=15))
LOGIN_PER_ADDRESS = Limit("login-address", 100, timedelta(minutes=15))
LOGIN_PER_ACCOUNT = Limit("login-account", 100, timedelta(hours=1))
RESET_REQUEST_PER_ADDRESS = Limit("reset-address", 10, timedelta(hours=1))
PASSWORD_CHECK_PER_USER = Limit("password-check", 5, timedelta(minutes=15))


def _key(limit: Limit, subject) -> str:
    return hashlib.sha256(f"{limit.name}:{subject}".encode()).hexdigest()


def allow(limit: Limit, subject) -> bool:
    """Count one attempt and say whether it is still within ``limit``."""
    now = timezone.now()
    table = AuthThrottle._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            INSERT INTO {table} AS t (key, attempts, expires_at) VALUES (%s, 1, %s)
            ON CONFLICT (key) DO UPDATE SET
                attempts = CASE WHEN t.expires_at <= %s THEN 1 ELSE t.attempts + 1 END,
                expires_at = CASE WHEN t.expires_at <= %s THEN EXCLUDED.expires_at ELSE t.expires_at END
            RETURNING attempts
            """,
            [_key(limit, subject), now + limit.window, now, now],
        )
        return cursor.fetchone()[0] <= limit.attempts


def allow_login(email: str, address: str) -> bool:
    # Stops at the first refusal, so a blocked address no longer adds to the account's counter.
    return (
        allow(LOGIN_PER_ADDRESS, address)
        and allow(LOGIN_PER_ACCOUNT_AND_ADDRESS, f"{email}|{address}")
        and allow(LOGIN_PER_ACCOUNT, email)
    )


def clear(limit: Limit, subject) -> None:
    AuthThrottle.objects.filter(key=_key(limit, subject)).delete()


def clear_login(email: str, address: str) -> None:
    clear(LOGIN_PER_ACCOUNT_AND_ADDRESS, f"{email}|{address}")


def purge_expired() -> None:
    AuthThrottle.objects.filter(expires_at__lte=timezone.now()).delete()
