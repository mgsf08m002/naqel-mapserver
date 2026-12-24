"""Sign-in, access policy, identity and password setup."""
import json
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase
from django.urls import URLPattern, get_resolver, reverse

from auth import throttle
from auth.access import home_url
from mapping.models import LineEditRequest
from system_admin.models import PasswordChangeEvent, UserProfile

PASSWORD = "Riyadh-Roads-7"

# Everything else must refuse a visitor who is not signed in.
PUBLIC_ROUTES = {
    "favicon",
    "set_ui_language",
    "home:landing",
    "auth:login",
    "auth:login_api",
    "auth:logout",
    "auth:onetime",
    "auth:onetime_api",
    "auth:forgot_password",
    "mapping:riyadh_roads_map_sync",
    "symbology:catalog",
    "tile_access:validate",
}


def make_user(email, role=None, *, setup_done=True, **fields):
    user = User.objects.create_user(username=email, email=email, password=PASSWORD, **fields)
    UserProfile.objects.create(user=user, role=role, password_setup_completed=setup_done)
    return user


def all_routes(patterns=None, namespace=""):
    for pattern in get_resolver().url_patterns if patterns is None else patterns:
        if isinstance(pattern, URLPattern):
            if pattern.name and not pattern.name.startswith("preview_error_"):
                yield f"{namespace}{pattern.name}", pattern
        else:
            inner = f"{pattern.namespace}:" if pattern.namespace else ""
            yield from all_routes(pattern.url_patterns, namespace + inner)


def route_url(name, pattern):
    samples = {"name": "photo.jpg"}
    kwargs = {key: samples.get(key, 1) for key in pattern.pattern.converters}
    return reverse(name, kwargs=kwargs)


