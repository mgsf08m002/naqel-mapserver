"""Uploading real shapefiles: reading, comparing with the network, submitting and publishing."""

import io
import os
import shutil
import tempfile
import time
import zipfile
from unittest.mock import patch

import fiona
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from mapping.models import LineEditRequest, RiyadhRoad
from mapping.testing import RoadNetworkTestCase, add_test_road, create_user, line

from . import shapefile_io
from .models import Feature, Layer

EXISTING = line((46.68, 24.71), (46.69, 24.72))
JOINING = line((46.69, 24.72), (46.70, 24.73))
SEPARATE = line((46.80, 24.80), (46.81, 24.80))


def shapefile(roads, *, name="roads", crs="EPSG:4326", geometry="LineString", encoding="UTF-8",
              fields=("name", "highway"), leave_out=()) -> dict[str, bytes]:
    """The files of a shapefile by name. ``roads`` are (geometry, values) pairs."""
    folder = tempfile.mkdtemp()
    try:
        schema = {"geometry": geometry, "properties": {field: "str" for field in fields}}
        path = os.path.join(folder, f"{name}.shp")
        with fiona.open(path, "w", "ESRI Shapefile", schema, crs, encoding) as target:
            for shape, values in roads:
                properties = dict.fromkeys(fields) | dict(zip(fields, values))
                target.write({"type": "Feature", "geometry": shape, "properties": properties})
        files = {}
        for entry in os.scandir(folder):
            if os.path.splitext(entry.name)[1] not in leave_out:
                with open(entry.path, "rb") as source:
                    files[entry.name] = source.read()
        return files
    finally:
        shutil.rmtree(folder)


def zipped(files: dict[str, bytes], name="roads.zip") -> SimpleUploadedFile:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return SimpleUploadedFile(name, buffer.getvalue())


