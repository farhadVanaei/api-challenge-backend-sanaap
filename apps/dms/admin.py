from django import forms
from django.contrib import admin, messages
from django.http import Http404, HttpResponseRedirect
from django.urls import path, reverse
from django.utils.html import format_html

from apps.dms.exceptions import DocumentNotFound, DocumentPersistenceError, DocumentValidationError, StorageError
from apps.dms.models.audit import AuditLog
from apps.dms.models.document import Document
from apps.dms.services.document_service import DocumentService


class DocumentAdminForm(forms.ModelForm):
    """Title and description, plus an optional file that goes through the upload service."""

    replacement_file = forms.FileField(
        required=False,
        label="File",
        help_text="Required for a new document. On an existing document, choose a file only to replace it.",
    )

    class Meta:
        model = Document
        fields = ("title", "description")

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk is None and not cleaned.get("replacement_file"):
            raise forms.ValidationError("A file is required.")
        return cleaned


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    form = DocumentAdminForm
    list_display = (
        "id",
        "title",
        "original_filename",
        "content_type",
        "file_size",
        "uploaded_by",
        "created_at",
        "updated_at",
    )
    search_fields = ("title", "original_filename", "description", "uploaded_by__username")
    list_filter = ("content_type", "uploaded_by", "created_at", "updated_at")
    ordering = ("-created_at",)
    list_per_page = 25
    readonly_fields = (
        "id",
        "original_filename",
        "object_key",
        "content_type",
        "file_size",
        "uploaded_by",
        "processing_status",
        "processing_error",
        "created_at",
        "updated_at",
        "download_link",
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("uploaded_by")

    def get_fieldsets(self, request, obj=None):
        file_fields = ["original_filename", "content_type", "file_size", "object_key"]
        record_fields = ["uploaded_by", "processing_status", "processing_error", "created_at", "updated_at"]
        if obj is not None:
            file_fields.append("download_link")
            record_fields.insert(0, "id")
        return (
            (None, {"fields": ("title", "description", "replacement_file")}),
            ("File", {"fields": tuple(file_fields)}),
            ("Record", {"fields": tuple(record_fields)}),
        )

    def get_urls(self):
        urls = [
            path(
                "<path:object_id>/download/",
                self.admin_site.admin_view(self.download_document),
                name="dms_document_download",
            ),
        ]
        return urls + super().get_urls()

    def download_document(self, request, object_id):
        if not self.has_view_permission(request):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied
        try:
            payload = DocumentService().download(object_id, request.user)
        except DocumentNotFound as exc:
            raise Http404("Document not found.") from exc
        except StorageError as exc:
            messages.error(request, exc.detail)
            return HttpResponseRedirect(reverse("admin:dms_document_change", args=[object_id]))
        return HttpResponseRedirect(payload["url"])

    @admin.display(description="Download")
    def download_link(self, obj):
        if obj is None or not obj.pk:
            return "—"
        url = reverse("admin:dms_document_download", args=[obj.pk])
        return format_html('<a href="{}">Download</a>', url)

    def save_model(self, request, obj, form, change):
        uploaded = form.cleaned_data.get("replacement_file")
        service = DocumentService()
        if change:
            updated = service.update(
                obj.pk,
                request.user,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
                uploaded_file=uploaded,
            )
        else:
            updated = service.upload(
                user=request.user,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
                uploaded_file=uploaded,
            )
        obj.pk = updated.pk

    def delete_model(self, request, obj):
        DocumentService().delete(obj.pk, request.user)

    def delete_queryset(self, request, queryset):
        service = DocumentService()
        for document in queryset:
            service.delete(document.pk, request.user)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except (DocumentValidationError, DocumentPersistenceError, StorageError) as exc:
            self.message_user(request, exc.detail, level=messages.ERROR)
            target = request.path if object_id is None else reverse("admin:dms_document_change", args=[object_id])
            return HttpResponseRedirect(target)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "document_id", "username", "created_at")
    list_filter = ("action", "user", "created_at")
    search_fields = ("user__username",)
    ordering = ("-created_at",)
    list_per_page = 25
    readonly_fields = ("id", "action", "user", "document_id", "metadata", "created_at")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_search_results(self, request, queryset, search_term):
        from uuid import UUID

        found, use_distinct = super().get_search_results(request, queryset, search_term)
        try:
            document_id = UUID(search_term.strip())
        except (ValueError, AttributeError):
            return found, use_distinct
        return (found | queryset.filter(document_id=document_id)).distinct(), True

    @admin.display(description="User")
    def username(self, obj):
        return obj.user.username if obj.user_id else ""
