import json

from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from mapping.approval_api import my_edit_item, review_history_item
from mapping.approval_categories import EDIT_TYPE_DELETE
from mapping.models import LineEditRequest
from mapping.presentation import my_edits_page_context
from mapping.riyadh_network import publish_riyadh_tiles_version, riyadh_tiles_absolute_url
from system_admin.models import UserProfile


class RiyadhNetworkUtilTests(SimpleTestCase):
    @override_settings(TILES_PUBLIC_PATH="/tiles")
    def test_tiles_url_points_at_nginx_tiles_path(self):
        request = RequestFactory().get("/")
        request.META["HTTP_HOST"] = "localhost:8000"
        url = riyadh_tiles_absolute_url(request)
        self.assertEqual(url, "http://localhost:8000/tiles/riyadh_roads/{z}/{x}/{y}")

    @override_settings(TILES_PUBLIC_PATH="")
    def test_tiles_url_empty_when_tiles_disabled(self):
        request = RequestFactory().get("/")
        self.assertEqual(riyadh_tiles_absolute_url(request), "")


class RiyadhRoadsMapSyncTests(TestCase):
    def test_map_sync_endpoint_is_public_with_cors(self):
        publish_riyadh_tiles_version()
        response = Client().get("/mapping/api/riyadh-roads-map-sync/")
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn("tiles_version", payload)
        self.assertIn("symbology_version", payload)
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        self.assertIn("no-store", response["Cache-Control"])


class MyEditsPageContextTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.manager = user_model.objects.create_user(
            username="access_mgr",
            email="access_mgr@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(user=self.manager, role="manager", password_setup_completed=True)
        self.editor = user_model.objects.create_user(
            username="access_editor",
            email="access_editor@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(user=self.editor, role="editor", password_setup_completed=True)
        self.admin = user_model.objects.create_user(
            username="access_admin",
            email="access_admin@example.com",
            password="testpass123",
            is_superuser=True,
        )

    def test_my_edits_status_filters_only_for_editors(self):
        editor_ctx = my_edits_page_context(self.editor)
        manager_ctx = my_edits_page_context(self.manager)
        admin_ctx = my_edits_page_context(self.admin)
        self.assertTrue(editor_ctx["my_edits_show_pending_rejected_filters"])
        self.assertFalse(manager_ctx["my_edits_show_pending_rejected_filters"])
        self.assertFalse(admin_ctx["my_edits_show_pending_rejected_filters"])


class RiyadhRoadSearchApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="search_user",
            email="search@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.user, role="editor", password_setup_completed=True
        )
        self.client = Client()
        self.client.force_login(self.user)

    def test_search_requires_minimum_query_length(self):
        response = self.client.get(reverse("mapping:riyadh_road_search"), {"q": "a"})
        self.assertEqual(response.status_code, 400)
        payload = response.json()
        self.assertFalse(payload["success"])

    def test_search_requires_login(self):
        anon = Client()
        response = anon.get(reverse("mapping:riyadh_road_search"), {"q": "king"})
        self.assertEqual(response.status_code, 401)


class MyEditsApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.editor = user_model.objects.create_user(
            username="edits_editor",
            email="edits_editor@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.editor,
            role="editor",
            password_setup_completed=True,
            can_access_my_edits=True,
        )
        self.denied_editor = user_model.objects.create_user(
            username="edits_denied",
            email="edits_denied@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.denied_editor,
            role="editor",
            password_setup_completed=True,
            can_access_my_edits=False,
        )
        self.manager = user_model.objects.create_user(
            username="edits_mgr",
            email="edits_mgr@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.manager,
            role="manager",
            password_setup_completed=True,
            can_access_my_edits=True,
        )
        self.client = Client()
        self.geom = {"type": "LineString", "coordinates": [[46.68, 24.71], [46.69, 24.72]]}

    def test_list_requires_my_edits_permission(self):
        self.client.force_login(self.denied_editor)
        response = self.client.get(reverse("mapping:list_my_edit_requests"))
        self.assertEqual(response.status_code, 403)

    def test_list_returns_only_requester_rows(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="pending",
            request_category="new_road",
            current_feature_label="Primary Road",
            fields_data={"name": "Test Rd"},
        )
        LineEditRequest.objects.create(
            requester=self.manager,
            geometry=self.geom,
            status="approved",
            request_category="new_road_geometry",
            published_road_id=42,
            reviewed_by=self.manager,
            is_riyadh_road=True,
            riyadh_road_id=42,
        )

        self.client.force_login(self.editor)
        response = self.client.get(reverse("mapping:list_my_edit_requests"))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["requests"]), 1)
        self.assertEqual(payload["requests"][0]["status"], "pending")

    def test_my_edits_category_filter(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="layer_upload",
            reviewed_by=self.manager,
            fields_data={"layer_name": "roads.zip"},
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="pending",
            request_category="new_road",
        )
        self.client.force_login(self.editor)
        response = self.client.get(
            reverse("mapping:list_my_edit_requests"),
            {"category": "layer_upload"},
        )
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["requests"]), 1)
        self.assertEqual(payload["requests"][0]["request_category"], "layer_upload")

    def test_my_edits_date_filter(self):
        from datetime import datetime

        from django.utils import timezone

        older = LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        newer = LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="pending",
            request_category="delete_road",
        )
        LineEditRequest.objects.filter(pk=older.pk).update(
            created_at=timezone.make_aware(datetime(2026, 5, 1, 10, 0))
        )
        LineEditRequest.objects.filter(pk=newer.pk).update(
            created_at=timezone.make_aware(datetime(2026, 6, 5, 10, 0))
        )

        self.client.force_login(self.editor)
        response = self.client.get(
            reverse("mapping:list_my_edit_requests"),
            {"start_date": "2026-06-01", "end_date": "2026-06-30"},
        )
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["requests"]), 1)
        self.assertEqual(payload["requests"][0]["request_category"], "delete_road")

    def test_my_edits_multi_category_filter(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="layer_upload",
            reviewed_by=self.manager,
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="pending",
            request_category="new_road",
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="rejected",
            request_category="delete_road",
            reviewed_by=self.manager,
        )
        self.client.force_login(self.editor)
        response = self.client.get(
            reverse("mapping:list_my_edit_requests"),
            [("category", "layer_upload"), ("category", "delete_road")],
        )
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["requests"]), 2)
        categories = {row["request_category"] for row in payload["requests"]}
        self.assertEqual(categories, {"layer_upload", "delete_road"})

    def test_serialize_approved_non_delete_can_open_map(self):
        user_model = get_user_model()
        reviewer = user_model.objects.create_user(
            username="rev_user",
            email="rev@example.com",
            password="testpass123",
        )
        req = LineEditRequest.objects.create(
            requester=self.editor,
            status="approved",
            request_category="new_road_geometry",
            published_road_id=108801,
            is_riyadh_road=True,
            riyadh_road_id=108801,
            geometry=self.geom,
            reviewed_by=reviewer,
        )
        item = my_edit_item(req, language="en")
        self.assertTrue(item["can_open_on_map"])
        self.assertEqual(item["map_road_id"], 108801)
        self.assertEqual(item["reviewer"]["username"], "rev@example.com")

    def test_serialize_approved_delete_cannot_open_map(self):
        req = LineEditRequest.objects.create(
            requester=self.editor,
            status="approved",
            edit_type=EDIT_TYPE_DELETE,
            request_category="delete_road",
            geometry=self.geom,
            is_riyadh_road=True,
            riyadh_road_id=99,
        )
        item = my_edit_item(req, language="en")
        self.assertFalse(item["can_open_on_map"])
        self.assertIsNone(item["map_road_id"])


class EditListPageTests(TestCase):
    def test_long_lists_come_in_pages(self):
        user = get_user_model().objects.create_superuser("pages", "pages@example.com", "testpass123")
        geometry = {"type": "LineString", "coordinates": [[46.68, 24.71], [46.69, 24.72]]}
        LineEditRequest.objects.bulk_create(
            LineEditRequest(requester=user, status="approved", geometry=geometry) for _ in range(120)
        )
        self.client.force_login(user)
        seen = set()
        for offset, size, has_more in ((0, 50, True), (50, 50, True), (100, 20, False)):
            page = self.client.get(
                reverse("mapping:list_my_edit_requests"), {"offset": offset}
            ).json()
            self.assertEqual((page["total"], page["has_more"]), (120, has_more))
            self.assertEqual(len(page["requests"]), size)
            seen.update(item["id"] for item in page["requests"])
        self.assertEqual(len(seen), 120)


class PendingRequestsApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.editor = user_model.objects.create_user(
            username="pending_editor",
            email="pending_editor@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.editor,
            role="editor",
            password_setup_completed=True,
        )
        self.manager = user_model.objects.create_user(
            username="pending_mgr",
            email="pending_mgr@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.manager,
            role="manager",
            password_setup_completed=True,
        )
        self.admin = user_model.objects.create_user(
            username="pending_admin",
            email="pending_admin@example.com",
            password="testpass123",
            is_superuser=True,
        )
        self.client = Client()
        self.geom = {"type": "LineString", "coordinates": [[46.68, 24.71], [46.69, 24.72]]}

    def test_non_manager_forbidden(self):
        self.client.force_login(self.editor)
        response = self.client.get(reverse("mapping:list_pending_requests"))
        self.assertEqual(response.status_code, 403)

    def test_returns_every_pending_submission_to_managers_and_admins(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="pending",
            request_category="new_road",
        )
        LineEditRequest.objects.create(
            requester=self.manager,
            geometry=self.geom,
            status="pending",
            request_category="new_road",
        )
        LineEditRequest.objects.create(
            requester=self.admin,
            geometry=self.geom,
            status="pending",
            request_category="new_road",
        )
        for reviewer in (self.manager, self.admin):
            self.client.force_login(reviewer)
            response = self.client.get(reverse("mapping:list_pending_requests"))
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertTrue(payload["success"])
            self.assertEqual(len(payload["requests"]), 3)


class ManagerReviewHistoryApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.editor = user_model.objects.create_user(
            username="rh_editor",
            email="rh_editor@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.editor,
            role="editor",
            password_setup_completed=True,
        )
        self.manager = user_model.objects.create_user(
            username="rh_mgr",
            email="rh_mgr@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.manager,
            role="manager",
            password_setup_completed=True,
        )
        self.other_manager = user_model.objects.create_user(
            username="rh_mgr2",
            email="rh_mgr2@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.other_manager,
            role="manager",
            password_setup_completed=True,
        )
        self.client = Client()
        self.geom = {"type": "LineString", "coordinates": [[46.68, 24.71], [46.69, 24.72]]}

    def test_non_manager_forbidden(self):
        self.client.force_login(self.editor)
        response = self.client.get(reverse("mapping:list_manager_review_history"))
        self.assertEqual(response.status_code, 403)

    def test_excludes_manager_requester_rows(self):
        LineEditRequest.objects.create(
            requester=self.manager,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        self.client.force_login(self.manager)
        response = self.client.get(reverse("mapping:list_manager_review_history"))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["requests"]), 1)
        self.assertEqual(payload["requests"][0]["requester"]["username"], "rh_editor@example.com")

    def test_keeps_admin_rows_that_someone_else_reviewed(self):
        user_model = get_user_model()
        admin = user_model.objects.create_user(
            username="rh_admin",
            email="rh_admin@example.com",
            password="testpass123",
            is_superuser=True,
        )
        UserProfile.objects.create(user=admin, role=None, password_setup_completed=True)
        hybrid = user_model.objects.create_user(
            username="rh_hybrid",
            email="rh_hybrid@example.com",
            password="testpass123",
            is_superuser=True,
        )
        UserProfile.objects.create(user=hybrid, role="editor", password_setup_completed=True)
        LineEditRequest.objects.create(
            requester=admin,
            geometry=self.geom,
            status="approved",
            request_category="new_road_geometry",
            geometry_changed=True,
            reviewed_by=admin,
            published_road_id=108799,
        )
        LineEditRequest.objects.create(
            requester=hybrid,
            geometry=self.geom,
            status="rejected",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        self.client.force_login(self.manager)
        response = self.client.get(reverse("mapping:list_manager_review_history"))
        payload = response.json()
        self.assertTrue(payload["success"])
        usernames = [r["requester"]["username"] for r in payload["requests"]]
        self.assertNotIn("rh_admin@example.com", usernames)
        self.assertIn("rh_hybrid@example.com", usernames)
        self.assertIn("rh_editor@example.com", usernames)

    def test_scope_mine_filters_by_reviewer(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="rejected",
            request_category="delete_road",
            reviewed_by=self.other_manager,
        )
        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("mapping:list_manager_review_history"),
            {"scope": "mine"},
        )
        payload = response.json()
        self.assertEqual(len(payload["requests"]), 1)
        self.assertEqual(payload["requests"][0]["status"], "approved")

    def test_status_filter(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        rejected_row = LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="rejected",
            request_category="new_road_geometry",
            reviewed_by=self.manager,
            fields_data={"name": "StatusFilterMarker"},
        )
        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("mapping:list_manager_review_history"),
            {"status": "rejected"},
        )
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertTrue(all(r["status"] == "rejected" for r in payload["requests"]))
        ids = [r["id"] for r in payload["requests"]]
        self.assertIn(rejected_row.id, ids)

    def test_category_filter(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="layer_upload",
            reviewed_by=self.manager,
            fields_data={"layer_name": "batch.zip"},
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("mapping:list_manager_review_history"),
            {"category": "layer_upload"},
        )
        payload = response.json()
        self.assertEqual(len(payload["requests"]), 1)
        self.assertEqual(payload["requests"][0]["request_category"], "layer_upload")

    def test_multi_category_filter(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="layer_upload",
            reviewed_by=self.manager,
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="rejected",
            request_category="delete_road",
            reviewed_by=self.manager,
        )
        LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("mapping:list_manager_review_history"),
            [("category", "layer_upload"), ("category", "delete_road")],
        )
        payload = response.json()
        self.assertEqual(len(payload["requests"]), 2)
        categories = {row["request_category"] for row in payload["requests"]}
        self.assertEqual(categories, {"layer_upload", "delete_road"})

    def test_date_filter(self):
        from datetime import datetime

        from django.utils import timezone

        older = LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road",
            reviewed_by=self.manager,
        )
        newer = LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="rejected",
            request_category="delete_road",
            reviewed_by=self.manager,
        )
        LineEditRequest.objects.filter(pk=older.pk).update(
            created_at=timezone.make_aware(datetime(2026, 5, 1, 10, 0))
        )
        LineEditRequest.objects.filter(pk=newer.pk).update(
            created_at=timezone.make_aware(datetime(2026, 6, 5, 10, 0))
        )

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("mapping:list_manager_review_history"),
            {"start_date": "2026-06-01", "end_date": "2026-06-30"},
        )
        payload = response.json()
        self.assertEqual(len(payload["requests"]), 1)
        self.assertEqual(payload["requests"][0]["request_category"], "delete_road")

    def test_serializer_includes_requester_and_map_link(self):
        req = LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="approved",
            request_category="new_road_geometry",
            published_road_id=42,
            is_riyadh_road=True,
            riyadh_road_id=42,
            reviewed_by=self.manager,
        )
        item = review_history_item(req, language="en")
        self.assertEqual(item["requester"]["username"], "rh_editor@example.com")
        self.assertNotIn("role", item["requester"])
        self.assertNotIn("reviewer", item)
        self.assertNotIn("reviewed_at", item)
        self.assertTrue(item["can_open_on_map"])
        self.assertEqual(item["map_road_id"], 42)
        self.assertFalse(item["no_reason"])
        self.assertEqual(item["rejection_reason"], "")

        rejected = LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="rejected",
            request_category="new_road",
            rejection_reason="",
            reviewed_by=self.manager,
        )
        rejected_item = review_history_item(rejected, language="en")
        self.assertTrue(rejected_item["no_reason"])
        self.assertEqual(rejected_item["rejection_reason"], "")

        reasoned = LineEditRequest.objects.create(
            requester=self.editor,
            geometry=self.geom,
            status="rejected",
            request_category="new_road",
            rejection_reason="Needs clearer geometry",
            reviewed_by=self.manager,
        )
        reasoned_item = review_history_item(reasoned, language="en")
        self.assertFalse(reasoned_item["no_reason"])
        self.assertEqual(reasoned_item["rejection_reason"], "Needs clearer geometry")


