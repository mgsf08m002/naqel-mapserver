"""Uploaded shapefiles on disk: unpack, list, read and clean up."""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
import zipfile
import zlib
from collections import defaultdict

import fiona

logger = logging.getLogger(__name__)

REQUIRED_EXTENSIONS = frozenset({".shp", ".shx", ".dbf"})
SHAPEFILE_EXTENSIONS = REQUIRED_EXTENSIONS | {".prj", ".cpg"}

UPLOADS_ROOT = os.path.join(tempfile.gettempdir(), "geotrak_layer_uploads")
UPLOAD_MAX_AGE_SECONDS = 24 * 60 * 60
UPLOAD_MAX_BYTES = 500 * 1024 * 1024
_LAYER_NAME_MAX_LENGTH = 80

# DBF language codes that do not name an encoding (0x57 only says "the author's own").
_DBF_UNKNOWN_LANGUAGE = {0x00, 0x57}
_DBF_SAMPLE_BYTES = 8 * 1024 * 1024


class UploadError(Exception):
    """The upload cannot be used. ``message_key`` is the UI string that explains why."""

    def __init__(self, message_key: str):
        super().__init__(message_key)
        self.message_key = message_key


def store_upload(uploaded_files) -> str:
    """Save the shapefile parts, also from inside zip archives, and return their folder."""
    _remove_old_uploads()
    os.makedirs(UPLOADS_ROOT, exist_ok=True)
    folder = tempfile.mkdtemp(dir=UPLOADS_ROOT)
    try:
        _Unpacker(folder).add_all(uploaded_files)
    except BaseException:
        remove_upload(folder)
        raise
    return folder


def remove_upload(folder: str | None) -> None:
    if folder and os.path.dirname(folder) == UPLOADS_ROOT:
        shutil.rmtree(folder, ignore_errors=True)


def _remove_old_uploads() -> None:
    """Uploads that were abandoned before the review step."""
    if not os.path.isdir(UPLOADS_ROOT):
        return
    oldest = time.time() - UPLOAD_MAX_AGE_SECONDS
    for entry in os.scandir(UPLOADS_ROOT):
        try:
            if entry.stat().st_mtime < oldest:
                remove_upload(entry.path)
        except FileNotFoundError:
            pass  # Another request removed it first.


class _Unpacker:
    """Copies shapefile parts into one folder, with lower-case extensions."""

    def __init__(self, folder: str):
        self._folder = folder
        self._bytes_left = UPLOAD_MAX_BYTES
        self._names: dict[tuple[str, str], str] = {}

    def add_all(self, uploaded_files) -> None:
        for uploaded in uploaded_files:
            if uploaded.name.lower().endswith(".zip"):
                self._add_zip(uploaded)
            else:
                self._add(uploaded.name, uploaded, source="")

    def _add_zip(self, uploaded) -> None:
        try:
            with zipfile.ZipFile(uploaded) as archive:
                for member in archive.infolist():
                    if _shapefile_part(member.filename):
                        with archive.open(member) as part:
                            self._add(member.filename, part, source=uploaded.name)
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as exc:
            # Damaged, password-protected, or packed in a way Python cannot read.
            raise UploadError("lu_err_bad_zip") from exc

    def _add(self, path: str, stream, *, source: str) -> None:
        part = _shapefile_part(path)
        if part is None:
            return
        stem, extension = part
        folder_in_source = os.path.dirname(path.replace("\\", "/"))
        name = self._layer_name(f"{source}/{folder_in_source}", stem)
        with open(os.path.join(self._folder, name + extension), "wb") as target:
            while chunk := stream.read(1024 * 1024):
                self._bytes_left -= len(chunk)
                if self._bytes_left < 0:
                    raise UploadError("lu_err_too_large")
                target.write(chunk)

    def _layer_name(self, folder: str, stem: str) -> str:
        """One name per layer; two layers with the same name in different folders stay apart."""
        key = (folder, stem.lower())
        if key not in self._names:
            taken = {name.lower() for name in self._names.values()}
            name, number = stem, 2
            while name.lower() in taken:
                name, number = f"{stem} ({number})", number + 1
            self._names[key] = name
        return self._names[key]


