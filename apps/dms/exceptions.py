from rest_framework import status

from apps.exceptions import APIError, http_status


@http_status(status.HTTP_404_NOT_FOUND)
class DocumentNotFound(APIError):
    """No document exists for the requested id."""

    default_detail = "Document not found."


@http_status(status.HTTP_400_BAD_REQUEST)
class DocumentValidationError(APIError):
    """The uploaded file or the submitted fields were rejected."""

    default_detail = "The document was rejected."
    expose_message = True


@http_status(status.HTTP_500_INTERNAL_SERVER_ERROR)
class DocumentPersistenceError(APIError):
    """Metadata could not be saved. Any newly stored object is discarded."""

    default_detail = "The document could not be saved."


@http_status(status.HTTP_503_SERVICE_UNAVAILABLE)
class StorageError(APIError):
    """Object storage failed or the stored object is missing."""

    default_detail = "Object storage is unavailable."

    def __init__(self, message: str = "Object storage is unavailable.", *, not_found: bool = False):
        self.not_found = not_found
        if not_found:
            super().__init__(message, status_code=status.HTTP_404_NOT_FOUND)
            self.default_detail = "Document file is unavailable."
            return
        super().__init__(message)
