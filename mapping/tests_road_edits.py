"""Saving, reviewing and deleting roads against a real road network table."""

from concurrent.futures import ThreadPoolExecutor

from django.db import connections
from django.test import TransactionTestCase
from django.urls import reverse

from .models import LineEditRequest, MapDataVersion, RiyadhRoad
from .riyadh_network import current_riyadh_tiles_version
from .road_edits import RoadEditError, approve_request, save_road
from .road_geometry import line_parts
from .road_network import add_road
from .testing import (
    BOTH_DATABASES,
    RoadNetworkTestCase,
    add_test_road,
    create_road_table,
    create_user,
    line,
)

STREET = line((46.68, 24.71), (46.69, 24.72))
RESHAPED = line((46.68, 24.71), (46.685, 24.717), (46.69, 24.72))
FAR_AWAY = line((46.80, 24.80), (46.81, 24.80))
TWO_PARTS = {
    "type": "MultiLineString",
    "coordinates": [[[46.70, 24.70], [46.71, 24.70]], [[46.72, 24.70], [46.73, 24.70]]],
}
ATTRIBUTES = {
    "ref": "65",
    "oneway": "F",
    "maxspeed": 80,
    "bridge": "T",
    "tunnel": "F",
    "layer": 1,
    "osm_id": "123",
}