def _shapefile_part(path: str) -> tuple[str, str] | None:
    """(name, extension) when the file belongs to a shapefile."""
    stem, extension = os.path.splitext(os.path.basename(path.replace("\\", "/")))
    extension = extension.lower()
    # "._name" files are macOS metadata inside zip archives.
    if extension not in SHAPEFILE_EXTENSIONS or stem.startswith("._"):
        return None
    return stem.replace("\x00", "")[:_LAYER_NAME_MAX_LENGTH], extension


def list_shapefiles(folder: str) -> list[dict]:
    """The complete shapefiles in the folder. One that cannot be used has an ``error_key``."""
    extensions: dict[str, set[str]] = defaultdict(set)
    for filename in os.listdir(folder):
        stem, extension = os.path.splitext(filename)
        extensions[stem].add(extension)
    return [
        _describe_or_error(folder, name)
        for name, found in sorted(extensions.items())
        if REQUIRED_EXTENSIONS <= found
    ]


def _describe_or_error(folder: str, name: str) -> dict:
    try:
        return describe_shapefile(shapefile_path(folder, name))
    except UploadError as exc:
        return {"name": name, "error_key": exc.message_key}


def shapefile_path(folder: str, name: str) -> str:
    path = os.path.join(folder, f"{name}.shp")
    if os.path.dirname(path) != folder or not os.path.isfile(path):
        raise UploadError("lu_err_shapefile_not_found")
    return path


def describe_shapefile(path: str) -> dict:
    """Name, road count and coordinate system."""
    with open_shapefile(path) as source:
        crs_name, epsg = describe_crs(source.crs)
        return {
            "name": os.path.splitext(os.path.basename(path))[0],
            "count": len(source),
            "crs_name": crs_name,
            "epsg": epsg,
        }


def open_shapefile(path: str):
    """Open a shapefile whose coordinate system is known."""
    try:
        source = fiona.open(path, encoding=_attribute_encoding(path))
    except Exception as exc:
        logger.warning("Unreadable shapefile %s: %s", os.path.basename(path), exc)
        raise UploadError("lu_err_shapefile_unreadable") from exc
    if not source.crs:
        # Without it the coordinates have no meaning, and a guess puts the roads elsewhere.
        source.close()
        raise UploadError("lu_err_no_crs")
    return source


def _attribute_encoding(path: str) -> str | None:
    """Text encoding of the attribute table, or None when the shapefile names it itself.

    Many Arabic shapefiles have no .cpg file. Their text is either UTF-8 or Windows Arabic,
    and Windows Arabic text is almost never valid UTF-8.
    """
    stem = os.path.splitext(path)[0]
    if os.path.isfile(f"{stem}.cpg"):
        return None
    with open(f"{stem}.dbf", "rb") as table:
        header = table.read(32)
        if len(header) < 32 or header[29] not in _DBF_UNKNOWN_LANGUAGE:
            return None
        table.seek(int.from_bytes(header[8:10], "little"))
        sample = table.read(_DBF_SAMPLE_BYTES)
    if sample.isascii():
        return None
    # A few characters can be cut in half where a field was full.
    broken = sample.decode("utf-8", errors="replace").count("\ufffd")
    not_ascii = sum(byte > 0x7F for byte in sample)
    return "UTF-8" if broken < not_ascii * 0.1 else "CP1256"


def describe_crs(crs) -> tuple[str, str | None]:
    """(readable name, EPSG number or None) of a coordinate system."""
    epsg = crs.to_epsg()
    named = re.search(r'(?:PROJCS|GEOGCS|PROJCRS|GEOGCRS)\["([^"]+)"', crs.to_wkt())
    name = named[1].replace("_", " ") if named else f"EPSG:{epsg}"
    return name, str(epsg) if epsg else None