class AccessPolicyTests(TestCase):
    databases = {"default", "riyadh_roads"}

    def refused(self, response):
        if response.status_code == 302:
            return response.url.startswith("/login/?next=")
        return response.status_code == 401 and response.json()["code"] == "login_required"

    def test_every_route_needs_sign_in_unless_listed_as_public(self):
        seen = set()
        for name, pattern in all_routes():
            seen.add(name)
            if name not in PUBLIC_ROUTES:
                for method in (self.client.get, self.client.post):
                    with self.subTest(route=name, method=method.__name__):
                        self.assertTrue(self.refused(method(route_url(name, pattern))))
        self.assertEqual(PUBLIC_ROUTES - seen, set())

    def test_users_without_a_role_can_open_nothing(self):
        self.client.force_login(make_user("nobody@example.com"))
        for name, pattern in all_routes():
            if name not in PUBLIC_ROUTES and name != "auth:password_setup":
                with self.subTest(route=name):
                    self.assertEqual(self.client.get(route_url(name, pattern)).status_code, 403)

    def test_only_reviewers_reach_the_approval_apis(self):
        manager = make_user("manager@example.com", "manager")
        admin = make_user("admin@example.com", is_superuser=True)
        editor = make_user("editor@example.com", "editor")
        routes = [
            ("get", reverse("mapping:list_pending_requests")),
            ("get", reverse("mapping:list_manager_review_history")),
            ("get", reverse("mapping:get_request_details", args=[1])),
            ("post", reverse("mapping:approve_request", args=[1])),
            ("post", reverse("mapping:reject_request", args=[1])),
        ]
        for user, allowed in ((manager, True), (admin, True), (editor, False)):
            self.client.force_login(user)
            for method, url in routes:
                with self.subTest(user=user.email, url=url):
                    status = getattr(self.client, method)(url).status_code
                    self.assertEqual(status != 403, allowed)
        # Every role can use the map search (400: no search text given).
        self.client.force_login(editor)
        self.assertEqual(self.client.get(reverse("mapping:riyadh_road_search")).status_code, 400)

    def test_admin_can_reject_an_editors_edit(self):
        edit = LineEditRequest.objects.create(
            requester=make_user("editor@example.com", "editor"),
            geometry={"type": "LineString", "coordinates": [[46.6, 24.7], [46.7, 24.8]]},
            status="pending",
        )
        admin = make_user("admin@example.com", is_superuser=True)
        self.client.force_login(admin)
        response = self.client.post(
            reverse("mapping:reject_request", args=[edit.pk]),
            json.dumps({"no_reason": True}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        edit.refresh_from_db()
        self.assertEqual((edit.status, edit.reviewed_by), ("rejected", admin))

    def test_writes_need_a_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(make_user("manager@example.com", "manager"))
        for url in (
            reverse("auth:login_api"),
            reverse("auth:onetime_api"),
            reverse("mapping:save_line_edit"),
            reverse("mapping:create_delete_request"),
            reverse("mapping:approve_request", args=[1]),
            reverse("mapping:reject_request", args=[1]),
            reverse("mapping:mark_editor_outcome_notification_read", args=[1]),
        ):
            with self.subTest(url=url):
                response = client.post(url, "{}", content_type="application/json")
                self.assertEqual(response.status_code, 403)
                self.assertIn("no longer valid", response.json()["message"])


class LoginTests(TestCase):
    def setUp(self):
        self.editor = make_user("editor@example.com", "editor")

    def login(self, email="editor@example.com", password=PASSWORD, **extra):
        address = extra.pop("address", "192.0.2.10")
        return self.client.post(
            reverse("auth:login_api"),
            json.dumps({"email": email, "password": password, **extra}),
            content_type="application/json",
            headers={"X-Forwarded-For": address},
        )

    def test_email_is_not_case_sensitive(self):
        response = self.login("  EDITOR@Example.com ")
        self.assertEqual(response.json()["redirect_url"], reverse("editor:map"))

    def test_every_wrong_sign_in_gets_the_same_answer(self):
        make_user("inactive@example.com", "editor", is_active=False)
        answers = {
            (response.status_code, response.content)
            for response in (
                self.login(password="wrong"),
                self.login("missing@example.com"),
                self.login("inactive@example.com"),
            )
        }
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers.pop()[0], 401)

    def test_malformed_bodies_are_a_client_error(self):
        for body in ("", "[]", "{", '{"email": 5, "password": {}}', '{"email": "a\\u0000@b.c", "password": "x"}'):
            response = self.client.post(
                reverse("auth:login_api"), body, content_type="application/json"
            )
            self.assertEqual(response.status_code, 400, body)

    def test_account_without_a_role_cannot_sign_in(self):
        make_user("nobody@example.com")
        self.assertEqual(self.login("nobody@example.com").status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_repeated_failures_are_limited_per_address(self):
        for _ in range(throttle.LOGIN_PER_ACCOUNT_AND_ADDRESS.attempts):
            self.assertEqual(self.login(password="wrong").status_code, 401)
        self.assertEqual(self.login().status_code, 429)
        self.assertEqual(self.login(address="192.0.2.11").status_code, 200)

    def test_success_clears_earlier_failures(self):
        for _ in range(3):
            for _ in range(throttle.LOGIN_PER_ACCOUNT_AND_ADDRESS.attempts - 1):
                self.login(password="wrong")
            self.assertEqual(self.login().status_code, 200)

    def test_next_is_followed_only_when_safe_and_allowed(self):
        own_page = f"{reverse('editor:map')}?road=5"
        for target, expected in (
            (own_page, own_page),
            (reverse("upload"), reverse("upload")),
            ("https://evil.example/", reverse("editor:map")),
            ("//evil.example/", reverse("editor:map")),
            (reverse("manager:map"), reverse("editor:map")),
            (reverse("auth:logout"), reverse("editor:map")),
            ("/does-not-exist/", reverse("editor:map")),
            (None, reverse("editor:map")),
        ):
            with self.subTest(target=target):
                self.assertEqual(self.login(next=target).json()["redirect_url"], expected)

    def test_login_page_keeps_next_and_skips_signed_in_users(self):
        page = self.client.get(reverse("editor:my_edits"), follow=True)
        self.assertContains(page, f'name="next" value="{reverse("editor:my_edits")}"')
        self.client.force_login(self.editor)
        self.assertRedirects(
            self.client.get(reverse("auth:login")), reverse("editor:map"), fetch_redirect_response=False
        )

    def test_logout_needs_post(self):
        self.client.force_login(self.editor)
        self.assertEqual(self.client.get(reverse("auth:logout")).status_code, 405)
        self.client.post(reverse("auth:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)


class PasswordSetupTests(TestCase):
    def setUp(self):
        self.user = make_user("editor@example.com", "editor", setup_done=False)
        self.client.force_login(self.user)
        self.url = reverse("auth:password_setup")

    def submit(self, password, confirm=None):
        return self.client.post(
            self.url, {"new_password": password, "confirm_password": confirm or password}
        )

    def test_weak_or_unchanged_passwords_are_rejected(self):
        for password, message in (
            ("short1", "at least 8"),
            ("password123", "too common"),
            ("8264019375", "only numbers"),
            ("editor@example", "too similar"),
            (PASSWORD, "different from the current"),
        ):
            with self.subTest(password=password):
                messages = [str(m) for m in self.submit(password).context["messages"]]
                self.assertTrue(any(message in m for m in messages), messages)
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.password_setup_completed)

    def test_new_password_opens_the_map_without_a_second_sign_in(self):
        response = self.submit(" Spaces stay 42 ")
        self.assertRedirects(response, reverse("editor:map"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(" Spaces stay 42 "))
        event = PasswordChangeEvent.objects.get()
        self.assertEqual(event.source, PasswordChangeEvent.Source.FIRST_LOGIN)
        self.assertRedirects(self.client.get(self.url), reverse("editor:map"))


class FirstAdministratorTests(TestCase):
    def register(self, **changes):
        data = {
            "full_name": "Sara Al Amri",
            "email": "Sara@Example.com",
            "password": PASSWORD,
            "confirm_password": PASSWORD,
            **changes,
        }
        return self.client.post(
            reverse("auth:onetime_api"), json.dumps(data), content_type="application/json"
        )

    def test_works_once_with_the_normal_password_rules(self):
        self.assertEqual(
            self.register(password="password123", confirm_password="password123").status_code, 400
        )
        self.assertEqual(self.register().status_code, 200)
        admin = User.objects.get()
        self.assertEqual((admin.username, admin.get_full_name()), ("sara@example.com", "Sara Al Amri"))
        self.assertTrue(admin.is_superuser and admin.profile.account_creation_date)
        self.assertEqual(home_url(admin), reverse("system_admin:map"))
        self.assertEqual(self.register(email="second@example.com").status_code, 403)
        self.assertRedirects(self.client.get(reverse("auth:onetime")), reverse("auth:login"))


class IdentityTests(TestCase):
    migration = import_module("auth.migrations.0002_unique_lowercase_identity")

    def test_username_always_follows_the_lowercase_email(self):
        user = User.objects.create_user("Something", "Mixed@Example.COM", PASSWORD)
        self.assertEqual((user.username, user.email), ("mixed@example.com",) * 2)
        user.email = "New@Example.com"
        user.save()
        self.assertEqual(User.objects.get().username, "new@example.com")

    def test_database_refuses_the_same_email_in_another_case(self):
        make_user("one@example.com")
        other = make_user("two@example.com")
        for field in ("username", "email"):
            with self.assertRaises(IntegrityError), transaction.atomic():
                User.objects.filter(pk=other.pk).update(**{field: "ONE@example.com"})

    def test_migration_aligns_old_rows_and_stops_on_clashes(self):
        with connection.cursor() as cursor:
            cursor.execute("DROP INDEX auth_user_username_ci_uniq, auth_user_email_ci_uniq")
        user = make_user("old@example.com")
        User.objects.filter(pk=user.pk).update(username="legacy", email="Old@Example.com")
        self.migration.normalize_users(apps, None)
        user.refresh_from_db()
        self.assertEqual((user.username, user.email), ("old@example.com",) * 2)

        clash = make_user("other@example.com")
        User.objects.filter(pk=clash.pk).update(username="OLD@example.com", email="OLD@example.com")
        with self.assertRaisesMessage(RuntimeError, f"[[{user.pk}, {clash.pk}]]"):
            self.migration.normalize_users(apps, None)
