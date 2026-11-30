from unittest.mock import patch
from uuid import uuid4

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.dms.consumers import DocumentNotificationConsumer
from apps.dms.middleware import token_from_scope, user_from_token
from apps.dms.models.document import Document
from apps.dms.notifications import DOCUMENT_EVENTS_GROUP
from apps.dms.repositories.document_repository import DocumentRepository
from apps.dms.services.document_service import DocumentService
from apps.dms.tests.fakes import FakeStorage
from apps.dms.tests.helpers import PASSWORD, auth_client, make_user, uploaded_pdf


class _Actor:
    def __init__(self, allowed: bool):
        self.is_authenticated = True
        self.allowed = allowed

    def has_perm(self, perm: str) -> bool:
        return self.allowed and perm == "dms.view_document"


class DocumentApiTests(TestCase):
    def setUp(self):
        self.editor = make_user("editor", "Editor")
        self.client = auth_client(self.editor)
        self.storage = FakeStorage()
        self.patcher = patch("apps.dms.services.document_service.get_object_storage", return_value=self.storage)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_upload_list_detail_update_delete_download_filter_and_pagination(self):
        upload = self.client.post(
            "/api/documents/",
            {"title": "Alpha", "description": "First", "file": uploaded_pdf("alpha.pdf")},
            format="multipart",
        )
        self.assertEqual(upload.status_code, 201)
        self.assertNotIn("object_key", upload.data)
        self.assertEqual(upload.data["processing_status"], "pending")
        document_id = upload.data["id"]

        detail = self.client.get(f"/api/documents/{document_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["title"], "Alpha")
        self.assertEqual(detail.data["uploaded_by"]["username"], "editor")

        updated = self.client.patch(
            f"/api/documents/{document_id}/",
            {"title": "Alpha revised", "file": uploaded_pdf("alpha-revised.pdf", b"%PDF-1.5\n")},
            format="multipart",
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data["title"], "Alpha revised")
        self.assertEqual(updated.data["original_filename"], "alpha-revised.pdf")
        self.assertNotIn("object_key", updated.data)

        download = self.client.get(f"/api/documents/{document_id}/download/")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(set(download.data), {"document_id", "filename", "url", "expires_in"})
        self.assertTrue(download.data["url"].startswith("https://"))

        other = make_user("viewer", "Viewer")
        DocumentRepository().create(
            title="Beta",
            description="",
            original_filename="beta.txt",
            object_key=f"documents/{uuid4().hex}",
            content_type="text/plain",
            file_size=4,
            uploaded_by=other,
        )
        for index in range(11):
            DocumentRepository().create(
                title=f"Page {index}",
                description="",
                original_filename=f"page-{index}.pdf",
                object_key=f"documents/{uuid4().hex}",
                content_type="application/pdf",
                file_size=4,
                uploaded_by=self.editor,
            )

        filtered = self.client.get("/api/documents/", {"title": "beta"})
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.data["count"], 1)
        self.assertEqual(filtered.data["results"][0]["title"], "Beta")

        by_type = self.client.get("/api/documents/", {"content_type": "text/plain"})
        self.assertEqual(by_type.data["count"], 1)

        by_user = self.client.get("/api/documents/", {"uploaded_by": other.id})
        self.assertEqual(by_user.data["count"], 1)

        page = self.client.get("/api/documents/", {"page": 2})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.data["count"], 13)
        self.assertEqual(len(page.data["results"]), 3)
        self.assertIsNone(page.data["next"])
        self.assertIsNotNone(page.data["previous"])

        removed = self.client.delete(f"/api/documents/{document_id}/")
        self.assertEqual(removed.status_code, 403)
        self.assertTrue(Document.objects.filter(pk=document_id).exists())

    def test_invalid_file_type_returns_400(self):
        bad = uploaded_pdf("virus.exe", b"MZ")
        response = self.client.post(
            "/api/documents/",
            {"title": "Bad", "file": bad},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Document.objects.count(), 0)

    def test_login_returns_a_token_that_can_list_documents(self):
        client = APIClient()
        token = client.post(
            "/api/auth/token/",
            {"username": "editor", "password": PASSWORD},
            format="json",
        )
        self.assertEqual(token.status_code, 200)
        self.assertIn("access", token.data)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.data['access']}")
        response = client.get("/api/documents/")
        self.assertEqual(response.status_code, 200)

    def test_openapi_schema_defines_bearer_auth(self):
        response = APIClient().get("/api/schema/")
        self.assertEqual(response.status_code, 200)
        schema = response.content.decode()
        self.assertIn("securitySchemes:", schema)
        self.assertIn("bearerAuth:", schema)
        self.assertIn("bearerFormat: JWT", schema)

    def test_openapi_schema_documents_document_notifications(self):
        response = APIClient().get("/api/schema/")
        self.assertEqual(response.status_code, 200)
        schema = response.content.decode()
        self.assertIn("/ws/documents/:", schema)
        self.assertIn("DocumentNotification:", schema)
        self.assertIn("document.created", schema)
        self.assertIn("document.updated", schema)
        self.assertIn("operationId: document_notifications", schema)

    def test_health_endpoint_is_public(self):
        response = APIClient().get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")


