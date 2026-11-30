import logging

from django.conf import settings
from django.db import transaction

from apps.dms.exceptions import DocumentNotFound, DocumentPersistenceError, DocumentValidationError, StorageError
from apps.dms.models.audit import AuditLog
from apps.dms.models.document import Document
from apps.dms.notifications import notify_document_change
from apps.dms.repositories.audit_repository import AuditRepository
from apps.dms.repositories.document_repository import DocumentRepository
from apps.dms.services.minio_storage import MinioStorage
from apps.dms.services.validation import build_object_key, validate_upload
from config.telemetry import set_span_attributes, traced

logger = logging.getLogger(__name__)

_VISIBLE_CHANGES = ("title", "description", "original_filename", "content_type", "file_size")


class DocumentService:
    def __init__(self, repository=None, storage=None, audit_repository=None):
        self.repository = repository or DocumentRepository()
        self.audits = audit_repository or AuditRepository()
        self._storage = storage

    @property
    def storage(self):
        if self._storage is None:
            self._storage = MinioStorage()
        return self._storage

    def list_documents(self):
        logger.debug("Listing documents")
        return self.repository.all()

    def list_audit_logs(self):
        logger.debug("Listing audit logs")
        return self.audits.all()

    @traced("DocumentService.get_document", {"document.operation": "retrieve"})
    def get_document(self, document_id) -> Document:
        document = self.repository.get_by_id(document_id)
        if document is None:
            logger.warning("Document %s was not found", document_id)
            raise DocumentNotFound
        logger.debug("Retrieved document %s", document.id)
        return document

    @traced("DocumentService.upload_document", {"document.operation": "upload"})
    def upload(self, *, user, title: str, description: str, uploaded_file) -> Document:
        cleaned_title = self._clean_title(title)
        filename, content_type, size = validate_upload(uploaded_file)
        set_span_attributes({"document.content_type": content_type, "document.size_bytes": size})
        logger.debug(
            "Uploading document user=%s content_type=%s size_bytes=%s",
            user.username,
            content_type,
            size,
        )
        object_key = build_object_key()
        self.storage.upload(object_key, uploaded_file, size, content_type)
        try:
            with transaction.atomic():
                document = self.repository.create(
                    title=cleaned_title,
                    description=description or "",
                    original_filename=filename,
                    object_key=object_key,
                    content_type=content_type,
                    file_size=size,
                    uploaded_by=user,
                    processing_status=Document.ProcessingStatus.PENDING,
                )
                self.audits.record(
                    action=AuditLog.Action.UPLOADED,
                    user=user,
                    document_id=document.id,
                    metadata=self._metadata(document),
                )
                document_id = str(document.id)
                transaction.on_commit(lambda document_id=document_id: self._after_create(document_id))
        except Exception as exc:
            logger.exception("Saving uploaded document failed")
            self._delete_stored(object_key)
            self._reraise_persistence(exc)
        logger.info("Uploaded document %s user=%s", document.id, user.username)
        return document

    @traced("DocumentService.update_document", {"document.operation": "update"})
    def update(self, document_id, user, *, title=None, description=None, uploaded_file=None) -> Document:
        document = self.get_document(document_id)
        fields = {}
        if title is not None:
            fields["title"] = self._clean_title(title)
        if description is not None:
            fields["description"] = description
        new_key = None
        old_key = document.object_key
        if uploaded_file is not None:
            filename, content_type, size = validate_upload(uploaded_file)
            new_key = build_object_key()
            self.storage.upload(new_key, uploaded_file, size, content_type)
            set_span_attributes({"document.content_type": content_type, "document.size_bytes": size})
            fields.update(
                original_filename=filename,
                content_type=content_type,
                file_size=size,
                object_key=new_key,
                processing_status=Document.ProcessingStatus.PENDING,
                processing_error="",
            )
        if not fields:
            logger.warning("Update rejected for document %s: no fields", document_id)
            raise DocumentValidationError("No fields to update.")
        logger.debug("Updating document %s user=%s fields=%s", document.id, user.username, ",".join(fields))
        changed = [name for name in _VISIBLE_CHANGES if name in fields]
        try:
            with transaction.atomic():
                document = self.repository.update(document, **fields)
                self.audits.record(
                    action=AuditLog.Action.UPDATED,
                    user=user,
                    document_id=document.id,
                    metadata={**self._metadata(document), "changed_fields": changed},
                )
                document_id = str(document.id)
                transaction.on_commit(lambda document_id=document_id: self._notify("document.updated", document_id))
                if new_key is not None:
                    transaction.on_commit(lambda key=old_key: self._delete_stored(key))
                    transaction.on_commit(lambda document_id=document_id: self._enqueue_processing(document_id))
        except Exception as exc:
            logger.exception("Updating document failed")
            if new_key is not None:
                self._delete_stored(new_key)
            self._reraise_persistence(exc)
        logger.info("Updated document %s user=%s", document.id, user.username)
        return document

    @traced("DocumentService.delete_document", {"document.operation": "delete"})
    def delete(self, document_id, user) -> None:
        document = self.get_document(document_id)
        logger.debug("Deleting document %s user=%s", document.id, user.username)
        object_key = document.object_key
        metadata = self._metadata(document)
        with transaction.atomic():
            self.audits.record(
                action=AuditLog.Action.DELETED,
                user=user,
                document_id=document.id,
                metadata=metadata,
            )
            self.repository.delete(document)
            transaction.on_commit(lambda key=object_key: self._delete_stored(key))
        logger.info("Deleted document %s user=%s", document.id, user.username)

    @traced("DocumentService.download_document", {"document.operation": "download"})
    def download(self, document_id, user) -> dict:
        document = self.get_document(document_id)
        set_span_attributes({"document.content_type": document.content_type, "document.size_bytes": document.file_size})
        url = self.storage.presigned_download_url(document.object_key, document.original_filename)
        self.audits.record(
            action=AuditLog.Action.DOWNLOADED,
            user=user,
            document_id=document.id,
            metadata={
                "original_filename": document.original_filename,
                "content_type": document.content_type,
            },
        )
        logger.info(
            "Prepared download for document %s user=%s expires_in=%s",
            document.id,
            user.username,
            settings.PRESIGNED_URL_EXPIRY_SECONDS,
        )
        return {
            "document_id": str(document.id),
            "filename": document.original_filename,
            "url": url,
            "expires_in": settings.PRESIGNED_URL_EXPIRY_SECONDS,
        }

    @traced(
        "DocumentService.verify_stored_document",
        {"document.operation": "process", "task.name": "process_uploaded_document"},
    )
    def verify_stored_document(self, document_id: str) -> None:
        document = self.repository.get_by_id(document_id)
        if document is None:
            logger.warning("Document %s disappeared before processing", document_id)
            return
        size = self.storage.stat_size(document.object_key)
        if size != document.file_size:
            logger.error("Stored size mismatch for document %s", document_id)
            self.mark_processing_failed(document_id, "Stored file size does not match.")
            return
        logger.info("Verified stored document %s size_bytes=%s", document.id, size)
        self.repository.update(
            document,
            processing_status=Document.ProcessingStatus.PROCESSED,
            processing_error="",
        )

    def mark_processing_failed(self, document_id: str, message: str) -> None:
        document = self.repository.get_by_id(document_id)
        if document is None:
            logger.warning("Cannot mark missing document %s as failed", document_id)
            return
        logger.error("Marked document %s processing failed", document_id)
        self.repository.update(
            document,
            processing_status=Document.ProcessingStatus.FAILED,
            processing_error=message[:255],
        )

    def _after_create(self, document_id: str) -> None:
        self._enqueue_processing(document_id)
        self._notify("document.created", document_id)

    def _notify(self, event: str, document_id: str) -> None:
        document = self.repository.get_by_id(document_id)
        if document is None:
            logger.warning("Skipped notification %s because document %s is missing", event, document_id)
            return
        logger.debug("Publishing notification %s document_id=%s", event, document.id)
        notify_document_change(event, document)

    def _enqueue_processing(self, document_id: str) -> None:
        try:
            from apps.dms.tasks.document_tasks import process_uploaded_document

            process_uploaded_document.delay(document_id)
            logger.debug("Enqueued document processing document_id=%s", document_id)
        except Exception:
            logger.exception("Failed to enqueue document processing for %s", document_id)

    def _delete_stored(self, object_key: str) -> None:
        try:
            self.storage.delete(object_key)
            logger.debug("Deleted stored object for a document")
        except StorageError:
            logger.exception("Failed to delete stored object; scheduling retry")
            self._enqueue_delete(object_key)

    def _enqueue_delete(self, object_key: str) -> None:
        try:
            from apps.dms.tasks.document_tasks import delete_stored_object

            delete_stored_object.delay(object_key)
            logger.info("Scheduled stored object deletion retry")
        except Exception:
            logger.exception("Failed to schedule stored object deletion")

    def _metadata(self, document: Document) -> dict:
        return {
            "title": document.title,
            "original_filename": document.original_filename,
            "content_type": document.content_type,
            "file_size": document.file_size,
        }

    def _clean_title(self, title: str) -> str:
        cleaned = title.strip()
        if not cleaned:
            raise DocumentValidationError("Title is required.")
        return cleaned

    def _reraise_persistence(self, exc: Exception) -> None:
        if isinstance(exc, (DocumentNotFound, DocumentValidationError, StorageError, DocumentPersistenceError)):
            raise exc
        raise DocumentPersistenceError from exc
