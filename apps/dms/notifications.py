import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from config.telemetry import inject_context, span

logger = logging.getLogger(__name__)

DOCUMENT_EVENTS_GROUP = "dms.documents"


def document_event_payload(event: str, document) -> dict:
    return {
        "event": event,
        "document_id": str(document.id),
        "title": document.title,
        "updated_at": document.updated_at.isoformat(),
    }


def notify_document_change(event: str, document) -> None:
    with span("WebSocket.publish", {"document.operation": event}, channels=True):
        _publish(event, document)


def _publish(event: str, document) -> None:
    channel_layer = get_channel_layer()
    if channel_layer is None:
        logger.info("Channel layer is not configured; skipping document notification")
        return
    payload = document_event_payload(event, document)
    inject_context(payload)
    try:
        async_to_sync(channel_layer.group_send)(
            DOCUMENT_EVENTS_GROUP,
            {"type": "document.event", "payload": payload},
        )
    except Exception:
        logger.exception("Failed to publish document notification")
