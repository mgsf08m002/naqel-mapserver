"""Tests for forgot-password requests and admin password reset flows."""
import re

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from auth import throttle
from system_admin.models import PasswordChangeEvent, PasswordResetRequest, UserProfile
from system_admin.password_admin import (
    apply_admin_temporary_password,
    dismiss_password_reset_request,
    submit_password_reset_request,
)


User = get_user_model()


def pending_request(user):
    """Ask for a reset like the forgot-password page does, and return the open request."""
    submit_password_reset_request(user.email, requester_ip="192.0.2.1")
    return PasswordResetRequest.objects.filter(
        user=user, status=PasswordResetRequest.Status.PENDING
    ).first()


class PasswordResetHelpersTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="admin@example.com",
            email="admin@example.com",
            password="adminpass123",
        )
        self.editor = User.objects.create_user(
            username="editor@example.com",
            email="editor@example.com",
            password="oldpass123",
        )
        UserProfile.objects.create(
            user=self.editor,
            role="editor",
            password_setup_completed=True,
        )
        self.inactive = User.objects.create_user(
            username="inactive@example.com",
            email="inactive@example.com",
            password="oldpass123",
            is_active=False,
        )
        UserProfile.objects.create(
            user=self.inactive,
            role="editor",
            password_setup_completed=True,
        )

    def test_eligible_user_gets_one_pending_request(self):
        first = pending_request(self.editor)
        self.assertEqual(first.requester_ip, "192.0.2.1")
        self.assertEqual(pending_request(self.editor), first)
        self.assertEqual(PasswordResetRequest.objects.count(), 1)

    def test_inactive_and_admin_accounts_are_ignored(self):
        self.assertIsNone(pending_request(self.inactive))
        self.assertIsNone(pending_request(self.admin))

    def test_can_ask_again_right_after_the_last_request_was_handled(self):
        apply_admin_temporary_password(
            target=self.editor,
            new_password="tempPass99",
            changed_by=self.admin,
            source=PasswordChangeEvent.Source.FORGOT_REQUEST,
            reset_request=pending_request(self.editor),
        )
        again = pending_request(self.editor)
        self.assertIsNotNone(again)
        dismiss_password_reset_request(reset_request=again, dismissed_by=self.admin)
        self.assertIsNotNone(pending_request(self.editor))

    def test_admin_direct_change_cancels_pending_and_forces_setup(self):
        pending_request(self.editor)
        apply_admin_temporary_password(
            target=self.editor,
            new_password="tempPass88",
            changed_by=self.admin,
            source=PasswordChangeEvent.Source.ADMIN_DIRECT,
        )
        self.editor.refresh_from_db()
        self.editor.profile.refresh_from_db()
        self.assertTrue(self.editor.check_password("tempPass88"))
        self.assertFalse(self.editor.profile.password_setup_completed)
        self.assertFalse(
            PasswordResetRequest.objects.filter(
                user=self.editor,
                status=PasswordResetRequest.Status.PENDING,
            ).exists()
        )
        self.assertEqual(
            PasswordChangeEvent.objects.filter(
                user=self.editor,
                source=PasswordChangeEvent.Source.ADMIN_DIRECT,
            ).count(),
            1,
        )


class ForgotPasswordViewTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.editor = User.objects.create_user(
            username="editor@example.com",
            email="editor@example.com",
            password="oldpass123",
        )
        UserProfile.objects.create(
            user=self.editor,
            role="editor",
            password_setup_completed=True,
        )

    def test_forgot_password_page_renders(self):
        response = self.client.get(reverse("auth:forgot_password"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Forgot password?")

    def test_answer_never_reveals_whether_the_account_exists(self):
        url = reverse("auth:forgot_password")
        answers = set()
        for email in ("missing@example.com", "Editor@Example.com ", "editor@example.com"):
            response = self.client.post(url, {"email": email})
            self.assertTrue(response.context["request_submitted"])
            answers.add(re.sub(r'value="[^"]*"', "", response.content.decode()))
        self.assertEqual(len(answers), 1)
        self.assertEqual(PasswordResetRequest.objects.get().user, self.editor)

    def test_requests_are_limited_per_address(self):
        url = reverse("auth:forgot_password")
        for _ in range(throttle.RESET_REQUEST_PER_ADDRESS.attempts):
            self.client.post(url, {"email": "missing@example.com"})
        response = self.client.post(url, {"email": "editor@example.com"})
        self.assertContains(response, "Too many attempts")
        self.assertFalse(PasswordResetRequest.objects.exists())


class AdminPasswordViewsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = User.objects.create_superuser(
            username="admin@example.com",
            email="admin@example.com",
            password="adminpass123",
        )
        self.editor = User.objects.create_user(
            username="editor@example.com",
            email="editor@example.com",
            password="oldpass123",
        )
        UserProfile.objects.create(
            user=self.editor,
            role="editor",
            password_setup_completed=True,
        )
        self.client.force_login(self.admin)

    def test_hub_shows_pending_count(self):
        pending_request(self.editor)
        response = self.client.get(reverse("system_admin:manage_passwords"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["pending_requests"], 1)

    def test_direct_change_password(self):
        pending_request(self.editor)
        search = self.client.post(
            reverse("system_admin:change_user_password"),
            {"intent": "search_user", "search_email": "editor@example.com"},
        )
        self.assertEqual(search.status_code, 200)
        self.assertEqual(search.context["user_to_change"], self.editor)

        result = self.client.post(
            reverse("system_admin:change_user_password"),
            {
                "intent": "set_password",
                "user_id": self.editor.pk,
                "new_password": "BrandNew99",
                "confirm_password": "BrandNew99",
            },
        )
        self.assertEqual(result.status_code, 200)
        self.assertContains(result, "BrandNew99")
        self.editor.refresh_from_db()
        self.editor.profile.refresh_from_db()
        self.assertTrue(self.editor.check_password("BrandNew99"))
        self.assertFalse(self.editor.profile.password_setup_completed)

    def test_resolve_request_from_queue(self):
        req = pending_request(self.editor)
        response = self.client.post(
            reverse("system_admin:password_requests"),
            {
                "intent": "reset_password",
                "request_id": req.pk,
                "new_password": "QueuePass99",
                "confirm_password": "QueuePass99",
            },
        )
        self.assertEqual(response.status_code, 200)
        req.refresh_from_db()
        self.assertEqual(req.status, PasswordResetRequest.Status.RESOLVED)
        self.editor.refresh_from_db()
        self.assertTrue(self.editor.check_password("QueuePass99"))
        self.assertEqual(
            PasswordChangeEvent.objects.filter(
                source=PasswordChangeEvent.Source.FORGOT_REQUEST
            ).count(),
            1,
        )

    def test_dismiss_request(self):
        req = pending_request(self.editor)
        response = self.client.post(
            reverse("system_admin:password_requests"),
            {"intent": "dismiss_request", "request_id": req.pk},
        )
        self.assertEqual(response.status_code, 200)
        req.refresh_from_db()
        self.assertEqual(req.status, PasswordResetRequest.Status.DISMISSED)

    def test_login_after_reset_redirects_to_password_setup(self):
        apply_admin_temporary_password(
            target=self.editor,
            new_password="TempLogin99",
            changed_by=self.admin,
            source=PasswordChangeEvent.Source.ADMIN_DIRECT,
        )
        self.client.logout()
        response = self.client.post(
            reverse("auth:login_api"),
            data='{"email":"editor@example.com","password":"TempLogin99"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertIn("/password-setup/", payload["redirect_url"])
