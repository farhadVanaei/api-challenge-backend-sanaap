from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.dms.models.audit import AuditLog
from apps.dms.models.document import Document

User = get_user_model()


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username"]


class DocumentSerializer(serializers.ModelSerializer):
    uploaded_by = UserSummarySerializer(read_only=True)

    class Meta:
        model = Document
        fields = [
            "id",
            "title",
            "description",
            "original_filename",
            "content_type",
            "file_size",
            "uploaded_by",
            "processing_status",
            "processing_error",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class DocumentDownloadSerializer(serializers.Serializer):
    document_id = serializers.UUIDField()
    filename = serializers.CharField()
    url = serializers.CharField(help_text="Temporary presigned download URL.")
    expires_in = serializers.IntegerField(help_text="Seconds until the URL expires.")


class AuditLogSerializer(serializers.ModelSerializer):
    username = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = ["id", "action", "user", "username", "document_id", "metadata", "created_at"]
        read_only_fields = fields

    def get_username(self, obj) -> str | None:
        if obj.user_id is None:
            return None
        return obj.user.username
