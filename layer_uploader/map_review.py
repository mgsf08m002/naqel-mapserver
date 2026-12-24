"""Uploaded roads in the manager's review queue."""

from __future__ import annotations

import json
from typing import Any

from django.utils import timezone

from mapping.approval_categories import EDIT_TYPE_LAYER_UPLOAD, UPLOAD_SHAPEFILE_FIELD_KEY
from mapping.models import LineEditRequest
from mapping.riyadh_fclass import feature_label_from_riyadh_fclass

from .models import Feature, Layer
from .shapefile_properties import road_fields_from_properties


def feature_geometry(feature: Feature) -> dict[str, Any]:
    return json.loads(feature.geom.geojson)


def layer_upload_request(layer: Layer, feature: Feature) -> LineEditRequest:
    """The review request, or the record of a published road, for one uploaded road."""
    fields = road_fields_from_properties(feature.properties)
    return LineEditRequest(
        requester=layer.uploaded_by,
        edit_type=EDIT_TYPE_LAYER_UPLOAD,
        request_category="layer_upload",
        geometry=feature_geometry(feature),
        current_feature_label=feature_label_from_riyadh_fclass(fields["fclass"]),
        fields_data={**fields, UPLOAD_SHAPEFILE_FIELD_KEY: layer.name, "layer_id": layer.pk},
        layer_upload_feature_id=feature.pk,
    )


def close_upload_feature(request: LineEditRequest) -> None:
    """Remove the uploaded road once it is reviewed; the layer is done when none is left."""
    feature = (
        Feature.objects.select_related("layer").filter(pk=request.layer_upload_feature_id).first()
    )
    if feature is not None:
        feature.delete()
        _complete_when_empty(feature.layer)


def _complete_when_empty(layer: Layer) -> None:
    if layer.status == Layer.Status.SUBMITTED and not layer.features.exists():
        layer.status = Layer.Status.COMPLETED
        layer.completed_at = timezone.now()
        layer.save(update_fields=["status", "completed_at"])
