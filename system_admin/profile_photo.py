"""Profile photos: every upload is decoded and saved again as a small JPEG we created."""

from __future__ import annotations

import mimetypes
import uuid
import warnings
from io import BytesIO

from django.core.files.base import ContentFile
from django.http import FileResponse, Http404, JsonResponse
from django.views.decorators.http import require_GET, require_POST
from PIL import Image, ImageOps

from auth.access import portal_api, portal_page
from config.api_errors import json_api_error
from config.ui_strings import t

from .models import UserProfile

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000
PHOTO_SIZE = (400, 400)
UPLOAD_FORMATS = ("JPEG", "PNG", "WEBP")
SERVED_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")


def _reencoded_photo(upload) -> ContentFile | None:
    """A clean JPEG, or None when the upload is not an acceptable image."""
    if upload is None or upload.size > MAX_UPLOAD_BYTES:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(upload, formats=UPLOAD_FORMATS)
        if image.width * image.height > MAX_PIXELS:
            return None
        image = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), PHOTO_SIZE)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None
    output = BytesIO()
    image.save(output, "JPEG", quality=90)
    return ContentFile(output.getvalue(), name=f"{uuid.uuid4().hex}.jpg")


def _replace_photo(user, photo: ContentFile | None) -> UserProfile:
    profile, _ = UserProfile.objects.get_or_create(user=user)
    previous = profile.profile_image.name
    profile.profile_image = photo
    profile.save(update_fields=["profile_image", "updated_at"])
    if previous:
        profile.profile_image.storage.delete(previous)
    return profile


@portal_api()
@require_POST
def upload_profile_image(request):
    photo = _reencoded_photo(request.FILES.get("profile_image"))
    if photo is None:
        return json_api_error(request, status=400, message_key="acct_photo_invalid")
    profile = _replace_photo(request.user, photo)
    return JsonResponse(
        {
            "success": True,
            "message": t(request.ui_language, "toast_photo_updated"),
            "image_url": profile.profile_image.url,
        }
    )


@portal_api()
@require_POST
def remove_profile_image(request):
    _replace_photo(request.user, None)
    return JsonResponse({"success": True, "message": t(request.ui_language, "toast_photo_removed")})


@portal_page()
@require_GET
def profile_photo(request, name):
    """Serve a photo in every environment. Signed-in colleagues only."""
    profile = UserProfile.objects.filter(profile_image=f"profile_images/{name}").first()
    content_type = mimetypes.guess_type(name)[0]
    if profile is None or content_type not in SERVED_TYPES:
        raise Http404
    try:
        photo = profile.profile_image.open("rb")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(photo, content_type=content_type)
    response["Cache-Control"] = "private, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response
