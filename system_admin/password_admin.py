"""Password changes and forgot-password requests."""
from __future__ import annotations

from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from auth.access import portal_namespace
from auth.identity import find_user_by_email
from config.riyadh_time import start_of_next_riyadh_month, start_of_riyadh_month
from config.ui_strings import t
from security.session_meta import end_sessions, stamp_session_metadata

from .models import PasswordChangeEvent, PasswordResetRequest, UserProfile


def submit_password_reset_request(email: str, *, requester_ip: str) -> None:
    """
    Queue a reset request for an active manager or editor.

    Deliberately returns nothing: the caller must not reveal whether the account exists.
    A second request while one is waiting changes nothing.
    """
    user = find_user_by_email(email)
    if user is None or not user.is_active or user.is_superuser or not portal_namespace(user):
        return
    PasswordResetRequest.objects.get_or_create(
        user=user,
        status=PasswordResetRequest.Status.PENDING,
        defaults={"requester_ip": requester_ip or None},
    )


@transaction.atomic
def set_own_password(request, password: str, *, source: str) -> None:
    """Change the signed-in user's password, keep this browser, sign out all others."""
    user = request.user
    user.set_password(password)
    user.save(update_fields=["password"])
    profile, _ = UserProfile.objects.get_or_create(user=user)
    if not profile.password_setup_completed:
        profile.password_setup_completed = True
        profile.save(update_fields=["password_setup_completed", "updated_at"])
        user.profile = profile
    PasswordChangeEvent.objects.create(user=user, changed_by=user, source=source)
    update_session_auth_hash(request, user)  # issues a new session key
    stamp_session_metadata(request)
    end_sessions(user, keep_key=request.session.session_key)


@transaction.atomic
def apply_admin_temporary_password(
    *,
    target: User,
    new_password: str,
    changed_by: User,
    source: str,
    reset_request: PasswordResetRequest | None = None,
    admin_note: str = "",
    lang: str = "en",
) -> None:
    """Set a temporary password, require a personal one at next sign-in, and end all sessions."""
    target.set_password(new_password)
    target.save(update_fields=["password"])
    UserProfile.objects.update_or_create(user=target, defaults={"password_setup_completed": False})

    if reset_request is not None:
        _close_request(
            reset_request, PasswordResetRequest.Status.RESOLVED, by=changed_by, note=admin_note
        )
    else:
        for pending in target.password_reset_requests.filter(
            status=PasswordResetRequest.Status.PENDING
        ):
            _close_request(
                pending,
                PasswordResetRequest.Status.DISMISSED,
                by=changed_by,
                note=t(lang, "pwd_admin_note_cancelled"),
            )

    PasswordChangeEvent.objects.create(
        user=target, changed_by=changed_by, source=source, request=reset_request
    )
    end_sessions(target)


def dismiss_password_reset_request(
    *, reset_request: PasswordResetRequest, dismissed_by: User, admin_note: str = ""
) -> None:
    _close_request(
        reset_request, PasswordResetRequest.Status.DISMISSED, by=dismissed_by, note=admin_note
    )


def _close_request(reset_request: PasswordResetRequest, status: str, *, by: User, note: str) -> None:
    reset_request.status = status
    reset_request.resolved_at = timezone.now()
    reset_request.resolved_by = by
    reset_request.admin_note = note
    reset_request.save(update_fields=["status", "resolved_at", "resolved_by", "admin_note"])


def pending_request_count() -> int:
    return PasswordResetRequest.objects.filter(status=PasswordResetRequest.Status.PENDING).count()


def password_changes_this_month_count() -> int:
    """Count password changes in the current Asia/Riyadh calendar month."""
    return PasswordChangeEvent.objects.filter(
        created_at__gte=start_of_riyadh_month(),
        created_at__lt=start_of_next_riyadh_month(),
    ).count()