class ShapefileUploadTests(RoadNetworkTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.admin = create_user("admin", "system_admin")

    def setUp(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        patcher = patch.object(shapefile_io, "UPLOADS_ROOT", os.path.join(root, "uploads"))
        patcher.start()
        self.addCleanup(patcher.stop)
        add_test_road(1, EXISTING, name="Existing")

    def upload(self, files, user=None):
        """Send the files; on success the browser goes to the details page."""
        self.client.force_login(user or self.editor)
        if isinstance(files, dict):
            files = [SimpleUploadedFile(name, content) for name, content in files.items()]
        return self.client.post(reverse("upload"), {"files": files})

    def upload_and_compare(self, files, user=None) -> Layer:
        self.assertRedirects(self.upload(files, user), reverse("validate"))
        self.assertEqual(self.client.get(reverse("validate")).status_code, 200)
        response = self.client.post(reverse("validate"))
        layer = Layer.objects.latest("pk")
        self.assertRedirects(response, reverse("layer_review", args=[layer.pk]))
        return layer

    def submit_all(self, layer):
        self.post(layer.uploaded_by, "layer_review_action", {"action": "nominate_all"}, layer.pk)
        response = self.post(layer.uploaded_by, "layer_submit", {}, layer.pk)
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()

    def publish(self, files) -> RiyadhRoad:
        """Upload as a manager and return the newest published road."""
        self.submit_all(self.upload_and_compare(files, self.manager))
        return RiyadhRoad.objects.latest("gid")

    def assert_upload_error(self, files, message, user=None):
        response = self.upload(files, user)
        self.assertContains(response, message, html=False)
        self.assertFalse(Layer.objects.exists())
        self.assertEqual(os.listdir(shapefile_io.UPLOADS_ROOT), [])

    # Comparing with the network

    def test_roads_that_touch_existing_ones_are_staged(self):
        layer = self.upload_and_compare(
            shapefile([(EXISTING, ("Copy",)), (JOINING, ("Joining",)), (SEPARATE, ("Alone",))])
        )
        names = {feature.properties["name"] for feature in layer.features.all()}
        self.assertEqual(names, {"Joining", "Alone"})
        self.assertEqual(layer.skipped, {"already_on_map": 1})
        self.assertContains(
            self.client.get(reverse("layer_review", args=[layer.pk])), "1 already on the map"
        )

    def test_roads_that_cannot_be_used_are_counted(self):
        layer = self.upload_and_compare(
            shapefile(
                [
                    (SEPARATE, ("Good",)),
                    (SEPARATE, ("Repeated",)),
                    (line((39.17, 21.54), (39.18, 21.55)), ("Jeddah",)),
                    (line((46.6, 24.6), (46.61, 24.6)), ("n" * 101,)),
                    (None, ("Empty",)),
                ],
                fields=("name",),
            )
        )
        self.assertEqual(layer.features.count(), 1)
        self.assertEqual(
            layer.skipped,
            {"repeated": 1, "outside_area": 1, "name_too_long": 1, "not_a_line": 1},
        )

    def test_points_never_reach_the_review(self):
        self.upload(
            shapefile([({"type": "Point", "coordinates": (46.7, 24.7)}, ("P",))], geometry="Point")
        )
        response = self.client.post(reverse("validate"))
        self.assertContains(response, "No new roads to review in this file.")
        self.assertContains(response, "1 not a line")
        self.assertFalse(Layer.objects.exists())

    def test_3d_lines_and_projected_coordinates(self):
        flat = self.upload_and_compare(
            shapefile(
                [({"type": "LineString", "coordinates": [(46.8, 24.8, 600), (46.81, 24.8, 610)]}, ())],
                geometry="3D LineString",
            )
        )
        utm = self.upload_and_compare(
            shapefile([(line((682000, 2744000), (683000, 2744000)), ())], crs="EPSG:32638")
        )
        for layer in (flat, utm):
            geometry = layer.features.get().geom
            self.assertFalse(geometry.hasz)
            self.assertTrue(46 < geometry.coords[0][0] < 47 and 24 < geometry.coords[0][1] < 25)

    # Reading the files

    def test_missing_prj_is_refused_instead_of_guessed(self):
        self.assert_upload_error(
            shapefile([(SEPARATE, ())], leave_out=(".prj",)), "no coordinate system"
        )

    def test_arabic_names_without_cpg(self):
        for encoding in ("UTF-8", "CP1256"):
            with self.subTest(encoding):
                files = shapefile(
                    [(SEPARATE, ("طريق الملك فهد",))], encoding=encoding, leave_out=(".cpg",)
                )
                stem = bytearray(files["roads.dbf"])
                stem[29] = 0  # No language in the table header either.
                layer = self.upload_and_compare({**files, "roads.dbf": bytes(stem)})
                self.assertEqual(layer.features.get().properties["name"], "طريق الملك فهد")

    def test_damaged_and_unusable_uploads_get_a_message(self):
        good = shapefile([(SEPARATE, ())])
        self.assert_upload_error([SimpleUploadedFile("a.zip", b"not a zip")], "open this zip file")
        self.assert_upload_error({"notes.txt": b"hello"}, "lu-error")
        self.assert_upload_error({**good, "roads.shp": b"broken"}, "lu-error")

    def test_upper_case_names_and_folders_in_a_zip(self):
        files = {f"Data/{name.upper()}": content
                 for name, content in shapefile([(SEPARATE, ())]).items()}
        layer = self.upload_and_compare([zipped(files, "ROADS.ZIP")])
        self.assertEqual((layer.name, layer.features.count()), ("ROADS", 1))

    def test_two_layers_can_be_chosen_from(self):
        both = {**shapefile([(SEPARATE, ())], name="a"), **shapefile([(JOINING, ())], name="b")}
        response = self.upload([zipped(both)])
        self.assertContains(response, 'value="a"')
        self.assertRedirects(
            self.client.post(reverse("upload"), {"selected": "b"}), reverse("validate")
        )
        self.client.post(reverse("validate"))
        self.assertEqual(Layer.objects.get().name, "b")

    def test_files_are_deleted_after_use_and_when_abandoned(self):
        root = shapefile_io.UPLOADS_ROOT
        self.upload(shapefile([(SEPARATE, ())]))
        self.upload(shapefile([(SEPARATE, ())]))
        self.assertEqual(len(os.listdir(root)), 1)
        self.client.post(reverse("validate"))
        self.assertEqual(os.listdir(root), [])

        self.upload(shapefile([(SEPARATE, ())]))
        abandoned = os.path.join(root, os.listdir(root)[0])
        day_old = time.time() - shapefile_io.UPLOAD_MAX_AGE_SECONDS - 60
        os.utime(abandoned, (day_old, day_old))
        self.upload(shapefile([(SEPARATE, ())]), self.manager)
        self.assertFalse(os.path.exists(abandoned))

    # Publishing and review

    def test_attributes_are_translated_for_the_network(self):
        road = self.publish(
            shapefile(
                [(SEPARATE, ("Ring Road", "primary", "yes", "yes", "no", "50 mph", "12", "1"))],
                fields=("name", "highway", "oneway", "bridge", "tunnel", "maxspeed", "osm_id", "layer"),
            )
        )
        self.assertEqual(
            (road.name, road.fclass, road.oneway, road.bridge, road.tunnel, road.maxspeed,
             road.osm_id, road.layer),
            ("Ring Road", "primary", "F", "T", "F", 80, "12", 1),
        )
        self.assertGreater(road.shape_length, 0)

    def test_both_languages_are_kept(self):
        road = self.publish(
            shapefile(
                [(SEPARATE, ("King Road", '"name:ar"=>"طريق الملك"'))],
                fields=("name", "other_tags"),
            )
        )
        self.assertEqual((road.name_en, road.name_ar), ("King Road", "طريق الملك"))

    def test_manager_submit_reports_what_was_published(self):
        layer = self.upload_and_compare(
            shapefile([(SEPARATE, ()), (JOINING, ())]), self.manager
        )
        add_test_road(2, JOINING)  # Someone else adds one of them in the meantime.
        body = self.submit_all(layer)
        self.assertIn("published=1&already_on_map=1&submitted=0", body["redirect_url"])
        self.assertIsNotNone(body["tiles_version"])
        self.assertEqual(RiyadhRoad.objects.count(), 3)
        layer.refresh_from_db()
        self.assertEqual(layer.status, Layer.Status.COMPLETED)
        request = LineEditRequest.objects.get()
        self.assertEqual((request.status, request.request_category), ("approved", "layer_upload"))
        self.assertIsNotNone(request.published_road_id)
        self.assertEqual(self.client.get(body["redirect_url"]).status_code, 200)

    def test_publishing_is_all_or_nothing(self):
        layer = self.upload_and_compare(
            shapefile([(SEPARATE, ()), (JOINING, ())]), self.manager
        )
        self.post(self.manager, "layer_review_action", {"action": "nominate_all"}, layer.pk)
        Feature.objects.filter(pk=layer.features.latest("pk").pk).update(
            geom="SRID=4326;POINT(46.7 24.7)"
        )
        response = self.post(self.manager, "layer_submit", {}, layer.pk)
        self.assertGreaterEqual(response.status_code, 400)
        self.assertEqual(RiyadhRoad.objects.count(), 1)
        layer.refresh_from_db()
        self.assertEqual(layer.status, Layer.Status.DRAFT)

    def test_editor_upload_goes_through_review(self):
        layer = self.upload_and_compare(
            shapefile([(SEPARATE, ("One", "primary")), (JOINING, ("Two", "service"))])
        )
        body = self.submit_all(layer)
        self.assertIn("submitted=2", body["redirect_url"])
        self.assertEqual(self.post(self.editor, "layer_submit", {}, layer.pk).status_code, 400)

        first, second = LineEditRequest.objects.order_by("pk")
        self.assertEqual((first.requester, first.current_feature_label), (self.editor, "Primary Road"))
        approved = self.post(self.manager, "mapping:approve_request", {}, first.pk).json()
        self.assertEqual(RiyadhRoad.objects.get(id=approved["remote_road_id"]).name, "One")
        layer.refresh_from_db()
        self.assertEqual(layer.status, Layer.Status.SUBMITTED)
        self.post(self.manager, "mapping:reject_request", {"no_reason": True}, second.pk)
        layer.refresh_from_db()
        self.assertEqual((layer.status, layer.features.count()), (Layer.Status.COMPLETED, 0))

    # Unfinished uploads

    def test_unfinished_uploads_are_listed_and_can_be_discarded(self):
        layer = self.upload_and_compare(shapefile([(SEPARATE, ())]))
        review_url = reverse("layer_review", args=[layer.pk])
        self.assertContains(self.client.get(reverse("upload")), review_url)

        self.assertEqual(self.post(self.manager, "layer_discard", {}, layer.pk).status_code, 404)
        self.assertNotContains(self.client.get(reverse("upload")), review_url)

        self.assertRedirects(
            self.post(self.editor, "layer_discard", {}, layer.pk), reverse("upload")
        )
        self.assertFalse(Layer.objects.exists())

    def test_submitted_uploads_cannot_be_discarded(self):
        layer = self.upload_and_compare(shapefile([(SEPARATE, ())]))
        self.submit_all(layer)
        self.post(self.editor, "layer_discard", {}, layer.pk)
        self.assertTrue(Layer.objects.filter(pk=layer.pk).exists())
