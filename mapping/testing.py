"""Base for tests that read and write real roads in the test copy of the road network."""

from __future__ import annotations

import json

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TestCase
from django.urls import reverse

from system_admin.models import UserProfile

from .models import RiyadhRoad
from .road_geometry import network_geometry
from .road_network import ROADS_DB

BOTH_DATABASES = {"default", ROADS_DB}


def create_road_table() -> None:
    """geo_infra owns the real table, so migrations do not create it in the test database."""
    connection = connections[ROADS_DB]
    if RiyadhRoad._meta.db_table in connection.introspection.table_names():
        return
    with connection.schema_editor() as editor:
        editor.create_model(RiyadhRoad)
        editor.execute("CREATE UNIQUE INDEX riyadh_roads_id_key ON riyadh_roads (id)")


def line(*points) -> dict:
    return {"type": "LineString", "coordinates": [list(point) for point in points]}


def add_test_road(road_id: int, geometry: dict, **columns) -> RiyadhRoad:
    values = {"fclass": "residential", "name": "", "gid": road_id, **columns}
    return RiyadhRoad.objects.create(id=road_id, geom=network_geometry(geometry), **values)


def create_user(username: str, role: str):
    user = get_user_model().objects.create_user(username, f"{username}@example.com", "testpass123")
    UserProfile.objects.create(
        user=user,
        role=role,
        can_access_layer_uploader=True,
        can_access_my_edits=True,
        password_setup_completed=True,
    )
    return user


class RoadNetworkTestCase(TestCase):
    databases = BOTH_DATABASES

    @classmethod
    def setUpClass(cls):
        create_road_table()
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.editor = create_user("editor", "editor")
        cls.manager = create_user("manager", "manager")

    def post(self, user, url_name: str, data=None, *args):
        self.client.force_login(user)
        return self.client.post(
            reverse(url_name, args=args), json.dumps(data or {}), content_type="application/json"
        )

    def get(self, user, url_name: str, *args, **params):
        self.client.force_login(user)
        return self.client.get(reverse(url_name, args=args), params)

    def open_road(self, user, road_id: int) -> dict:
        response = self.get(user, "mapping:get_riyadh_road_details", road_id)
        self.assertEqual(response.status_code, 200)
        return response.json()["road"]

    def save_road(self, user, road: dict, **changes):
        """Save an opened road the way the editor does; ``name`` stands for the label field."""
        fields = {"name": changes.pop("name", road["fields_data"]["name"])}
        return self.post(
            user,
            "mapping:save_line_edit",
            {**road, "closure_changed": False, **changes, "fields_data": fields},
        )

    def draw_road(self, user, geometry: dict, label="Primary Road", **changes):
        return self.post(
            user,
            "mapping:save_line_edit",
            {
                "geometry": geometry,
                "current_feature_label": label,
                "fields_data": {"name": ""},
                "road_closure": 0,
                "is_riyadh_road": False,
                **changes,
            },
        )
