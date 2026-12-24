from typing import Optional


class RiyadhRoadsRouter:
    def db_for_read(self, model, **hints) -> Optional[str]:
        if model._meta.app_label == "mapping" and model.__name__ == "RiyadhRoad":
            return "riyadh_roads"
        return None

    def db_for_write(self, model, **hints) -> Optional[str]:
        if model._meta.app_label == "mapping" and model.__name__ == "RiyadhRoad":
            return "riyadh_roads"
        return None

    def allow_relation(self, obj1, obj2, **hints) -> Optional[bool]:
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints) -> Optional[bool]:
        # geo_infra owns the road database, so no migration of this app may touch it.
        return False if db == "riyadh_roads" else None
