import logging

from apps.dms.models.audit import AuditLog
from config.telemetry import span

logger = logging.getLogger(__name__)


class AuditRepository:
    def all(self):
        return AuditLog.objects.select_related("user").order_by("-created_at")

    def record(self, *, action: str, user, document_id, metadata: dict) -> AuditLog:
        with span("AuditRepository.create", {"document.operation": action}):
            return self._record(action=action, user=user, document_id=document_id, metadata=metadata)

    def _record(self, *, action: str, user, document_id, metadata: dict) -> AuditLog:
        audit = AuditLog.objects.create(
            action=action,
            user=user,
            document_id=document_id,
            metadata=metadata or {},
        )
        logger.debug(
            "Audit row created id=%s action=%s document_id=%s user=%s",
            audit.id,
            action,
            document_id,
            getattr(user, "username", None),
        )
        return audit
