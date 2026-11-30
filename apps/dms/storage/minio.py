import logging
import re
from datetime import timedelta

import urllib3
from django.conf import settings
from minio import Minio
from minio.error import MinioException, S3Error

from apps.dms.exceptions import StorageError
from apps.dms.storage.base import ObjectStorage
from config.telemetry import set_span_attributes, span

logger = logging.getLogger(__name__)

_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_OBJECT_KEY_RE = re.compile(r"^documents/[0-9a-f]{32}$")
_MISSING = {"NoSuchKey", "NoSuchBucket"}


def _endpoint(value: str) -> str:
    endpoint = value.strip()
    for prefix in ("https://", "http://"):
        if endpoint.startswith(prefix):
            endpoint = endpoint[len(prefix) :]
    return endpoint.rstrip("/")


class MinioStorage(ObjectStorage):
    """Private MinIO bucket. Callers pass server-generated object keys only."""

    def __init__(self) -> None:
        if not settings.MINIO_ACCESS_KEY or not settings.MINIO_SECRET_KEY:
            raise StorageError("Object storage is not configured.")
        if not _BUCKET_RE.fullmatch(settings.MINIO_BUCKET):
            raise StorageError("Object storage is not configured.")
        self.bucket = settings.MINIO_BUCKET
        self._ready = False
        self.client = self._client(settings.MINIO_ENDPOINT, settings.MINIO_SECURE)
        # Sign for the public host. The region is fixed so signing does not
        # connect to that host from inside the application container.
        self.presign_client = self._client(
            settings.MINIO_PUBLIC_ENDPOINT,
            settings.MINIO_PUBLIC_SECURE,
            region=settings.MINIO_REGION,
        )

    def _client(self, endpoint: str, secure: bool, region: str | None = None) -> Minio:
        try:
            return Minio(
                _endpoint(endpoint),
                access_key=settings.MINIO_ACCESS_KEY,
                secret_key=settings.MINIO_SECRET_KEY,
                secure=secure,
                region=region,
            )
        except (MinioException, ValueError) as exc:
            logger.exception("Could not configure the MinIO client")
            raise StorageError("Object storage is not configured.") from exc

    def ensure_bucket(self) -> None:
        if self._ready:
            return
        try:
            if not self.client.bucket_exists(self.bucket):
                self.client.make_bucket(self.bucket)
        except (MinioException, urllib3.exceptions.HTTPError, OSError, TimeoutError) as exc:
            logger.exception("MinIO bucket setup failed")
            raise StorageError("Object storage is unavailable.") from exc
        # Buckets are private by default. Do not add a public read policy.
        self._ready = True

    def upload(self, object_key: str, file_obj, size: int, content_type: str) -> None:
        with span(
            "MinIO.upload_file",
            {"storage.provider": "minio", "document.size_bytes": size, "document.content_type": content_type},
        ):
            self._upload(object_key, file_obj, size, content_type)

    def _upload(self, object_key: str, file_obj, size: int, content_type: str) -> None:
        self._require_key(object_key)
        self.ensure_bucket()
        file_obj.seek(0)
        try:
            self.client.put_object(
                self.bucket,
                object_key,
                file_obj,
                length=size,
                content_type=content_type,
            )
            logger.debug("MinIO upload completed size_bytes=%s content_type=%s", size, content_type)
        except (MinioException, urllib3.exceptions.HTTPError, OSError, TimeoutError) as exc:
            logger.exception("MinIO upload failed")
            raise StorageError("Object storage is unavailable.") from exc

    def delete(self, object_key: str) -> None:
        with span("MinIO.delete_file", {"storage.provider": "minio"}):
            self._delete(object_key)

    def _delete(self, object_key: str) -> None:
        self._require_key(object_key)
        try:
            self.client.remove_object(self.bucket, object_key)
            logger.debug("MinIO delete completed")
        except S3Error as exc:
            if getattr(exc, "code", "") in _MISSING:
                return
            logger.exception("MinIO delete failed")
            raise StorageError("Object storage is unavailable.") from exc
        except (MinioException, urllib3.exceptions.HTTPError, OSError, TimeoutError) as exc:
            logger.exception("MinIO delete failed")
            raise StorageError("Object storage is unavailable.") from exc

    def stat_size(self, object_key: str) -> int:
        with span("MinIO.stat_file", {"storage.provider": "minio"}):
            return self._stat_size(object_key)

    def _stat_size(self, object_key: str) -> int:
        self._require_key(object_key)
        try:
            info = self.client.stat_object(self.bucket, object_key)
        except S3Error as exc:
            if getattr(exc, "code", "") in _MISSING:
                raise StorageError("Stored object was not found.", not_found=True) from exc
            logger.exception("MinIO stat failed")
            raise StorageError("Object storage is unavailable.") from exc
        except (MinioException, urllib3.exceptions.HTTPError, OSError, TimeoutError) as exc:
            logger.exception("MinIO stat failed")
            raise StorageError("Object storage is unavailable.") from exc
        logger.debug("MinIO stat completed size_bytes=%s", info.size)
        return info.size

    def presigned_download_url(self, object_key: str, filename: str) -> str:
        with span("MinIO.presign_download", {"storage.provider": "minio"}):
            return self._presigned_download_url(object_key, filename)

    def _presigned_download_url(self, object_key: str, filename: str) -> str:
        size = self.stat_size(object_key)
        set_span_attributes({"document.size_bytes": size})
        safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
        try:
            url = self.presign_client.presigned_get_object(
                self.bucket,
                object_key,
                expires=timedelta(seconds=settings.PRESIGNED_URL_EXPIRY_SECONDS),
                response_headers={"response-content-disposition": f'attachment; filename="{safe_name}"'},
            )
            logger.debug("MinIO presign completed expires_in=%s", settings.PRESIGNED_URL_EXPIRY_SECONDS)
            return url
        except (MinioException, urllib3.exceptions.HTTPError, OSError, TimeoutError) as exc:
            logger.exception("MinIO presign failed")
            raise StorageError("Object storage is unavailable.") from exc

    def _require_key(self, object_key: str) -> None:
        if not _OBJECT_KEY_RE.fullmatch(object_key or ""):
            raise StorageError("Object storage is unavailable.")
