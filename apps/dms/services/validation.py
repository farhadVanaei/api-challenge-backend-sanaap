import os
from uuid import uuid4

from django.conf import settings

from apps.dms.exceptions import DocumentValidationError

ALLOWED_EXTENSIONS = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

_SIGNATURES = {
    ".pdf": (b"%PDF",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".webp": (b"RIFF",),
    ".doc": (b"\xd0\xcf\x11\xe0",),
    ".xls": (b"\xd0\xcf\x11\xe0",),
    ".ppt": (b"\xd0\xcf\x11\xe0",),
    ".docx": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
    ".pptx": (b"PK\x03\x04",),
}


def build_object_key() -> str:
    return f"documents/{uuid4().hex}"


def sanitized_filename(original: str) -> str:
    name = os.path.basename((original or "").replace("\\", "/"))
    name = name.replace("\x00", "").replace("\r", "").replace("\n", "").replace('"', "").strip()
    if name in {"", ".", ".."}:
        raise DocumentValidationError("Invalid file name.")
    if len(name) > 255:
        raise DocumentValidationError("File name is too long.")
    return name


def resolved_content_type(filename: str, declared: str | None) -> str:
    extension = os.path.splitext(filename)[1].lower()
    expected = ALLOWED_EXTENSIONS.get(extension)
    if expected is None:
        raise DocumentValidationError("File type is not allowed.")
    normalized = (declared or "").split(";", 1)[0].strip().lower()
    if normalized in {"", "application/octet-stream"}:
        return expected
    if normalized != expected:
        raise DocumentValidationError("File content type does not match its extension.")
    return expected


def measured_size(uploaded_file) -> int:
    size = getattr(uploaded_file, "size", None)
    if size is not None:
        return int(size)
    position = uploaded_file.tell()
    uploaded_file.seek(0, os.SEEK_END)
    size = uploaded_file.tell()
    uploaded_file.seek(position)
    return int(size)


def ensure_allowed_size(size: int) -> None:
    if size <= 0:
        raise DocumentValidationError("File is empty.")
    if size > settings.MAX_UPLOAD_BYTES:
        raise DocumentValidationError("File exceeds the maximum allowed size.")


def ensure_content_matches_type(uploaded_file, extension: str) -> None:
    uploaded_file.seek(0)
    header = uploaded_file.read(64)
    uploaded_file.seek(0)
    if extension in {".txt", ".csv"}:
        if b"\x00" in header:
            raise DocumentValidationError("File content does not match its extension.")
        return
    prefixes = _SIGNATURES.get(extension, ())
    if prefixes and not any(header.startswith(prefix) for prefix in prefixes):
        raise DocumentValidationError("File content does not match its extension.")
    if extension == ".webp" and (len(header) < 12 or header[8:12] != b"WEBP"):
        raise DocumentValidationError("File content does not match its extension.")


def validate_upload(uploaded_file) -> tuple[str, str, int]:
    filename = sanitized_filename(getattr(uploaded_file, "name", ""))
    content_type = resolved_content_type(filename, getattr(uploaded_file, "content_type", ""))
    size = measured_size(uploaded_file)
    ensure_allowed_size(size)
    ensure_content_matches_type(uploaded_file, os.path.splitext(filename)[1].lower())
    return filename, content_type, size
