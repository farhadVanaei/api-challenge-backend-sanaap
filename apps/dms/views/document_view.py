import logging

from django.db.models import QuerySet
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.dms.filters.document_filter import DocumentFilter
from apps.dms.models.audit import AuditLog
from apps.dms.models.document import Document
from apps.dms.permissions.document_permissions import AuditLogPermission, DocumentPermission
from apps.dms.serializers.document_serializer import (
    AuditLogSerializer,
    DocumentDownloadSerializer,
    DocumentSerializer,
)
from apps.dms.serializers.document_upload_serializer import DocumentUpdateSerializer, DocumentUploadSerializer
from apps.dms.services.document_service import DocumentService
from config.telemetry import traced

logger = logging.getLogger(__name__)


@extend_schema_view(
    list=extend_schema(
        summary="List documents",
        description=(
            "Paginated document metadata. Filter by title, original_filename, content_type, "
            "uploaded_by, created_after, or created_before."
        ),
        tags=["Documents"],
    ),
    retrieve=extend_schema(summary="Retrieve document metadata", tags=["Documents"]),
)
class DocumentViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, DocumentPermission]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    filterset_class = DocumentFilter
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return Document.objects.none()
        return self._service().list_documents()

    def get_serializer_class(self):
        if self.action == "create":
            return DocumentUploadSerializer
        if self.action == "partial_update":
            return DocumentUpdateSerializer
        if self.action == "download":
            return DocumentDownloadSerializer
        return DocumentSerializer

    def _service(self) -> DocumentService:
        return DocumentService()

    def list(self, request, *args, **kwargs):
        logger.debug("List documents requested user=%s", request.user.username)
        response = super().list(request, *args, **kwargs)
        logger.debug("List documents completed user=%s status=%s", request.user.username, response.status_code)
        return response

    def retrieve(self, request, *args, **kwargs):
        logger.debug("Retrieve document requested user=%s document_id=%s", request.user.username, kwargs.get("pk"))
        response = super().retrieve(request, *args, **kwargs)
        logger.debug(
            "Retrieve document completed user=%s document_id=%s status=%s",
            request.user.username,
            kwargs.get("pk"),
            response.status_code,
        )
        return response

    @extend_schema(
        summary="Upload a document",
        tags=["Documents"],
        request=DocumentUploadSerializer,
        responses={201: DocumentSerializer},
        description=(
            "Store a PDF, Office document, text file, CSV, or common image. "
            "Example: curl -H 'Authorization: Bearer <token>' -F 'title=Report' -F 'file=@report.pdf' /api/documents/"
        ),
    )
    @traced("DocumentView.upload")
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        logger.debug("Upload requested user=%s", request.user.username)
        document = self._service().upload(
            user=request.user,
            title=serializer.validated_data["title"],
            description=serializer.validated_data.get("description", ""),
            uploaded_file=serializer.validated_data["file"],
        )
        logger.debug("Upload completed user=%s document_id=%s status=201", request.user.username, document.id)
        return Response(DocumentSerializer(document).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        summary="Update a document",
        tags=["Documents"],
        request=DocumentUpdateSerializer,
        responses={200: DocumentSerializer},
        description="Change the title or description, or replace the file. Admin and Editor only.",
    )
    @traced("DocumentView.update")
    def partial_update(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        logger.debug("Update requested user=%s document_id=%s", request.user.username, kwargs.get("pk"))
        document = self._service().update(
            kwargs["pk"],
            request.user,
            title=data["title"] if "title" in data else None,
            description=data["description"] if "description" in data else None,
            uploaded_file=data["file"] if "file" in data else None,
        )
        logger.debug("Update completed user=%s document_id=%s status=200", request.user.username, document.id)
        return Response(DocumentSerializer(document).data)

    @extend_schema(summary="Delete a document", tags=["Documents"], description="Admin only.")
    @traced("DocumentView.delete")
    def destroy(self, request, *args, **kwargs):
        logger.debug("Delete requested user=%s document_id=%s", request.user.username, kwargs.get("pk"))
        self._service().delete(kwargs["pk"], request.user)
        logger.debug("Delete completed user=%s document_id=%s status=204", request.user.username, kwargs.get("pk"))
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        summary="Download a document",
        tags=["Documents"],
        responses={200: DocumentDownloadSerializer},
        description=(
            "Return a temporary presigned URL after the permission check. "
            "The URL expires according to PRESIGNED_URL_EXPIRY_SECONDS."
        ),
    )
    @action(detail=True, methods=["get"])
    @traced("DocumentView.download")
    def download(self, request, pk=None):
        logger.debug("Download requested user=%s document_id=%s", request.user.username, pk)
        payload = self._service().download(pk, request.user)
        logger.debug("Download completed user=%s document_id=%s status=200", request.user.username, pk)
        return Response(payload)


@extend_schema_view(
    list=extend_schema(summary="List audit records", tags=["Audit"]),
    retrieve=extend_schema(summary="Retrieve an audit record", tags=["Audit"]),
)
class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated, AuditLogPermission]
    serializer_class = AuditLogSerializer
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AuditLog.objects.none()
        return DocumentService().list_audit_logs()

    def list(self, request, *args, **kwargs):
        logger.debug("List audit logs requested user=%s", request.user.username)
        response = super().list(request, *args, **kwargs)
        logger.debug("List audit logs completed user=%s status=%s", request.user.username, response.status_code)
        return response

    def retrieve(self, request, *args, **kwargs):
        logger.debug("Retrieve audit log requested user=%s audit_id=%s", request.user.username, kwargs.get("pk"))
        response = super().retrieve(request, *args, **kwargs)
        logger.debug(
            "Retrieve audit log completed user=%s audit_id=%s status=%s",
            request.user.username,
            kwargs.get("pk"),
            response.status_code,
        )
        return response
