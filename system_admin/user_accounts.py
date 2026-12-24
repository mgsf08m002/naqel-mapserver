"""Creating accounts, changing who they belong to, and checking what they own."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.db import transaction

from auth.identity import email_error, normalize_email
from config.ui_strings import t
from layer_uploader.models import Layer
from mapping.models import LineEditRequest

from .models import UserProfile


def set_full_name(user: User, full_name: str) -> None:
    first, _, rest = " ".join(full_name.split()).partition(" ")
    user.first_name = first
    user.last_name = rest


def clean_identity(data, lang: str, *, owner: User | None = None) -> tuple[str, str, list[str]]:
    """Return ``(full_name, email, errors)`` from submitted form or JSON data."""
    full_name = str(data.get("full_name") or "").strip()
    email = normalize_email(data.get("email"))
    errors = []
    if not full_name:
        errors.append(t(lang, "full_name_required"))
    if error := email_error(email, owner=owner):
        errors.append(t(lang, error))
    return full_name, email, errors


def draft_user(full_name: str, email: str, **fields) -> User:
    """An unsaved user, so password rules can compare against the name and email."""
    user = User(username=email, email=email, **fields)
    set_full_name(user, full_name)
    return user


@transaction.atomic
def create_account(user: User, password: str, **profile_fields) -> User:
    user.set_password(password)
    user.save()
    UserProfile(user=user, **profile_fields).set_account_creation_datetime()
    return user


def has_work_history(user: User) -> bool:
    """Edits, reviews and layers must keep pointing at the person who made them."""
    return (
        LineEditRequest.objects.filter(requester=user).exists()
        or LineEditRequest.objects.filter(reviewed_by=user).exists()
        or Layer.objects.filter(uploaded_by=user).exists()
    )
