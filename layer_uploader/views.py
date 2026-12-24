from urllib.parse import urlencode

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from auth.access import home_url
from config.api_errors import client_message, json_detail_error
from config.http import json_object
from mapping.road_edits import RoadEditError

from .access import draft_layer_api, uploader_page, visible_layer_or_404
from .api import (
    feature_detail_dict,
    features_geojson,
    parse_bbox_param,
    parse_list_all_param,
    parse_status_filter,
    parse_table_pagination,
    table_payload,
)
from .constants import TABLE_PAGE_SIZE_DEFAULT
from .models import Feature, Layer
from .presentation import (
    localize_detected_shapefiles,
    review_page_context,
    skipped_summary,
    upload_flow_context,
    upload_page_context,
)
from .services import (
    apply_uploader_review_action,
    create_draft_layer,
    map_preview_statuses_uploader,
    submit_layer,
)
from .shapefile_io import (
    UploadError,
    describe_shapefile,
    list_shapefiles,
    remove_upload,
    shapefile_path,
    store_upload,
)

_DOMAIN_MESSAGE_KEYS = {
    "This layer has already been submitted.": "lu_err_already_submitted",
    "Approve at least one road before submitting.": "toast_approve_one_road",
    "feature_ids required": "lu_err_feature_ids_required",
    "Unknown action": "lu_err_unknown_action",
    "Invalid feature_id": "lu_err_invalid_feature",
    "Invalid feature_ids": "lu_err_invalid_feature",
    "Feature not found": "lu_err_feature_not_found",
    "Only approved or rejected features can be reset": "lu_err_reset_status",
    "This row cannot be updated": "lu_err_row_locked",
}


def _domain_detail(request, exc: Exception) -> str:
    return client_message(request, _DOMAIN_MESSAGE_KEYS.get(str(exc), "generic_error"))


def _parse_feature_id(body) -> int | None:
    raw = body.get("feature_id")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _parse_feature_ids(body) -> list[int] | None:
    raw = body.get("feature_ids")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("Invalid feature_ids")
    if not raw:
        raise ValueError("feature_ids required")
    ids: list[int] = []
    for item in raw:
        try:
            ids.append(int(item))
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid feature_ids") from exc
    return ids


def _action_error_response(request, exc: Exception) -> JsonResponse:
    """Curated domain errors stay visible; unexpected failures stay opaque."""
    if isinstance(exc, LookupError):
        return JsonResponse({"detail": _domain_detail(request, exc)}, status=404)
    if isinstance(exc, ValueError):
        return JsonResponse({"detail": _domain_detail(request, exc)}, status=400)
    return json_detail_error(
        request,
        exc=exc,
        status=500,
        message_key="generic_error",
    )


def _review_features_qs(layer: Layer):
    return Feature.objects.filter(
        layer=layer, status__in=map_preview_statuses_uploader()
    ).order_by("pk")


def _upload_page(request, **extra):
    return render(request, "layer_uploader/upload.html", upload_page_context(request, **extra))


def _forget_upload(request) -> None:
    """Delete the files of this session's upload."""
    remove_upload(request.session.pop("temp_dir", None))
    request.session.pop("selected", None)


@uploader_page
def upload_view(request):
    if request.method != "POST":
        return _upload_page(request)
    if "selected" in request.POST:
        request.session["selected"] = request.POST["selected"]
        return redirect("validate")

    _forget_upload(request)
    try:
        folder = store_upload(request.FILES.getlist("files"))
    except UploadError as exc:
        return _upload_page(request, error=client_message(request, exc.message_key))
    request.session["temp_dir"] = folder

    shapefiles = list_shapefiles(folder)
    usable = [shapefile for shapefile in shapefiles if "error_key" not in shapefile]
    if not usable:
        _forget_upload(request)
        error_key = shapefiles[0]["error_key"] if shapefiles else "lu_err_no_shapefile"
        return _upload_page(request, error=client_message(request, error_key))
    if len(shapefiles) == 1:
        request.session["selected"] = usable[0]["name"]
        return redirect("validate")
    return _upload_page(request, shapefiles=localize_detected_shapefiles(request, shapefiles))