class WebSocketTests(TestCase):
    def setUp(self):
        self.viewer = make_user("socket-viewer", "Viewer")

    def test_token_helpers(self):
        self.assertEqual(token_from_scope({"query_string": b"token=abc"}), "abc")
        self.assertIsNone(token_from_scope({"query_string": b""}))
        self.assertIsNone(token_from_scope({"query_string": b"token="}))
        token = str(RefreshToken.for_user(self.viewer).access_token)
        self.assertEqual(user_from_token(token).pk, self.viewer.pk)
        self.assertFalse(user_from_token("not-a-token").is_authenticated)
        self.viewer.is_active = False
        self.viewer.save(update_fields=["is_active"])
        self.assertFalse(user_from_token(token).is_authenticated)

    def test_socket_rejects_users_who_cannot_view_documents(self):
        async_to_sync(self._assert_rejected)()

    def test_authorized_socket_receives_document_events(self):
        async_to_sync(self._assert_receives_event)()

    async def _assert_rejected(self):
        communicator = WebsocketCommunicator(DocumentNotificationConsumer.as_asgi(), "/ws/documents/")
        communicator.scope["user"] = AnonymousUser()
        connected, _ = await communicator.connect()
        self.assertFalse(connected)
        await communicator.disconnect()

    async def _assert_receives_event(self):
        communicator = WebsocketCommunicator(DocumentNotificationConsumer.as_asgi(), "/ws/documents/")
        communicator.scope["user"] = _Actor(True)
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        await get_channel_layer().group_send(
            DOCUMENT_EVENTS_GROUP,
            {
                "type": "document.event",
                "payload": {
                    "event": "document.created",
                    "document_id": "doc-1",
                    "title": "Alpha",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                },
            },
        )
        payload = await communicator.receive_json_from()
        self.assertEqual(payload["event"], "document.created")
        self.assertNotIn("object_key", payload)
        await communicator.disconnect()

    def test_service_schedules_a_creation_event(self):
        storage = FakeStorage()
        service = DocumentService(storage=storage)
        editor = make_user("event-editor", "Editor")
        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_add)(DOCUMENT_EVENTS_GROUP, "test-channel")
        with patch("apps.dms.tasks.document_tasks.process_uploaded_document.delay"):
            with self.captureOnCommitCallbacks(execute=True):
                document = service.upload(
                    user=editor,
                    title="Live",
                    description="",
                    uploaded_file=uploaded_pdf(),
                )
        message = async_to_sync(channel_layer.receive)("test-channel")
        self.assertEqual(message["payload"]["document_id"], str(document.id))
        self.assertEqual(message["payload"]["event"], "document.created")
        self.assertNotIn("object_key", message["payload"])
