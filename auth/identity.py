"""
One identity per person: a lowercase email that is also the username.

The ``pre_save`` handler covers every way a user can be saved (pages, createsuperuser, shell).
Migration 0002 adds the matching case-insensitive unique indexes.
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models.signals import pre_save
from django.dispatch import receiver

USERNAME_MAX_LENGTH = User._meta.get_field("username").max_length


def normalize_email(value) -> str:
    if not isinstance(value, str) or "\x00" in value:
        return ""
    return value.strip().lower()


@receiver(pre_save, sender=User, dispatch_uid="auth.normalize_identity")
def normalize_identity(sender, instance, raw=False, **kwargs):
    if raw:
        return
    instance.email = normalize_email(instance.email)
    instance.username = instance.email or normalize_email(instance.username)


def find_user_by_email(email) -> User | None:
    email = normalize_email(email)
    return User.objects.filter(username=email).first() if email else None


def email_error(email: str, *, owner: User | None = None) -> str:
    """UI string key for the problem with a normalized ``email``, or an empty string."""
    if not email:
        return "email_required"
    try:
        validate_email(email)
    except ValidationError:
        return "email_invalid"
    if len(email) > USERNAME_MAX_LENGTH:
        return "email_invalid"
    taken = User.objects.filter(username=email)
    if owner is not None:
        taken = taken.exclude(pk=owner.pk)
    return "user_exists" if taken.exists() else ""