class RoadEditTests(RoadNetworkTestCase):
    def setUp(self):
        add_test_road(
            1, STREET, name="King Road", name_en="King Road", name_ar="طريق الملك", **ATTRIBUTES
        )
        add_test_road(2, TWO_PARTS, name="Split Road", name_en="Split Road")

    def road(self, road_id=1) -> RiyadhRoad:
        return RiyadhRoad.objects.get(id=road_id)

    def assert_attributes_kept(self, road):
        for column, value in ATTRIBUTES.items():
            self.assertEqual(getattr(road, column), value, column)

    def submit_and_approve(self, road_id=1, **changes) -> dict:
        response = self.save_road(self.editor, self.open_road(self.editor, road_id), **changes)
        self.assertTrue(response.json()["pending_submitted"], response.json())
        approved = self.post(
            self.manager, "mapping:approve_request", {}, response.json()["request_id"]
        )
        self.assertEqual(approved.status_code, 200, approved.json())
        return approved.json()

    def test_road_code_always_matches_the_road_type(self):
        self.submit_and_approve(current_feature_label="Primary Road")
        self.assertEqual(self.road().code, 5113)
        self.submit_and_approve(current_feature_label="Retaining Wall")
        self.assertIsNone(self.road().code)
        road_id = add_road(FAR_AWAY, {"fclass": "service"})
        self.assertEqual(self.road(road_id).code, 5141)

    def test_approved_edits_keep_every_other_attribute(self):
        for changes in (
            {"name": "New Name"},
            {"current_feature_label": "Primary Road"},
            {"geometry": RESHAPED},
        ):
            with self.subTest(changes):
                self.submit_and_approve(**changes)
                self.assert_attributes_kept(self.road())

    def test_type_change_keeps_both_names(self):
        for user in (self.editor, self.manager):
            with self.subTest(user.username):
                label = "Primary Road" if user == self.editor else "Service Road"
                response = self.save_road(
                    user, self.open_road(user, 1), current_feature_label=label
                ).json()
                if response.get("pending_submitted"):
                    self.post(self.manager, "mapping:approve_request", {}, response["request_id"])
                road = self.road()
                self.assertEqual((road.name_en, road.name_ar), ("King Road", "طريق الملك"))
        self.assertEqual(self.road().fclass, "service")

    def test_renaming_replaces_both_languages(self):
        self.submit_and_approve(name="طريق جديد")
        road = self.road()
        self.assertEqual((road.name, road.name_en, road.name_ar), ("طريق جديد", None, "طريق جديد"))

    def test_reshaping_keeps_all_parts(self):
        moved = {
            "type": "MultiLineString",
            "coordinates": [[[46.70, 24.701], [46.71, 24.70]], TWO_PARTS["coordinates"][1]],
        }
        self.submit_and_approve(2, geometry=moved)
        self.assertEqual(len(self.road(2).geom), 2)

    def test_edit_that_drops_a_part_is_refused(self):
        response = self.save_road(
            self.manager, self.open_road(self.manager, 2), geometry=line((46.70, 24.70), (46.71, 24.701))
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(self.road(2).geom), 2)

    def test_reshaping_updates_the_length(self):
        self.submit_and_approve(geometry=RESHAPED)
        road = self.road()
        self.assertAlmostEqual(float(road.shape_length), road.geom.length, places=3)

    def test_approval_does_not_undo_a_later_closure(self):
        opened = self.open_road(self.editor, 1)
        request_id = self.save_road(self.editor, opened, name="New Name").json()["request_id"]
        closed = self.save_road(self.editor, opened, closure_changed=True, road_closure=1)
        self.assertTrue(closed.json()["closure_applied"], closed.json())
        self.post(self.manager, "mapping:approve_request", {}, request_id)
        self.assertEqual((self.road().name, self.road().road_closure), ("New Name", 1))

    def test_stale_tab_cannot_overwrite_newer_work(self):
        first, second = self.open_road(self.manager, 1), self.open_road(self.manager, 1)
        saved = self.save_road(self.manager, first, name="First").json()
        response = self.save_road(self.manager, second, name="Second")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.json()["road_changed"])
        self.assertEqual(self.road().name, "First")
        # The version in the answer lets the same tab continue.
        again = self.save_road(
            self.manager, {**first, "road_version": saved["road_version"]}, name="Third"
        )
        self.assertEqual(again.status_code, 200)

    def test_blocked_edit_leaves_the_closure_alone(self):
        opened = self.open_road(self.editor, 1)
        self.save_road(self.editor, opened, name="Waiting")
        response = self.save_road(
            self.editor, opened, name="Other", closure_changed=True, road_closure=1
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.road().road_closure, 0)

    def test_type_and_closure_together_keep_both(self):
        response = self.save_road(
            self.editor,
            self.open_road(self.editor, 1),
            current_feature_label="Primary Road",
            name="",
            closure_changed=True,
            road_closure=1,
        ).json()
        self.assertTrue(response["pending_submitted"] and response["closure_applied"])
        self.assertEqual(self.road().road_closure, 1)
        self.post(self.manager, "mapping:approve_request", {}, response["request_id"])
        road = self.road()
        self.assertEqual((road.fclass, road.name, road.road_closure), ("primary", "", 1))

    def test_saving_without_a_change_creates_nothing(self):
        for user in (self.editor, self.manager):
            response = self.save_road(user, self.open_road(user, 1))
            self.assertTrue(response.json()["no_changes"])
        self.assertFalse(LineEditRequest.objects.exists())

    def test_editor_closure_is_live_without_review(self):
        response = self.save_road(
            self.editor, self.open_road(self.editor, 1), closure_changed=True, road_closure=1
        ).json()
        self.assertTrue(response["closure_applied"])
        self.assertEqual(int(response["tiles_version"]), current_riyadh_tiles_version())
        self.assertFalse(LineEditRequest.objects.exists())

    def test_reviewing_twice_is_refused(self):
        request_id = self.save_road(
            self.editor, self.open_road(self.editor, 1), name="New Name"
        ).json()["request_id"]
        self.assertEqual(
            self.post(self.manager, "mapping:approve_request", {}, request_id).status_code, 200
        )
        for url_name in ("mapping:approve_request", "mapping:reject_request"):
            response = self.post(self.manager, url_name, {"no_reason": True}, request_id)
            self.assertEqual(response.status_code, 409)
            self.assertTrue(response.json()["already_reviewed"])
        details = self.get(self.manager, "mapping:get_request_details", request_id)
        self.assertEqual(details.status_code, 409)

    def test_too_long_name_is_a_clear_error(self):
        response = self.save_road(self.editor, self.open_road(self.editor, 1), name="x" * 101)
        self.assertEqual(response.status_code, 400)
        self.assertIn("100", response.json()["message"])

    def test_roads_are_found_by_id_when_gid_differs(self):
        add_test_road(50, FAR_AWAY, name="Fifty", gid=1050)
        self.assertEqual(self.open_road(self.editor, 50)["fields_data"]["name"], "Fifty")
        self.save_road(self.manager, self.open_road(self.manager, 50), name="Renamed")
        self.assertEqual(self.road(50).name, "Renamed")
        self.assertEqual(self.get(self.editor, "mapping:get_riyadh_road_details", 1050).status_code, 404)

    def test_missing_road_is_404(self):
        response = self.save_road(
            self.manager, {**self.open_road(self.manager, 1), "riyadh_road_id": 999}, name="x"
        )
        self.assertEqual(response.status_code, 404)

    # New roads

    def test_editor_draws_a_road_and_a_manager_approves_it(self):
        response = self.draw_road(self.editor, FAR_AWAY, fields_data={"name": "Drawn"}).json()
        self.assertTrue(response["pending_submitted"])
        result = self.post(
            self.manager, "mapping:approve_request", {}, response["request_id"]
        ).json()
        road = self.road(result["remote_road_id"])
        self.assertEqual((road.name, road.name_en, road.fclass), ("Drawn", "Drawn", "primary"))
        self.assertEqual(road.gid, road.id)
        self.assertGreater(road.shape_length, 0)

    def test_same_road_is_never_added_twice(self):
        self.assertEqual(self.draw_road(self.manager, FAR_AWAY).status_code, 200)
        for user in (self.manager, self.editor):
            reversed_road = line(*reversed(FAR_AWAY["coordinates"]))
            self.assertEqual(self.draw_road(user, reversed_road).status_code, 409)
        self.assertEqual(RiyadhRoad.objects.count(), 3)

    def test_same_road_cannot_wait_twice_or_be_approved_twice(self):
        first = self.draw_road(self.editor, FAR_AWAY).json()["request_id"]
        self.assertEqual(self.draw_road(self.editor, FAR_AWAY).status_code, 409)
        copy = LineEditRequest.objects.get(pk=first)
        copy.pk = None
        copy.save()
        self.assertEqual(
            self.post(self.manager, "mapping:approve_request", {}, first).status_code, 200
        )
        self.assertEqual(
            self.post(self.manager, "mapping:approve_request", {}, copy.pk).status_code, 409
        )

    def test_road_that_joins_or_crosses_another_is_new(self):
        joining = line((46.69, 24.72), (46.70, 24.73))
        crossing = line((46.68, 24.72), (46.69, 24.71))
        for geometry in (joining, crossing):
            self.assertEqual(self.draw_road(self.manager, geometry).status_code, 200)

    def test_road_outside_riyadh_or_malformed_is_refused(self):
        for geometry in (
            line((39.17, 21.54), (39.18, 21.55)),
            line((46.68, 24.71), (46.68, 24.71)),
            line((46.68, 24.71)),
            {"type": "Point", "coordinates": [46.68, 24.71]},
            None,
        ):
            with self.subTest(geometry):
                self.assertEqual(self.draw_road(self.manager, geometry).status_code, 400)

    def test_new_road_needs_a_type(self):
        self.assertEqual(self.draw_road(self.editor, FAR_AWAY, label="Line").status_code, 400)

    def test_new_id_skips_numbers_already_in_use(self):
        with connections["riyadh_roads"].cursor() as cursor:
            cursor.execute("SELECT nextval(pg_get_serial_sequence('riyadh_roads', 'gid'))")
            upcoming = cursor.fetchone()[0] + 1
        if not RiyadhRoad.objects.filter(id=upcoming).exists():
            add_test_road(upcoming, line((46.9, 24.9), (46.91, 24.9)))
        self.assertGreater(
            self.draw_road(self.manager, FAR_AWAY).json()["remote_road_id"], upcoming
        )

    # Deletes

    def test_delete_is_live_for_managers_and_reviewed_for_editors(self):
        response = self.post(self.editor, "mapping:create_delete_request", {"road_id": 1}).json()
        self.assertTrue(response["pending_submitted"])
        self.assertTrue(RiyadhRoad.objects.filter(id=1).exists())
        self.post(self.manager, "mapping:approve_request", {}, response["request_id"])
        self.assertFalse(RiyadhRoad.objects.filter(id=1).exists())

        response = self.post(self.manager, "mapping:create_delete_request", {"road_id": 2}).json()
        self.assertEqual(response["deleted_road_id"], 2)
        self.assertFalse(RiyadhRoad.objects.filter(id=2).exists())
        statuses = set(LineEditRequest.objects.values_list("status", flat=True))
        self.assertEqual(statuses, {"approved"})

    def test_failed_delete_leaves_nothing_behind(self):
        for road_id, status in ((999, 404), (None, 400), ("x", 400)):
            response = self.post(
                self.manager, "mapping:create_delete_request", {"road_id": road_id}
            )
            self.assertEqual(response.status_code, status)
        self.assertFalse(LineEditRequest.objects.exists())

    def test_editors_cannot_review(self):
        request_id = self.draw_road(self.editor, FAR_AWAY).json()["request_id"]
        for url_name in ("mapping:approve_request", "mapping:reject_request"):
            self.assertEqual(self.post(self.editor, url_name, {}, request_id).status_code, 403)

    # Search and map version

    def test_search_finds_both_languages_and_treats_wildcards_as_text(self):
        url = "mapping:riyadh_road_search"
        for query, expected in (("king", [1]), ("الملك", [1]), ("%%", []), ("__", []), ("k\x00ing", [1])):
            response = self.get(self.editor, url, q=query)
            self.assertEqual(response.status_code, 200)
            self.assertEqual([r["id"] for r in response.json()["results"]], expected, query)

    def test_every_live_change_raises_the_shared_map_version(self):
        def version():
            return int(self.client.get(reverse("mapping:riyadh_roads_map_sync")).json()["tiles_version"])

        before = version()
        self.save_road(self.manager, self.open_road(self.manager, 1), name="A")
        after_edit = version()
        self.draw_road(self.manager, FAR_AWAY)
        self.assertLess(before, after_edit)
        self.assertLess(after_edit, version())
        self.assertEqual(MapDataVersion.objects.count(), 1)


