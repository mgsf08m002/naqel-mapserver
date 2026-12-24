"""Layer upload: create a draft, review its roads, then submit or publish it."""

from __future__ import annotations

import json
from dataclasses import dataclass

from django.contrib.auth.models import AbstractBaseUser
from django.contrib.gis.geos import GEOSGeometry
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from auth.access import can_review_edits
from mapping.models import LineEditRequest
from mapping.riyadh_network import publish_riyadh_tiles_version
from mapping.road_edits import lock_new_roads, publish_new_road
from mapping.road_network import roads_not_on_network, roads_transaction

from .constants import BULK_CREATE_BATCH_SIZE
from .map_review import feature_geometry, layer_upload_request
from .models import Feature, Layer
from .road_staging import new_roads_in_shapefile
from .shapefile_io import describe_shapefile


@dataclass(frozen=True)
class LayerSubmitResult:
    """Outcome of a submit: sent to the review queue, or published at once."""

    submitted: int = 0
    published: int = 0
    already_on_map: int = 0
    tiles_version: int | None = None


def create_draft_layer(user: AbstractBaseUser, path: str) -> Layer:
    """Compare a shapefile with the road network and stage its new roads for review.

    When nothing in the file is new, the returned layer only carries the counts and is not saved.
    """
    details = describe_shapefile(path)
    roads, skipped = new_roads_in_shapefile(path)
    layer = Layer(
        name=details["name"],
        uploaded_by=user,
        srid=details["epsg"] and int(details["epsg"]),
        total_features=details["count"],
        new_features=len(roads),
        skipped=skipped,
    )
    if not roads:
        return layer
    with transaction.atomic():
        layer.save()
        Feature.objects.bulk_create(
            (
                Feature(
                    layer=layer,
                    geom=GEOSGeometry(json.dumps(road["geometry"]), srid=4326),
                    properties=road["properties"],
                    uploaded_by=user,
                )
                for road in roads
            ),
            batch_size=BULK_CREATE_BATCH_SIZE,
        )
    return layer


def submit_layer(layer: Layer, submitter: AbstractBaseUser) -> LayerSubmitResult:
    """Finish the uploader's review.

    An editor's approved roads go to the review queue. A reviewer's roads are published at
    once: either all of them, or none when something fails.
    """
    with roads_transaction():
        # The row lock makes a second click wait and then find a layer that is not a draft.
        layer = Layer.objects.select_for_update().get(pk=layer.pk)
        if layer.status != Layer.Status.DRAFT:
            raise ValueError("This layer has already been submitted.")
        approved = list(layer.features.filter(status=Feature.Status.NOMINATED).order_by("pk"))
        if not approved:
            raise ValueError("Approve at least one road before submitting.")

        layer.submitted_at = timezone.now()
        if can_review_edits(submitter):
            return _publish(layer, approved, submitter)
        return _send_for_review(layer, approved)


def _send_for_review(layer: Layer, approved: list[Feature]) -> LayerSubmitResult:
    requests = [layer_upload_request(layer, feature) for feature in approved]
    LineEditRequest.objects.bulk_create(requests, batch_size=BULK_CREATE_BATCH_SIZE)
    layer.features.exclude(status=Feature.Status.NOMINATED).delete()
    layer.features.update(status=Feature.Status.AWAITING_MANAGER)
    layer.status = Layer.Status.SUBMITTED
    layer.save(update_fields=["status", "submitted_at"])
    return LayerSubmitResult(submitted=len(approved))


def _publish(
    layer: Layer, approved: list[Feature], reviewer: AbstractBaseUser
) -> LayerSubmitResult:
    lock_new_roads()
    # Someone may have added the same road since the file was compared with the network.
    new = roads_not_on_network([feature_geometry(feature) for feature in approved])
    for index in new:
        publish_new_road(layer_upload_request(layer, approved[index]), reviewer)
    layer.features.all().delete()
    layer.status = Layer.Status.COMPLETED
    layer.completed_at = timezone.now()
    layer.save(update_fields=["status", "submitted_at", "completed_at"])
    return LayerSubmitResult(
        published=len(new),
        already_on_map=len(approved) - len(new),
        tiles_version=publish_riyadh_tiles_version() if new else None,
    )


def feature_counts_for_layer(layer: Layer) -> dict[str, int]:
    counts = {
        "total": int(layer.total_features or 0),
        Feature.Status.STAGED: 0,
        Feature.Status.NOMINATED: 0,
        Feature.Status.REJECTED_UPLOAD: 0,
    }
    for row in layer.features.values("status").annotate(c=Count("pk")):
        if row["status"] in counts:
            counts[row["status"]] = row["c"]
    return counts


def map_preview_statuses_uploader() -> list[str]:
    """Statuses shown on the review map and feature table."""
    return [
        Feature.Status.STAGED,
        Feature.Status.NOMINATED,
        Feature.Status.REJECTED_UPLOAD,
    ]


def apply_uploader_review_action(
    layer: Layer,
    action: str,
    *,
    feature_id: int | None = None,
    feature_ids: list[int] | None = None,
) -> dict:
    """API actions: nominate/reject/reset (single), bulk all, or bulk selected."""
    if action == "nominate_all":
        updated = layer.features.filter(status=Feature.Status.STAGED).update(
            status=Feature.Status.NOMINATED
        )
        return {"ok": True, "updated": updated}

    if action == "reject_all":
        updated = layer.features.filter(status=Feature.Status.STAGED).update(
            status=Feature.Status.REJECTED_UPLOAD
        )
        return {"ok": True, "updated": updated}

    if action == "nominate_selected":
        if not feature_ids:
            raise ValueError("feature_ids required")
        updated = layer.features.filter(
            pk__in=feature_ids,
            status=Feature.Status.STAGED,
        ).update(status=Feature.Status.NOMINATED)
        return {"ok": True, "updated": updated}

    if action == "reject_selected":
        if not feature_ids:
            raise ValueError("feature_ids required")
        updated = layer.features.filter(
            pk__in=feature_ids,
            status=Feature.Status.STAGED,
        ).update(status=Feature.Status.REJECTED_UPLOAD)
        return {"ok": True, "updated": updated}

    if action not in ("nominate", "reject", "reset"):
        raise ValueError("Unknown action")

    if feature_id is None:
        raise ValueError("Invalid feature_id")

    feature = Feature.objects.filter(pk=feature_id, layer=layer).first()
    if not feature:
        raise LookupError("Feature not found")

    if action == "reset":
        if feature.status not in (
            Feature.Status.NOMINATED,
            Feature.Status.REJECTED_UPLOAD,
        ):
            raise ValueError("Only approved or rejected features can be reset")
        feature.status = Feature.Status.STAGED
        feature.save(update_fields=["status"])
        return {"ok": True}

    if feature.status != Feature.Status.STAGED:
        raise ValueError("This row cannot be updated")

    feature.status = (
        Feature.Status.NOMINATED
        if action == "nominate"
        else Feature.Status.REJECTED_UPLOAD
    )
    feature.save(update_fields=["status"])
    return {"ok": True}
