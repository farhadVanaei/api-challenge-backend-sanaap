from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.dms.notifications import DOCUMENT_EVENTS_GROUP
from apps.dms.permissions.document_permissions import user_can_view_documents
from config.telemetry import extract_context, set_span_attributes, span


class DocumentNotificationConsumer(AsyncJsonWebsocketConsumer):
    """Push document create and update events to users who can view documents.

    An open socket is not closed when a role changes later. The next connection
    reads the user's current permissions.
    """

    async def connect(self):
        with span("WebSocket.connect", channels=True):
            self.joined = False
            allowed = await database_sync_to_async(user_can_view_documents)(self.scope.get("user"))
            if not allowed:
                set_span_attributes({"websocket.result": "denied"})
                await self.close(code=4401)
                return
            await self.channel_layer.group_add(DOCUMENT_EVENTS_GROUP, self.channel_name)
            self.joined = True
            set_span_attributes({"websocket.result": "accepted"})
            await self.accept()

    async def disconnect(self, code):
        if getattr(self, "joined", False) and self.channel_layer is not None:
            await self.channel_layer.group_discard(DOCUMENT_EVENTS_GROUP, self.channel_name)

    async def document_event(self, event):
        payload = dict(event.get("payload") or {})
        carrier = {}
        for key in ("traceparent", "tracestate"):
            value = payload.pop(key, None)
            if value:
                carrier[key] = value
        with span(
            "WebSocket.notification",
            {"document.operation": str(payload.get("event", ""))},
            context=extract_context(carrier),
            channels=True,
        ):
            await self.send_json(payload)
