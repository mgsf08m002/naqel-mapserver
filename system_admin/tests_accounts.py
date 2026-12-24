"""User management, own account, sessions and profile photos."""
import tempfile
from io import BytesIO
from pathlib import Path

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from auth import throttle
from auth.tests import PASSWORD, make_user
from layer_uploader.models import Layer
from mapping.models import LineEditRequest
from security.models import UserSession

NEW_PASSWORD = "Olaya-Street-9"


def signed_in(user):
    client = Client()
    client.force_login(user)
    client.get("/")  # records the device
    return client


def is_signed_in(client):
    return client.get(reverse("security:active_sessions_api")).status_code == 200


class ManageUsersTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin@example.com", is_superuser=True)
        self.editor = make_user("editor@example.com", "editor")
        self.client.force_login(self.admin)

    def edit(self, **changes):
        data = {
            "intent": "update_user",
            "user_id": self.editor.pk,
            "full_name": "Ed Itor",
            "email": "editor@example.com",
            "account_status": "active",
            "role": "editor",
            **changes,
        }
        response = self.client.post(reverse("system_admin:edit_user"), data)
        self.editor = User.objects.get(pk=self.editor.pk)
        return response

    def test_add_user(self):
        data = {
            "full_name": "Mona  Al Harbi",
            "email": "Mona@Example.com",
            "role": "manager",
            "password": PASSWORD,
            "confirm_password": PASSWORD,
            "can_access_my_edits": "on",
        }
        url = reverse("system_admin:add_user")
        self.assertRedirects(self.client.post(url, data), url)
        user = User.objects.get(username="mona@example.com")
        self.assertEqual((user.first_name, user.last_name), ("Mona", "Al Harbi"))
        self.assertEqual(user.profile.role, "manager")
        self.assertTrue(user.profile.can_access_my_edits)
        self.assertFalse(user.profile.can_access_layer_uploader)
        self.assertFalse(user.profile.password_setup_completed)
        # The same address in another case is refused and the typed values are kept.
        response = self.client.post(url, {**data, "email": "MONA@example.com"})
        self.assertContains(response, 'value="Mona  Al Harbi"')
        self.assertEqual(User.objects.filter(email__iexact="mona@example.com").count(), 1)

    def test_role_change_applies_at_once(self):
        device = signed_in(self.editor)
        self.edit(role="manager")
        self.assertEqual(self.editor.profile.role, "manager")
        self.assertEqual(device.get(reverse("manager:map")).status_code, 200)
        self.assertEqual(device.get(reverse("editor:map")).status_code, 403)
        self.edit(role="system_admin")
        self.assertEqual(self.editor.profile.role, "manager")

    def test_deactivation_and_email_change_end_sessions(self):
        for changes in ({"email": "renamed@example.com"}, {"account_status": "inactive"}):
            device = signed_in(self.editor)
            self.assertTrue(is_signed_in(device))
            self.edit(**changes)
            self.assertFalse(is_signed_in(device))
            self.assertFalse(UserSession.objects.filter(user=self.editor).exists())

    def test_admins_are_not_managed_here(self):
        for route in ("edit_user", "delete_user", "change_user_password"):
            self.client.post(
                reverse(f"system_admin:{route}"),
                {"intent": "delete_user", "user_id": self.admin.pk, "new_password": NEW_PASSWORD,
                 "confirm_password": NEW_PASSWORD},
            )
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password(PASSWORD))

    def test_unused_account_can_be_deleted(self):
        self.client.post(
            reverse("system_admin:delete_user"), {"intent": "delete_user", "user_id": self.editor.pk}
        )
        self.assertFalse(User.objects.filter(pk=self.editor.pk).exists())

    def test_account_with_history_can_only_be_deactivated(self):
        url = reverse("system_admin:delete_user")
        geometry = {"type": "LineString", "coordinates": [[46.6, 24.7], [46.7, 24.8]]}
        reviewer = make_user("reviewer@example.com", "manager")
        uploader = make_user("uploader@example.com", "editor")
        LineEditRequest.objects.create(
            requester=self.editor, reviewed_by=reviewer, geometry=geometry, status="approved"
        )
        Layer.objects.create(name="roads", uploaded_by=uploader)
        for user in (self.editor, reviewer, uploader):
            with self.subTest(user=user.email):
                device = signed_in(user)
                response = self.client.post(url, {"intent": "delete_user", "user_id": user.pk})
                self.assertContains(response, "Deactivate it instead")
                with self.assertRaises(ProtectedError):
                    user.delete()
                self.client.post(url, {"intent": "deactivate_user", "user_id": user.pk})
                self.assertFalse(User.objects.get(pk=user.pk).is_active)
                self.assertFalse(is_signed_in(device))

    def test_every_page_renders_in_both_languages(self):
        args = {"edit_user_selected", "delete_user_selected", "view_user", "grant_permission",
                "check_permission", "user_detail_api"}
        for language in ("en", "ar"):
            self.client.post(reverse("set_ui_language"), {"language": language})
            for name in (*args, "users", "add_user", "edit_user", "delete_user", "all_users",
                         "manage_passwords", "change_user_password", "password_requests",
                         "permissions", "users_api", "permissions_api"):
                with self.subTest(language=language, page=name):
                    url = reverse(f"system_admin:{name}", args=[self.editor.pk] if name in args else [])
                    self.assertEqual(self.client.get(url).status_code, 200)

    def test_permissions_form_saves_both_switches(self):
        url = reverse("system_admin:grant_permission", args=[self.editor.pk])
        self.client.post(url, {"can_access_layer_uploader": "on"})
        self.editor.profile.refresh_from_db()
        self.assertTrue(self.editor.profile.can_access_layer_uploader)
        self.assertFalse(self.editor.profile.can_access_my_edits)