class EditorOutcomeNotificationTests(TestCase):
    databases = {"default", "riyadh_roads"}

    def setUp(self):
        user_model = get_user_model()
        self.editor = user_model.objects.create_user(
            username="outcome_editor",
            email="outcome_editor@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.editor,
            role="editor",
            password_setup_completed=True,
            can_access_my_edits=True,
        )
        self.other = user_model.objects.create_user(
            username="outcome_other",
            email="outcome_other@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.other,
            role="editor",
            password_setup_completed=True,
            can_access_my_edits=True,
        )
        self.manager = user_model.objects.create_user(
            username="outcome_mgr",
            email="outcome_mgr@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.manager,
            role="manager",
            password_setup_completed=True,
            can_access_my_edits=True,
        )
        self.client = Client()
        self.geom = {"type": "LineString", "coordinates": [[46.68, 24.71], [46.69, 24.72]]}

    def _pending(self, requester=None):
        return LineEditRequest.objects.create(
            requester=requester or self.editor,
            geometry=self.geom,
            status="pending",
            request_category="new_road",
            current_feature_label="Primary",
            fields_data={"name": "Outcome Rd"},
        )

    def test_reject_requires_reason_or_no_reason(self):
        pending = self._pending()
        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("mapping:reject_request", args=[pending.id]),
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        pending.refresh_from_db()
        self.assertEqual(pending.status, "pending")

    def test_reject_with_reason_stores_note(self):
        pending = self._pending()
        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("mapping:reject_request", args=[pending.id]),
            data=json.dumps({"reason": "Needs clearer geometry"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        pending.refresh_from_db()
        self.assertEqual(pending.status, "rejected")
        self.assertEqual(pending.rejection_reason, "Needs clearer geometry")
        self.assertIsNone(pending.outcome_read_at)

    def test_reject_with_no_reason_flag(self):
        pending = self._pending()
        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("mapping:reject_request", args=[pending.id]),
            data=json.dumps({"no_reason": True}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        pending.refresh_from_db()
        self.assertEqual(pending.status, "rejected")
        self.assertEqual(pending.rejection_reason, "")

    def test_list_returns_only_unread_requester_outcomes(self):
        approved = self._pending()
        approved.approve(self.manager)
        approved.published_road_id = 99
        approved.save(update_fields=["published_road_id"])

        rejected = self._pending()
        rejected.reject(self.manager, reason="Overlap")

        read_row = self._pending()
        read_row.approve(self.manager)
        read_row.outcome_read_at = read_row.reviewed_at
        read_row.save(update_fields=["outcome_read_at"])

        other = self._pending(requester=self.other)
        other.approve(self.manager)

        pending = self._pending()

        self.client.force_login(self.editor)
        response = self.client.get(reverse("mapping:list_editor_outcome_notifications"))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["count"], 2)
        ids = {row["id"] for row in payload["notifications"]}
        self.assertEqual(ids, {approved.id, rejected.id})
        self.assertNotIn(pending.id, ids)
        self.assertNotIn(read_row.id, ids)
        self.assertNotIn(other.id, ids)

        rejected_item = next(
            row for row in payload["notifications"] if row["id"] == rejected.id
        )
        self.assertEqual(rejected_item["status"], "rejected")
        self.assertEqual(rejected_item["rejection_reason"], "Overlap")
        self.assertFalse(rejected_item["no_reason"])

    def test_mark_read_clears_from_list(self):
        approved = self._pending()
        approved.approve(self.manager)
        approved.published_road_id = 55
        approved.save(update_fields=["published_road_id"])

        self.client.force_login(self.editor)
        before = self.client.get(reverse("mapping:list_editor_outcome_notifications")).json()
        self.assertEqual(before["count"], 1)

        response = self.client.post(
            reverse(
                "mapping:mark_editor_outcome_notification_read",
                args=[approved.id],
            )
        )
        self.assertEqual(response.status_code, 200)
        after = self.client.get(reverse("mapping:list_editor_outcome_notifications")).json()
        self.assertEqual(after["count"], 0)
        approved.refresh_from_db()
        self.assertIsNotNone(approved.outcome_read_at)

    def test_mark_read_other_users_request_404(self):
        approved = self._pending(requester=self.other)
        approved.approve(self.manager)
        self.client.force_login(self.editor)
        response = self.client.post(
            reverse(
                "mapping:mark_editor_outcome_notification_read",
                args=[approved.id],
            )
        )
        self.assertEqual(response.status_code, 404)
