from django.conf import settings

from apps.dms.exceptions import StorageError
from apps.dms.storage.base import ObjectStorage
from apps.dms.storage.minio import MinioStorage

_PROVIDERS: dict[str, type[ObjectStorage]] = {
    "minio": MinioStorage,
}


def get_object_storage() -> ObjectStorage:
    """Build the object storage selected by OBJECT_STORAGE."""
    provider = _PROVIDERS.get(settings.OBJECT_STORAGE)
    if provider is None:
        raise StorageError("Object storage is not configured.")
    return provider()
