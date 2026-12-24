from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from system_admin.models import UserProfile

ROLES = ("editor", "manager", "system_admin")


class PortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.accounts = {}
        for role in ROLES:
            admin = role == "system_admin"
            user = get_user_model().objects.create_user(
                username=role, email=f"{role}@example.com", is_superuser=admin, is_staff=admin
            )
            UserProfile.objects.create(
                user=user,
                role=None if admin else role,
                password_setup_completed=not admin,
                can_access_my_edits=not admin,
                can_access_layer_uploader=not admin,
            )
            cls.accounts[role] = user

    def test_shared_pages_preserve_role_navigation(self):
        for role, user in self.accounts.items():
            self.client.force_login(user)
            reviewer = role != "editor"
            pages = ["map", "account_information", "security", "my_edits"]
            if reviewer:
                pages.append("review_history")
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
                        ('id="menu-review-history"', reviewer),
                        ('id="editorOutcomeBell"', role == "editor"),
                        ('id="approvalRequestsBell"', reviewer and page == "map"),
                        ("mapping/js/approval-requests.js", reviewer and page == "map"),
                    ):
                        self.assertEqual(marker in response.content.decode(), expected, marker)
                    self.assertNotContains(response, "<title></title>")

    def test_another_role_is_refused_and_stays_signed_in(self):
        for source in ROLES:
            self.client.force_login(self.accounts[source])
            for target in ROLES:
                if target != source:
                    response = self.client.get(reverse(f"{target}:map"))
                    self.assertContains(
                        response, f'href="{reverse(f"{source}:map")}"', status_code=403
                    )
            self.assertEqual(self.client.get(reverse(f"{source}:map")).status_code, 200)

    def test_missing_permission_hides_the_link_and_refuses_the_page(self):
        UserProfile.objects.update(can_access_my_edits=False, can_access_layer_uploader=False)
        for role in ("editor", "manager"):
            self.client.force_login(self.accounts[role])
            page = self.client.get(reverse(f"{role}:map"))
            for url in (reverse(f"{role}:my_edits"), reverse("upload")):
                self.assertNotContains(page, f'href="{url}"')
                self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.get(reverse(f"{role}:security")).status_code, 200)

    def test_nothing_opens_before_a_personal_password_is_set(self):
        UserProfile.objects.update(password_setup_completed=False)
        for route in ("editor:map", "editor:security", "manager:account_information", "manager:review_history"):
            self.client.force_login(self.accounts[route.split(":")[0]])
            self.assertRedirects(
                self.client.get(reverse(route)), reverse("auth:password_setup"), fetch_redirect_response=False
            )
            response = self.client.get(reverse("mapping:pending_road_locks"))
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["code"], "password_setup_required")
