import django_filters
from rest_framework.exceptions import ValidationError

from apps.dms.models.document import Document
from apps.dms.repositories.document_repository import DocumentRepository


class DocumentFilter(django_filters.FilterSet):
    title = django_filters.CharFilter(required=False)
    original_filename = django_filters.CharFilter(required=False)
    content_type = django_filters.CharFilter(required=False)
    uploaded_by = django_filters.NumberFilter(required=False)
    created_after = django_filters.IsoDateTimeFilter(required=False)
    created_before = django_filters.IsoDateTimeFilter(required=False)

    class Meta:
        model = Document
        fields: list[str] = []

    @property
    def qs(self):
        if hasattr(self, "_qs"):
            return self._qs
        queryset = self.queryset.all()
        if self.is_bound:
            if not self.form.is_valid():
                raise ValidationError(self.form.errors)
            cleaned = self.form.cleaned_data
            queryset = DocumentRepository().filtered(
                queryset,
                title=cleaned.get("title") or None,
                original_filename=cleaned.get("original_filename") or None,
                content_type=cleaned.get("content_type") or None,
                uploaded_by=cleaned.get("uploaded_by") or None,
                created_after=cleaned.get("created_after"),
                created_before=cleaned.get("created_before"),
            )
        self._qs = queryset
        return self._qs
