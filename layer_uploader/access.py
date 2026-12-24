"""Access to the layer upload pages and to one uploaded layer."""

from __future__ import annotations

from functools import wraps

from django.http import JsonResponse
from django.shortcuts import get_object_or_404

from auth.access import SYSTEM_ADMIN, portal_api, portal_namespace, portal_page
from config.api_errors import client_message

from .models import Layer

uploader_page = portal_page(permission="layer_uploader")
uploader_api = portal_api(permission="layer_uploader")


def visible_layer_or_404(user, layer_id: int) -> Layer:
    """The user's own layer. System administrators can open every layer."""
    layers = Layer.objects.all()
    if portal_namespace(user) != SYSTEM_ADMIN:
        layers = layers.filter(uploaded_by=user)
    return get_object_or_404(layers, pk=layer_id)


def draft_layer_api(view):
    """Guard a review endpoint and pass it the layer, which must not be submitted yet."""

    @uploader_api
    @wraps(view)
    def wrapped(request, layer_id, **kwargs):
        layer = visible_layer_or_404(request.user, layer_id)
        if layer.status != Layer.Status.DRAFT:
            detail = client_message(request, "lu_err_already_submitted")
            return JsonResponse({"detail": detail}, status=400)
        return view(request, layer, **kwargs)

    return wrapped
