import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import GEOSGeometry
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from mapping.approval_categories import EDIT_TYPE_LAYER_UPLOAD
from mapping.models import LineEditRequest
from system_admin.models import UserProfile

from . import api as review_api
from .models import Feature, Layer
from .shapefile_properties import coerce_feature_properties, extract_road_display_name


class UploaderWorkflowTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.editor = user_model.objects.create_user(
            username="editor",
            email="editor@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.editor,
            role="editor",
            can_access_layer_uploader=True,
            can_access_my_edits=True,
            password_setup_completed=True,
        )
        self.manager = user_model.objects.create_user(
            username="manager",
            email="manager@example.com",
            password="testpass123",
        )
        UserProfile.objects.create(
            user=self.manager,
            role="manager",
            can_access_layer_uploader=True,
            can_access_my_edits=True,
            password_setup_completed=True,
        )
        self.layer = Layer.objects.create(
            name="test_layer",
            uploaded_by=self.editor,
            srid=4326,
            total_features=2,
            new_features=2,
            status=Layer.Status.DRAFT,
        )
        self.geom = GEOSGeometry("LINESTRING(46.68 24.71, 46.69 24.72)", srid=4326)
        self.feature = Feature.objects.create(
            layer=self.layer,
            geom=self.geom,
            properties={"name": "New Road", "fclass": "residential"},
            status=Feature.Status.STAGED,
            uploaded_by=self.editor,
        )

    def test_submitted_layer_cannot_be_reviewed_or_submitted_again(self):
        self.client.force_login(self.editor)
        self.layer.status = Layer.Status.SUBMITTED
        self.layer.save(update_fields=["status"])
        for name, body in (
            ("layer_review_action", {"action": "nominate", "feature_id": self.feature.pk}),
            ("layer_submit", {}),
        ):
            response = self.client.post(
                reverse(name, args=[self.layer.pk]), json.dumps(body), content_type="application/json"
            )
            self.assertEqual(response.status_code, 400)
        self.assertRedirects(
            self.client.get(reverse("layer_review", args=[self.layer.pk])), reverse("upload")
        )
        self.assertFalse(LineEditRequest.objects.exists())

    def test_layers_are_private_to_their_uploader_and_admins(self):
        url = reverse("layer_review", args=[self.layer.pk])
        admin = get_user_model().objects.create_superuser("a", "a@example.com", "testpass123")
        for user, status in ((self.manager, 404), (self.editor, 200), (admin, 200)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, status)

    def test_pending_requests_list_includes_layer_upload(self):
        LineEditRequest.objects.create(
            requester=self.editor,
            edit_type=EDIT_TYPE_LAYER_UPLOAD,
            geometry=json.loads(self.geom.geojson),
            fields_data={"layer_name": "roads_batch"},
            layer_upload_feature_id=self.feature.pk,
        )

        self.client.force_login(self.manager)
        response = self.client.get(reverse("mapping:list_pending_requests"))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["requests"]), 1)
        self.assertEqual(payload["requests"][0]["request_category"], "layer_upload")
        self.assertEqual(payload["requests"][0]["request_category_label"], "Layer Upload")
        self.assertEqual(payload["requests"][0]["shapefile_name"], "roads_batch")


class LayerReviewApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_superuser(
            username="review_api_admin",
            email="review_api@example.com",
            password="testpass123",
        )
        self.client.force_login(self.user)
        self.layer = Layer.objects.create(
            name="review_test_layer",
            uploaded_by=self.user,
            srid=4326,
            total_features=3,
            new_features=3,
            status=Layer.Status.DRAFT,
        )
        self.geom = GEOSGeometry("LINESTRING(46.68 24.71, 46.69 24.72)", srid=4326)
        self.staged = Feature.objects.create(
            layer=self.layer,
            geom=self.geom,
            properties={"name": "staged_road"},
            status=Feature.Status.STAGED,
            uploaded_by=self.user,
        )
        self.nominated = Feature.objects.create(
            layer=self.layer,
            geom=GEOSGeometry("LINESTRING(46.69 24.72, 46.70 24.73)", srid=4326),
            properties={"name": "nominated_road"},
            status=Feature.Status.NOMINATED,
            uploaded_by=self.user,
        )
        self.rejected = Feature.objects.create(
            layer=self.layer,
            geom=GEOSGeometry("LINESTRING(46.70 24.73, 46.71 24.74)", srid=4326),
            properties={"name": "rejected_road"},
            status=Feature.Status.REJECTED_UPLOAD,
            uploaded_by=self.user,
        )

    def test_review_geojson_includes_staged_nominated_and_excluded(self):
        response = self.client.get(
            reverse("layer_review_geojson", kwargs={"layer_id": self.layer.pk})
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        ids = {f["id"] for f in payload["features"]}
        self.assertEqual(ids, {self.staged.pk, self.nominated.pk, self.rejected.pk})

    def test_review_table_json_returns_status_counts_and_excluded_row(self):
        response = self.client.get(
            reverse("layer_review_table", kwargs={"layer_id": self.layer.pk})
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["counts"]["total"], 3)
        self.assertEqual(payload["counts"]["staged"], 1)
        self.assertEqual(payload["counts"]["nominated"], 1)
        self.assertEqual(payload["counts"]["rejected_upload"], 1)
        self.assertEqual(payload["total_features"], 3)
        self.assertEqual(payload["pagination"]["total"], 3)
        row_ids = {row["id"] for row in payload["features"]}
        self.assertEqual(row_ids, {self.staged.pk, self.nominated.pk, self.rejected.pk})
        rejected_row = next(r for r in payload["features"] if r["id"] == self.rejected.pk)
        self.assertEqual(rejected_row["status"], Feature.Status.REJECTED_UPLOAD)
        self.assertEqual(rejected_row["road_name"], "rejected_road")
        self.assertNotIn("geometry", rejected_row)

    def test_review_table_reads_json_string_properties(self):
        encoded = Feature.objects.create(
            layer=self.layer,
            geom=GEOSGeometry("LINESTRING(46.71 24.74, 46.72 24.75)", srid=4326),
            properties=json.dumps({"name": "Encoded Road", "highway": "tertiary"}),
            status=Feature.Status.STAGED,
            uploaded_by=self.user,
        )
        response = self.client.get(
            reverse("layer_review_table", kwargs={"layer_id": self.layer.pk}),
            {"status": Feature.Status.STAGED},
        )
        self.assertEqual(response.status_code, 200)
        row = next(r for r in response.json()["features"] if r["id"] == encoded.pk)
        self.assertEqual(row["road_name"], "Encoded Road")
        self.assertNotIn("property_entries", row)

    def test_review_table_pagination_and_status_filter(self):
        response = self.client.get(
            reverse("layer_review_table", kwargs={"layer_id": self.layer.pk}),
            {"page": 1, "page_size": 2, "status": Feature.Status.STAGED},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["pagination"]["page_size"], 2)
        self.assertEqual(payload["pagination"]["total"], 1)
        self.assertEqual(len(payload["features"]), 1)
        self.assertEqual(payload["features"][0]["id"], self.staged.pk)

    def test_review_table_list_all_returns_every_row(self):
        response = self.client.get(
            reverse("layer_review_table", kwargs={"layer_id": self.layer.pk}),
            {"list": "all"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["pagination"]["list_all"])
        self.assertEqual(payload["pagination"]["total"], 3)
        self.assertEqual(len(payload["features"]), 3)
        self.assertEqual(
            {row["id"] for row in payload["features"]},
            {self.staged.pk, self.nominated.pk, self.rejected.pk},
        )

    def test_review_feature_detail_includes_geometry(self):
        response = self.client.get(
            reverse(
                "layer_review_feature",
                kwargs={"layer_id": self.layer.pk, "feature_id": self.staged.pk},
            )
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["id"], self.staged.pk)
        self.assertIn("geometry", payload)
        self.assertEqual(payload["geometry"]["type"], "LineString")

    def test_review_geojson_requires_bbox_for_large_layers(self):
        with patch.object(review_api, "LARGE_LAYER_FEATURE_THRESHOLD", 2):
            payload = review_api.features_geojson(
                self.layer.pk,
                [
                    Feature.Status.STAGED,
                    Feature.Status.NOMINATED,
                    Feature.Status.REJECTED_UPLOAD,
                ],
            )
        self.assertTrue(payload["requires_bbox"])
        self.assertEqual(payload["features"], [])

    def test_review_reset_returns_feature_to_staged(self):
        action_url = reverse("layer_review_action", kwargs={"layer_id": self.layer.pk})
        response = self.client.post(
            action_url,
            data=json.dumps({"action": "reset", "feature_id": self.rejected.pk}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.rejected.refresh_from_db()
        self.assertEqual(self.rejected.status, Feature.Status.STAGED)

        table = self.client.get(
            reverse("layer_review_table", kwargs={"layer_id": self.layer.pk})
        ).json()
        self.assertEqual(table["counts"]["staged"], 2)
        self.assertEqual(table["counts"]["rejected_upload"], 0)

    def test_review_reset_from_included_returns_to_staged(self):
        action_url = reverse("layer_review_action", kwargs={"layer_id": self.layer.pk})
        response = self.client.post(
            action_url,
            data=json.dumps({"action": "reset", "feature_id": self.nominated.pk}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.nominated.refresh_from_db()
        self.assertEqual(self.nominated.status, Feature.Status.STAGED)

    def test_review_nominate_selected_updates_only_staged_ids(self):
        action_url = reverse("layer_review_action", kwargs={"layer_id": self.layer.pk})
        response = self.client.post(
            action_url,
            data=json.dumps(
                {
                    "action": "nominate_selected",
                    "feature_ids": [self.staged.pk, self.nominated.pk],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["updated"], 1)
        self.staged.refresh_from_db()
        self.nominated.refresh_from_db()
        self.assertEqual(self.staged.status, Feature.Status.NOMINATED)
        self.assertEqual(self.nominated.status, Feature.Status.NOMINATED)

    def test_review_reset_rejects_new_rows(self):
        action_url = reverse("layer_review_action", kwargs={"layer_id": self.layer.pk})
        response = self.client.post(
            action_url,
            data=json.dumps({"action": "reset", "feature_id": self.staged.pk}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.staged.refresh_from_db()
        self.assertEqual(self.staged.status, Feature.Status.STAGED)


class RoadNameExtractionTests(SimpleTestCase):
    def test_direct_name_field(self):
        self.assertEqual(
            extract_road_display_name({"name": "King Fahd Road"}),
            "King Fahd Road",
        )

    def test_bilingual_from_osm_other_tags(self):
        props = {
            "name": "شارع أسماء بنت مالك",
            "other_tags": (
                '"name:ar"=>"شارع أسماء بنت مالك",'
                '"name:en"=>"Asma Bint Malik Street","oneway"=>"yes"'
            ),
        }
        self.assertEqual(
            extract_road_display_name(props),
            "Asma Bint Malik Street / شارع أسماء بنت مالك",
        )

    def test_arabic_only_name(self):
        self.assertEqual(
            extract_road_display_name({"name": "طريق الملك"}),
            "طريق الملك",
        )

    def test_arabic_direct_with_english_in_other_tags(self):
        props = {
            "name": "طريق الأمير خالد بن بندر",
            "other_tags": '"name:en"=>"Khaled Ibn Bandar Street","oneway"=>"yes"',
        }
        self.assertEqual(
            extract_road_display_name(props),
            "Khaled Ibn Bandar Street / طريق الأمير خالد بن بندر",
        )

    def test_json_string_properties(self):
        props = json.dumps({"name": "Airport Road", "highway": "primary"})
        self.assertEqual(extract_road_display_name(props), "Airport Road")
        self.assertEqual(
            coerce_feature_properties(props),
            {"name": "Airport Road", "highway": "primary"},
        )
