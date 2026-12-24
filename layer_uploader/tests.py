import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import GEOSGeometry
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from mapping.models import LineEditRequest
from system_admin.models import UserProfile

from mapping.approval_categories import (
    EDIT_TYPE_LAYER_UPLOAD,
    UPLOAD_SHAPEFILE_FIELD_KEY,
)
from .models import Feature, Layer
from .shapefile_properties import coerce_feature_properties, extract_road_display_name
from .utils import _geometry_from_db_wkb, simplify_crs
from . import api as review_api


class _StubFionaSource:
    crs = 'PROJCS["WGS 84 / Pseudo-Mercator",AUTHORITY["EPSG","3857"]]'

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def __len__(self):
        return 12


class ValidateViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="testpass123",
        )
        self.client.force_login(self.user)

        session = self.client.session
        session["temp_dir"] = "C:\\temp\\geotrak-upload"
        session["selected"] = "uploaded_roads"
        session.save()

    def _make_stub_new_features(self, count):
        return [
            {
                "geom": GEOSGeometry("LINESTRING(46.68 24.71, 46.69 24.72)", srid=4326),
                "properties": {"name": f"road_{i}", "fclass": "residential"},
            }
            for i in range(count)
        ]

    def test_validate_post_stores_new_features_in_local_db(self):
        stub_features = self._make_stub_new_features(4)

        with (
            patch(
                "layer_uploader.views.find_shapefile_path",
                return_value="C:\\temp\\geotrak-upload\\uploaded_roads.shp",
            ),
            patch("layer_uploader.views.fiona.open", return_value=_StubFionaSource()),
            patch(
                "layer_uploader.views.find_new_features_against_riyadh_roads",
                return_value=stub_features,
            ) as compare_mock,
        ):
            response = self.client.post(reverse("validate"))

        layer = Layer.objects.get()
        self.assertRedirects(
            response, reverse("layer_review", kwargs={"layer_id": layer.pk})
        )
        compare_mock.assert_called_once_with("C:\\temp\\geotrak-upload\\uploaded_roads.shp")
        self.assertEqual(layer.status, Layer.Status.DRAFT)
        self.assertEqual(layer.new_features, 4)

        features = Feature.objects.filter(layer=layer)
        self.assertEqual(features.count(), 4)
        for feat in features:
            self.assertEqual(feat.status, Feature.Status.STAGED)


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

    def test_uploader_nominate_and_submit_creates_pending_edit_requests(self):
        self.client.force_login(self.editor)
        action_url = reverse("layer_review_action", kwargs={"layer_id": self.layer.pk})

        response = self.client.post(
            action_url,
            data=json.dumps({"action": "nominate", "feature_id": self.feature.pk}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.feature.refresh_from_db()
        self.assertEqual(self.feature.status, Feature.Status.NOMINATED)

        submit_url = reverse("layer_submit", kwargs={"layer_id": self.layer.pk})
        response = self.client.post(submit_url, data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["submitted_count"], 1)
        self.assertFalse(payload["auto_published"])

        self.layer.refresh_from_db()
        self.feature.refresh_from_db()
        self.assertEqual(self.layer.status, Layer.Status.SUBMITTED)
        self.assertEqual(self.feature.status, Feature.Status.AWAITING_MANAGER)

        edit_request = LineEditRequest.objects.get()
        self.assertEqual(edit_request.request_category, "layer_upload")
        self.assertEqual(edit_request.edit_type, EDIT_TYPE_LAYER_UPLOAD)
        self.assertEqual(edit_request.layer_upload_feature_id, self.feature.pk)
        self.assertEqual(edit_request.requester_id, self.editor.pk)
        self.assertEqual(edit_request.status, "pending")
        self.assertEqual(
            edit_request.fields_data.get(UPLOAD_SHAPEFILE_FIELD_KEY), "test_layer"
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

    def test_superuser_self_upload_auto_publishes_on_submit(self):
        admin_layer = Layer.objects.create(
            name="admin_self_layer",
            uploaded_by=self.editor,
            srid=4326,
            total_features=1,
            new_features=1,
            status=Layer.Status.DRAFT,
        )
        admin_feature = Feature.objects.create(
            layer=admin_layer,
            geom=self.geom,
            properties={"name": "Admin Road", "fclass": "residential"},
            status=Feature.Status.STAGED,
            uploaded_by=self.editor,
        )
        user_model = get_user_model()
        admin = user_model.objects.create_superuser(
            username="upload_admin",
            email="upload_admin@example.com",
            password="testpass123",
        )
        admin_layer.uploaded_by = admin
        admin_layer.save(update_fields=["uploaded_by"])

        self.client.force_login(admin)
        nominate_url = reverse("layer_review_action", kwargs={"layer_id": admin_layer.pk})
        self.client.post(
            nominate_url,
            data=json.dumps({"action": "nominate", "feature_id": admin_feature.pk}),
            content_type="application/json",
        )

        submit_url = reverse("layer_submit", kwargs={"layer_id": admin_layer.pk})

        def _fake_publish(feature):
            feature.delete()
            from layer_uploader.services import refresh_layer_completion

            refresh_layer_completion(feature.layer)
            return 88002.0

        with patch(
            "layer_uploader.services.approve_and_publish_feature",
            side_effect=_fake_publish,
        ):
            response = self.client.post(submit_url, data="{}", content_type="application/json")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["auto_published"])
        self.assertEqual(payload["published_count"], 1)
        edit_request = LineEditRequest.objects.get()
        self.assertEqual(edit_request.status, "approved")
        self.assertEqual(edit_request.request_category, "layer_upload")
        self.assertEqual(edit_request.requester_id, admin.pk)
        self.assertEqual(edit_request.reviewed_by_id, admin.pk)
        self.assertEqual(edit_request.published_road_id, 88002)

    def test_manager_self_upload_auto_publishes_on_submit(self):
        manager_layer = Layer.objects.create(
            name="manager_self_layer",
            uploaded_by=self.manager,
            srid=4326,
            total_features=1,
            new_features=1,
            status=Layer.Status.DRAFT,
        )
        manager_feature = Feature.objects.create(
            layer=manager_layer,
            geom=self.geom,
            properties={"name": "Mgr Road", "fclass": "residential"},
            status=Feature.Status.STAGED,
            uploaded_by=self.manager,
        )

        self.client.force_login(self.manager)
        nominate_url = reverse("layer_review_action", kwargs={"layer_id": manager_layer.pk})
        self.client.post(
            nominate_url,
            data=json.dumps({"action": "nominate", "feature_id": manager_feature.pk}),
            content_type="application/json",
        )

        submit_url = reverse("layer_submit", kwargs={"layer_id": manager_layer.pk})

        def _fake_publish(feature):
            feature.delete()
            from layer_uploader.services import refresh_layer_completion

            refresh_layer_completion(feature.layer)
            return 88001.0

        with patch(
            "layer_uploader.services.approve_and_publish_feature",
            side_effect=_fake_publish,
        ):
            response = self.client.post(submit_url, data="{}", content_type="application/json")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["auto_published"])
        self.assertEqual(payload["published_count"], 1)
        self.assertIsNotNone(payload.get("tiles_version"))
        self.assertIn("auto_published=1", payload["redirect_url"])
        edit_request = LineEditRequest.objects.get()
        self.assertEqual(edit_request.status, "approved")
        self.assertEqual(edit_request.request_category, "layer_upload")
        self.assertEqual(edit_request.edit_type, EDIT_TYPE_LAYER_UPLOAD)
        self.assertEqual(edit_request.requester_id, self.manager.pk)
        self.assertEqual(edit_request.reviewed_by_id, self.manager.pk)
        self.assertEqual(edit_request.published_road_id, 88001)

        manager_layer.refresh_from_db()
        self.assertEqual(manager_layer.status, Layer.Status.COMPLETED)
        self.assertFalse(Feature.objects.filter(pk=manager_feature.pk).exists())

    def test_manager_auto_publish_appears_in_my_edits(self):
        manager_layer = Layer.objects.create(
            name="my_edits_layer",
            uploaded_by=self.manager,
            srid=4326,
            total_features=1,
            new_features=1,
            status=Layer.Status.DRAFT,
        )
        manager_feature = Feature.objects.create(
            layer=manager_layer,
            geom=self.geom,
            properties={"name": "My Edits Road", "fclass": "motorway"},
            status=Feature.Status.STAGED,
            uploaded_by=self.manager,
        )

        self.client.force_login(self.manager)
        nominate_url = reverse("layer_review_action", kwargs={"layer_id": manager_layer.pk})
        self.client.post(
            nominate_url,
            data=json.dumps({"action": "nominate", "feature_id": manager_feature.pk}),
            content_type="application/json",
        )
        submit_url = reverse("layer_submit", kwargs={"layer_id": manager_layer.pk})

        with patch(
            "layer_uploader.services.approve_and_publish_feature",
            return_value=88055.0,
        ):
            response = self.client.post(submit_url, data="{}", content_type="application/json")

        self.assertEqual(response.status_code, 200)

        my_edits_url = reverse("mapping:list_my_edit_requests")
        payload = self.client.get(my_edits_url).json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["requests"]), 1)
        item = payload["requests"][0]
        self.assertEqual(item["status"], "approved")
        self.assertEqual(item["request_category"], "layer_upload")
        self.assertEqual(item["request_category_label"], "Layer Upload")
        self.assertTrue(item["can_open_on_map"])
        self.assertEqual(item["map_road_id"], 88055)

    def test_manager_approves_layer_upload_via_map_api(self):
        self.feature.status = Feature.Status.AWAITING_MANAGER
        self.feature.save(update_fields=["status"])
        self.layer.status = Layer.Status.SUBMITTED
        self.layer.save(update_fields=["status"])

        edit_request = LineEditRequest.objects.create(
            requester=self.editor,
            edit_type=EDIT_TYPE_LAYER_UPLOAD,
            geometry=json.loads(self.geom.geojson),
            fields_data={"layer_name": self.layer.name, "layer_id": self.layer.pk},
            layer_upload_feature_id=self.feature.pk,
        )

        self.client.force_login(self.manager)

        def _fake_approve(edit_request):
            from layer_uploader.services import refresh_layer_completion

            feat = Feature.objects.filter(
                pk=edit_request.layer_upload_feature_id
            ).first()
            if feat:
                layer = feat.layer
                feat.delete()
                refresh_layer_completion(layer)
            return 99901.0, "unclassified"

        with patch(
            "mapping.views.approve_layer_upload_edit_request",
            side_effect=_fake_approve,
        ) as approve_mock:
            response = self.client.post(
                reverse(
                    "mapping:approve_request",
                    kwargs={"request_id": edit_request.pk},
                )
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload.get("fclass"), "unclassified")
        self.assertIsNotNone(payload.get("tiles_version"))
        approve_mock.assert_called_once()
        edit_request.refresh_from_db()
        self.assertEqual(edit_request.status, "approved")
        self.assertEqual(edit_request.published_road_id, 99901)
        self.assertFalse(Feature.objects.filter(pk=self.feature.pk).exists())
        self.layer.refresh_from_db()
        self.assertEqual(self.layer.status, Layer.Status.COMPLETED)

    def test_manager_rejects_layer_upload_via_map_api(self):
        self.feature.status = Feature.Status.AWAITING_MANAGER
        self.feature.save(update_fields=["status"])
        self.layer.status = Layer.Status.SUBMITTED
        self.layer.save(update_fields=["status"])

        edit_request = LineEditRequest.objects.create(
            requester=self.editor,
            edit_type=EDIT_TYPE_LAYER_UPLOAD,
            geometry=json.loads(self.geom.geojson),
            fields_data={"layer_name": self.layer.name},
            layer_upload_feature_id=self.feature.pk,
        )

        self.client.force_login(self.manager)
        response = self.client.post(
            reverse(
                "mapping:reject_request",
                kwargs={"request_id": edit_request.pk},
            ),
            data={"no_reason": True},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        edit_request.refresh_from_db()
        self.assertEqual(edit_request.status, "rejected")
        self.assertFalse(Feature.objects.filter(pk=self.feature.pk).exists())
        self.layer.refresh_from_db()
        self.assertEqual(self.layer.status, Layer.Status.COMPLETED)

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


class CrsParsingTests(SimpleTestCase):
    def test_simplify_crs_parses_fiona_epsg_string(self):
        class _EpsgCrs:
            def to_epsg(self):
                return 3857

            def __str__(self):
                return "EPSG:3857"

        name, epsg = simplify_crs(_EpsgCrs())
        self.assertEqual(epsg, "3857")
        self.assertIn("Mercator", name)

    def test_simplify_crs_parses_legacy_wkt(self):
        wkt = 'PROJCS["WGS 84 / Pseudo-Mercator",AUTHORITY["EPSG","3857"]]'
        name, epsg = simplify_crs(wkt)
        self.assertEqual(epsg, "3857")
        self.assertIn("Pseudo-Mercator", name)


class PublishGeometryTests(SimpleTestCase):
    def test_polygon_boundary_converts_to_linestring(self):
        from layer_uploader.services import normalize_geometry_json_for_roads

        square = {
            "type": "Polygon",
            "coordinates": [
                [
                    [46.68, 24.71],
                    [46.69, 24.71],
                    [46.69, 24.72],
                    [46.68, 24.72],
                    [46.68, 24.71],
                ]
            ],
        }
        normalized = normalize_geometry_json_for_roads(square)
        self.assertIn(normalized["type"], ("LineString", "MultiLineString"))
        self.assertTrue(normalized.get("coordinates"))

    def test_prepare_road_fields_defaults_fclass(self):
        from layer_uploader.services import prepare_road_fields_for_publish

        fields = prepare_road_fields_for_publish(properties={})
        self.assertEqual(fields["fclass"], "unclassified")

    def test_prepare_road_fields_uses_feature_label_before_default(self):
        from layer_uploader.services import prepare_road_fields_for_publish

        fields = prepare_road_fields_for_publish(
            fields_data={},
            current_feature_label="Motorway",
        )
        self.assertEqual(fields["fclass"], "motorway")


class GeometryLoadingTests(SimpleTestCase):
    def test_geometry_from_db_wkb_wraps_bytes_in_memoryview(self):
        fake_geom = type("FakeGeom", (), {})()

        with patch("layer_uploader.utils.GEOSGeometry", return_value=fake_geom) as geos_mock:
            result = _geometry_from_db_wkb(b"\x01\x02\x03\x04", srid=3857)

        self.assertIs(result, fake_geom)
        geos_input = geos_mock.call_args.args[0]
        self.assertIsInstance(geos_input, memoryview)
        self.assertEqual(geos_input.tobytes(), b"\x01\x02\x03\x04")
        self.assertEqual(result.srid, 3857)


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
