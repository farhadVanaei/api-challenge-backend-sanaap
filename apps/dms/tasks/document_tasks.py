import logging

from apps.dms.exceptions import StorageError
from celery import shared_task
from config.telemetry import set_span_attributes

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3)
def process_uploaded_document(self, document_id: str) -> None:
    """Confirm the stored object and record the result.

    A malware scanner would run here, after the object is confirmed present.
    Keep that work in this task so upload latency does not depend on it.
    Processing status changes are not broadcast; clients refetch the document.
    """
    from apps.dms.services.document_service import DocumentService

    set_span_attributes({"task.name": "process_uploaded_document"})
    service = DocumentService()
    try:
        service.verify_stored_document(document_id)
    except StorageError as exc:
        logger.exception("Post-upload processing failed for %s", document_id)
        if exc.not_found or self.request.retries >= self.max_retries:
            service.mark_processing_failed(document_id, "Storage verification failed.")
            return
        raise self.retry(exc=exc, countdown=min(60, 2**self.request.retries)) from exc
    except Exception:
        logger.exception("Post-upload processing failed for %s", document_id)
        service.mark_processing_failed(document_id, "Processing failed.")


@shared_task(bind=True, max_retries=5)
def delete_stored_object(self, object_key: str) -> None:
    from apps.dms.services.minio_storage import MinioStorage

    set_span_attributes({"task.name": "delete_stored_object"})
    try:
        MinioStorage().delete(object_key)
    except StorageError as exc:
        logger.exception("Stored object deletion failed")
        if self.request.retries >= self.max_retries:
            return
        raise self.retry(exc=exc, countdown=min(60, 2**self.request.retries)) from exc
    except Exception:
        logger.exception("Stored object deletion failed unexpectedly")
        raise