class OwnAccountTests(TestCase):
    def setUp(self):
        self.user = make_user("editor@example.com", "editor")
        self.here = signed_in(self.user)
        self.elsewhere = signed_in(self.user)

    def save_account(self, **changes):
        data = {"full_name": "Ed Itor", "email": "editor@example.com", **changes}
        return self.here.post(reverse("editor:account_information"), data)

    def change_password(self, current=PASSWORD, new=NEW_PASSWORD):
        return self.here.post(
            reverse("editor:security"),
            {"current_password": current, "new_password": new, "confirm_password": new},
        )

    def test_name_change_needs_no_password(self):
        self.save_account()
        self.user.refresh_from_db()
        self.assertEqual(self.user.get_full_name(), "Ed Itor")
        self.assertTrue(is_signed_in(self.elsewhere))

    def test_email_change_needs_the_password_and_ends_other_sessions(self):
        response = self.save_account(email="New@Example.com", current_password="wrong")
        self.assertContains(response, 'data-saved-value="editor@example.com"')
        self.save_account(email="New@Example.com", current_password=PASSWORD)
        self.user.refresh_from_db()
        self.assertEqual((self.user.email, self.user.username), ("new@example.com",) * 2)
        self.assertTrue(is_signed_in(self.here))
        self.assertFalse(is_signed_in(self.elsewhere))

    def test_password_change_keeps_only_this_session(self):
        self.change_password()
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertTrue(is_signed_in(self.here))
        self.assertFalse(is_signed_in(self.elsewhere))
        sessions = self.here.get(reverse("security:active_sessions_api")).json()["sessions"]
        self.assertEqual([row["is_current"] for row in sessions], [True])

    def test_current_password_guesses_are_limited(self):
        for _ in range(throttle.PASSWORD_CHECK_PER_USER.attempts):
            self.change_password(current="wrong")
        self.change_password()
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_sessions_are_listed_and_ended_by_id(self):
        listing = self.here.get(reverse("security:active_sessions_api"))
        for record in UserSession.objects.all():
            self.assertNotContains(listing, record.session_key)
        current, other = listing.json()["sessions"]
        self.assertTrue(current["is_current"])

        stranger = signed_in(make_user("other@example.com", "editor"))
        url = reverse("security:terminate_session_api")
        for client, record_id, status in (
            (stranger, other["id"], 404),
            (self.here, current["id"], 404),
            (self.here, "x", 400),
            (self.here, other["id"], 200),
        ):
            response = client.post(url, {"id": record_id}, content_type="application/json")
            self.assertEqual(response.status_code, status)
        self.assertTrue(is_signed_in(self.here))
        self.assertFalse(is_signed_in(self.elsewhere))


class ProfilePhotoTests(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.photos = Path(media.name) / "profile_images"
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.user = make_user("editor@example.com", "editor")
        self.client.force_login(self.user)

    def upload(self, content, name="me.png"):
        photo = SimpleUploadedFile(name, content, content_type="image/png")
        return self.client.post(reverse("upload_profile_image"), {"profile_image": photo})

    @staticmethod
    def image(size=(900, 600), format="PNG"):
        output = BytesIO()
        Image.new("RGBA" if format == "PNG" else "RGB", size, "navy").save(output, format)
        return output.getvalue()

    def test_photo_is_reencoded_replaced_and_private(self):
        first = self.upload(self.image(), "../evil.html").json()["image_url"]
        second = self.upload(self.image(format="WEBP")).json()["image_url"]
        self.assertRegex(second, r"^/media/profile_images/[0-9a-f]{32}\.jpg$")
        self.assertEqual(len(list(self.photos.iterdir())), 1)
        self.assertEqual(self.client.get(first).status_code, 404)

        response = self.client.get(second)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        with Image.open(BytesIO(b"".join(response.streaming_content))) as saved:
            self.assertEqual((saved.format, saved.size), ("JPEG", (400, 400)))
        self.assertRedirects(
            Client().get(second), f"/login/?next={second}", fetch_redirect_response=False
        )

        self.client.post(reverse("remove_profile_image"))
        self.assertEqual(list(self.photos.iterdir()), [])

    def test_unacceptable_files_are_refused(self):
        for content in (
            b"<script>alert(1)</script>",
            self.image()[:200],
            self.image((60, 60), "GIF"),
            self.image((9000, 5000)),
            self.image() + b"0" * (5 * 1024 * 1024),
        ):
            self.assertEqual(self.upload(content).status_code, 400)
        self.assertEqual(self.client.post(reverse("upload_profile_image")).status_code, 400)
        self.assertFalse(self.photos.exists())
