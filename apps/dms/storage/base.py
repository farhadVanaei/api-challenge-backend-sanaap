from abc import ABC, abstractmethod


class ObjectStorage(ABC):
    """Private object storage for document bytes."""

    @abstractmethod
    def ensure_bucket(self) -> None:
        """Create the private bucket when it does not exist."""

    @abstractmethod
    def upload(self, object_key: str, file_obj, size: int, content_type: str) -> None:
        """Store the file bytes at a server-generated object key."""

    @abstractmethod
    def delete(self, object_key: str) -> None:
        """Remove the object. A missing object is not an error."""

    @abstractmethod
    def stat_size(self, object_key: str) -> int:
        """Return the stored object size in bytes."""

    @abstractmethod
    def presigned_download_url(self, object_key: str, filename: str) -> str:
        """Return a temporary URL for downloading the object."""