class ParallelEditTests(TransactionTestCase):
    """Two requests at the same moment, each with its own database connections."""

    databases = BOTH_DATABASES

    @classmethod
    def setUpClass(cls):
        create_road_table()
        super().setUpClass()

    def setUp(self):
        RiyadhRoad.objects.all().delete()
        self.editor = create_user("editor", "editor")
        self.manager = create_user("manager", "manager")

    def tearDown(self):
        RiyadhRoad.objects.all().delete()

    def in_parallel(self, *calls):
        def run(call):
            try:
                return call()
            except RoadEditError as exc:
                return exc.message_key
            finally:
                connections.close_all()

        with ThreadPoolExecutor(len(calls)) as pool:
            return list(pool.map(run, calls))

    def draw(self, geometry, user=None):
        data = {"geometry": geometry, "current_feature_label": "Primary Road", "fields_data": {}}
        return save_road(user or self.manager, data, language="en")

    def test_double_approval_publishes_one_road(self):
        request_id = self.draw(FAR_AWAY, self.editor)["request_id"]
        results = self.in_parallel(*[lambda: approve_request(self.manager, request_id)] * 4)
        self.assertEqual(results.count("request_already_reviewed"), 3)
        self.assertEqual(RiyadhRoad.objects.count(), 1)

    def test_parallel_new_roads_get_their_own_ids(self):
        roads = [line((46.6 + i / 100, 24.6), (46.605 + i / 100, 24.6)) for i in range(6)]
        results = self.in_parallel(*[lambda road=road: self.draw(road) for road in roads])
        self.assertEqual(len({result["remote_road_id"] for result in results}), 6)

    def test_same_road_saved_twice_at_once_is_added_once(self):
        results = self.in_parallel(*[lambda: self.draw(FAR_AWAY)] * 3)
        self.assertEqual(results.count("road_already_on_map"), 2)
        self.assertEqual(RiyadhRoad.objects.count(), 1)

    def test_failed_road_write_undoes_the_approval(self):
        request_id = self.draw(FAR_AWAY, self.editor)["request_id"]
        LineEditRequest.objects.filter(pk=request_id).update(geometry={"type": "LineString"})
        with self.assertRaises(RoadEditError):
            approve_request(self.manager, request_id)
        self.assertEqual(LineEditRequest.objects.get().status, "pending")
        self.assertEqual(line_parts(FAR_AWAY)[0][0], (46.80, 24.80))
