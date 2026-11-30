import logging
from uuid import UUID

from apps.dms.models.document import Document
from config.telemetry import span

logger = logging.getLogger(__name__)


class DocumentRepository:
    def all(self):
        return Document.objects.select_related("uploaded_by").order_by("-created_at")

    def get_by_id(self, document_id):
        with span("DocumentRepository.get", {"document.operation": "retrieve"}):
            return self._get_by_id(document_id)

    def _get_by_id(self, document_id):
        try:
            parsed = UUID(str(document_id))
        except (TypeError, ValueError, AttributeError):
            logger.warning("Document lookup rejected an invalid id")
            return None
        document = self.all().filter(pk=parsed).first()
        if document is None:
            logger.debug("Document lookup missed id=%s", parsed)
            return None
        logger.debug("Document lookup hit id=%s", document.id)
        return document

    def filtered(
        self,
        queryset=None,
        *,
        title=None,
        original_filename=None,
        content_type=None,
        uploaded_by=None,
        created_after=None,
        created_before=None,
    ):
        documents = self.all() if queryset is None else queryset
        if title:
            documents = documents.filter(title__icontains=title)
        if original_filename:
            documents = documents.filter(original_filename__icontains=original_filename)
        if content_type:
            documents = documents.filter(content_type=content_type)
        if uploaded_by:
            documents = documents.filter(uploaded_by_id=uploaded_by)
        if created_after:
            documents = documents.filter(created_at__gte=created_after)
        if created_before:
            documents = documents.filter(created_at__lte=created_before)
        return documents

    def create(self, **fields) -> Document:
        with span("DocumentRepository.create", {"document.operation": "create"}):
            document = Document.objects.create(**fields)
        logger.debug(
            "Document row created id=%s content_type=%s size_bytes=%s",
            document.id,
            document.content_type,
            document.file_size,
        )
        return document

    def update(self, document: Document, **fields) -> Document:
        with span("DocumentRepository.update", {"document.operation": "update"}):
            return self._update(document, **fields)

    def _update(self, document: Document, **fields) -> Document:
        for name, value in fields.items():
            setattr(document, name, value)
        update_fields = list(dict.fromkeys([*fields.keys(), "updated_at"]))
        document.save(update_fields=update_fields)
        logger.debug("Document row updated id=%s fields=%s", document.id, ",".join(fields))
        return document

    def delete(self, document: Document) -> None:
        document_id = document.id
        with span("DocumentRepository.delete", {"document.operation": "delete"}):
            document.delete()
        logger.debug("Document row deleted id=%s", document_id)
