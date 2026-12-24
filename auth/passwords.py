"""The password rules (settings.AUTH_PASSWORD_VALIDATORS) with localized messages."""

from __future__ import annotations

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from config.ui_strings import t

_MESSAGE_KEYS = {
    "password_too_short": "password_min",
    "password_too_common": "password_too_common",
    "password_too_similar": "password_too_similar",
    "password_entirely_numeric": "password_entirely_numeric",
}


def password_errors(
    password: str, confirm: str, *, user, lang: str, must_differ: bool = False
) -> list[str]:
    """
    Problems with a new password for ``user``. Passwords are never trimmed.

    ``must_differ`` also rejects the current password. It is for people changing their own.
    """
    if not password or not confirm:
        return [t(lang, "pwd_both_required")]
    if password != confirm:
        return [t(lang, "passwords_mismatch")]
    if must_differ and user.check_password(password):
        return [t(lang, "password_unchanged")]
    try:
        validate_password(password, user)
    except ValidationError as exc:
        return [t(lang, _MESSAGE_KEYS[error.code]) for error in exc.error_list]
    return []
