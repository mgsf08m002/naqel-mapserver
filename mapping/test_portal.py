from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from system_admin.models import UserProfile


class PortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.accounts = {}
        for role in ("editor", "manager", "system_admin"):
            admin = role == "system_admin"
            user = get_user_model().objects.create_user(
                username=role, email=f"{role}@example.com", is_superuser=admin, is_staff=admin
            )
            UserProfile.objects.create(
                user=user,
                role=None if admin else role,
                password_setup_completed=not admin,
                can_access_account_information=not admin,
                can_access_security=not admin,
                can_access_my_edits=not admin,
                can_access_layer_uploader=not admin,
            )
            cls.accounts[role] = user

    def test_shared_pages_preserve_role_navigation(self):
        for role, user in self.accounts.items():
            self.client.force_login(user)
            pages = ["map", "account_information", "security", "my_edits"]
            for page in [*pages, "upload"]:
                with self.subTest(role=role, page=page):
                    url = reverse("upload" if page == "upload" else f"{role}:{page}")
                    response = self.client.get(url)
                    self.assertContains(response, f'data-user-role="{role}"')
                    self.assertContains(response, "/js/header.js")
                    for link in pages:
                        self.assertContains(response, f'href="{reverse(f"{role}:{link}")}"')
                    for marker, expected in (
                        ('id="menu-users"', role == "system_admin"),
                        ('id="menu-review-history"', role == "manager"),
                        ('id="editorOutcomeBell"', role == "editor"),
                        ('id="approvalRequestsBell"', role == "manager" and page == "map"),
                        ("mapping/js/approval-requests.js", role == "manager" and page == "map"),
                    ):
                        self.assertEqual(marker in response.content.decode(), expected, marker)
                    self.assertNotContains(response, "<title></title>")
        self.client.force_login(self.accounts["manager"])
        self.assertContains(self.client.get(reverse("manager:review_history")), 'id="menu-review-history"')

    def test_cross_role_access_ends_session(self):
        for source, target in (("editor", "manager"), ("manager", "editor"), ("editor", "system_admin")):
            self.client.force_login(self.accounts[source])
            response = self.client.get(reverse(f"{target}:map"))
            self.assertRedirects(response, "/login/?session_ended=1", fetch_redirect_response=False)
            self.assertNotIn("_auth_user_id", self.client.session)

    def test_profile_actions_reject_other_role(self):
        self.client.force_login(self.accounts["editor"])
        for action in ("upload", "remove"):
            response = self.client.post(reverse(f"manager:{action}_profile_image"))
            self.assertEqual(response.status_code, 403)
            self.assertFalse(response.json()["success"])

    def test_disabled_permissions_hide_links_and_redirect(self):
        for role in ("editor", "manager"):
            user = self.accounts[role]
            UserProfile.objects.filter(user=user).update(
                can_access_account_information=False, can_access_security=False, can_access_my_edits=False
            )
            for page in ("account_information", "security", "my_edits"):
                self.client.force_login(user)
                url = reverse(f"{role}:{page}")
                self.assertNotContains(self.client.get(reverse(f"{role}:map")), f'href="{url}"')
                self.assertRedirects(
                    self.client.get(url),
                    f"/login/?no_permission=1&permission_type={page}",
                    fetch_redirect_response=False,
                )

    def test_password_setup_before_map_or_manager_history(self):
        for route in ("editor:map", "manager:map", "manager:review_history"):
            user = self.accounts[route.split(":")[0]]
            UserProfile.objects.filter(user=user).update(password_setup_completed=False)
            self.client.force_login(user)
            self.assertRedirects(
                self.client.get(reverse(route)), reverse("auth:password_setup"), fetch_redirect_response=False
            )