@uploader_page
def validate_view(request):
    folder, selected = request.session.get("temp_dir"), request.session.get("selected")
    if not folder or not selected:
        return _upload_page(request, error=client_message(request, "lu_err_session_expired"))
    try:
        path = shapefile_path(folder, selected)
        if request.method == "POST":
            layer = create_draft_layer(request.user, path)
            _forget_upload(request)
            if layer.pk:
                return redirect("layer_review", layer_id=layer.pk)
            return _upload_page(
                request,
                error=client_message(request, "lu_err_nothing_new"),
                skipped=skipped_summary(request, layer),
            )
        details = describe_shapefile(path)
    except UploadError as exc:
        return _upload_page(request, error=client_message(request, exc.message_key))
    details["epsg"] = details["epsg"] or client_message(request, "lu_epsg_not_defined")
    return render(request, "layer_uploader/validate.html", upload_flow_context(request, **details))


@uploader_page
def success_view(request):
    def count(name: str) -> int:
        value = request.GET.get(name, "")
        return int(value) if value.isdecimal() and len(value) < 10 else 0

    return render(
        request,
        "layer_uploader/success.html",
        upload_flow_context(
            request,
            map_url=home_url(request.user),
            published=count("published"),
            already_on_map=count("already_on_map"),
            submitted=count("submitted"),
        ),
    )


@uploader_page
@require_http_methods(["POST"])
def discard_layer_view(request, layer_id):
    """Delete an unfinished upload. Submitted layers stay."""
    layer = visible_layer_or_404(request.user, layer_id)
    deleted, _ = Layer.objects.filter(pk=layer.pk, status=Layer.Status.DRAFT).delete()
    key = "lu_draft_discarded" if deleted else "lu_err_already_submitted"
    messages.info(request, client_message(request, key))
    return redirect("upload")


@uploader_page
def review_view(request, layer_id):
    layer = visible_layer_or_404(request.user, layer_id)
    if layer.status != Layer.Status.DRAFT:
        messages.info(request, client_message(request, "lu_err_already_submitted"))
        return redirect("upload")
    return render(
        request,
        "layer_uploader/review.html",
        review_page_context(request, layer),
    )


@draft_layer_api
@require_http_methods(["GET"])
def review_geojson_view(request, layer):
    bbox = parse_bbox_param(request.GET.get("bbox"))
    payload = features_geojson(
        layer.pk,
        map_preview_statuses_uploader(),
        bbox=bbox,
    )
    return JsonResponse(payload)


@draft_layer_api
@require_http_methods(["GET"])
def review_table_json_view(request, layer):
    list_all = parse_list_all_param(request.GET.get("list"))
    page, page_size = parse_table_pagination(
        request.GET.get("page"),
        request.GET.get("page_size"),
        default_page_size=TABLE_PAGE_SIZE_DEFAULT,
    )
    status_filter = parse_status_filter(
        request.GET.get("status"),
        map_preview_statuses_uploader(),
    )
    try:
        payload = table_payload(
            layer,
            _review_features_qs(layer),
            page=page,
            page_size=page_size,
            status_filter=status_filter,
            list_all=list_all,
        )
    except ValueError as exc:
        return JsonResponse({"detail": _domain_detail(request, exc)}, status=400)
    return JsonResponse(payload)


@draft_layer_api
@require_http_methods(["GET"])
def review_feature_json_view(request, layer, feature_id):
    feature = get_object_or_404(
        Feature,
        pk=feature_id,
        layer=layer,
        status__in=map_preview_statuses_uploader(),
    )
    return JsonResponse(feature_detail_dict(feature))


@draft_layer_api
@require_http_methods(["POST"])
def review_action_view(request, layer):
    body = json_object(request)
    if body is None:
        return json_detail_error(
            request,
            status=400,
            message_key="invalid_server_response",
            log=False,
        )

    try:
        payload = apply_uploader_review_action(
            layer,
            body.get("action"),
            feature_id=_parse_feature_id(body),
            feature_ids=_parse_feature_ids(body),
        )
    except Exception as exc:
        return _action_error_response(request, exc)

    return JsonResponse(payload)


@draft_layer_api
@require_http_methods(["POST"])
def submit_layer_view(request, layer):
    try:
        result = submit_layer(layer, request.user)
    except ValueError as exc:
        return JsonResponse({"detail": _domain_detail(request, exc)}, status=400)
    except RoadEditError as exc:
        return json_detail_error(
            request, status=exc.status, message_key=exc.message_key, log=False
        )
    except Exception as exc:
        return json_detail_error(request, exc=exc, message_key="toast_couldnt_submit")
    counts = {
        "published": result.published,
        "already_on_map": result.already_on_map,
        "submitted": result.submitted,
    }
    return JsonResponse(
        {
            "ok": True,
            "tiles_version": result.tiles_version,
            "redirect_url": f"{reverse('success')}?{urlencode(counts)}",
        }
    )
