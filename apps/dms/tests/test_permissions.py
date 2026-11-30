from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.roles import ADMIN, EDITOR, VIEWER
from apps.dms.models.audit import AuditLog
from apps.dms.models.document import Document
from apps.dms.services.document_service import DocumentService
from apps.dms.tests.fakes import FakeStorage
from apps.dms.tests.helpers import PASSWORD, auth_client, make_user, uploaded_pdf


class PermissionTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin-user", ADMIN)
        self.editor = make_user("editor-user", EDITOR)
        self.viewer = make_user("viewer-user", VIEWER)
        self.storage = FakeStorage()
        patcher = patch("apps.dms.services.document_service.get_object_storage", return_value=self.storage)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.document = DocumentService(storage=self.storage).upload(
            user=self.editor,
            title="Shared",
            description="",
            uploaded_file=uploaded_pdf(),
        )
        self.admin_client = auth_client(self.admin)
        self.editor_client = auth_client(self.editor)
        self.viewer_client = auth_client(self.viewer)
        self.anonymous = APIClient()

    def test_role_permissions_match_the_groups(self):
        self.assertTrue(self.admin.has_perm("dms.delete_document"))
        self.assertTrue(self.admin.has_perm("dms.view_auditlog"))
        self.assertTrue(self.admin.has_perm("auth.add_user"))
        self.assertTrue(self.editor.has_perm("dms.change_document"))
        self.assertFalse(self.editor.has_perm("dms.delete_document"))
        self.assertFalse(self.editor.has_perm("dms.view_auditlog"))
        self.assertTrue(self.viewer.has_perm("dms.view_document"))
        self.assertFalse(self.viewer.has_perm("dms.add_document"))

    def test_admin_access(self):
        listed = self.admin_client.get("/api/documents/")
        self.assertEqual(listed.status_code, 200)
        uploaded = self.admin_client.post(
            "/api/documents/",
            {"title": "Admin file", "file": uploaded_pdf("admin.pdf")},
            format="multipart",
        )
        self.assertEqual(uploaded.status_code, 201)
        updated = self.admin_client.patch(
            f"/api/documents/{self.document.id}/",
            {"title": "Admin title"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200)
        downloaded = self.admin_client.get(f"/api/documents/{self.document.id}/download/")
        self.assertEqual(downloaded.status_code, 200)
        deleted = self.admin_client.delete(f"/api/documents/{uploaded.data['id']}/")
        self.assertEqual(deleted.status_code, 204)
        audit = self.admin_client.get("/api/audit-logs/")
        self.assertEqual(audit.status_code, 200)
        self.assertGreaterEqual(audit.data["count"], 1)

    def test_editor_access(self):
        uploaded = self.editor_client.post(
            "/api/documents/",
            {"title": "Editor file", "file": uploaded_pdf("editor.pdf")},
            format="multipart",
        )
        self.assertEqual(uploaded.status_code, 201)
        updated = self.editor_client.patch(
            f"/api/documents/{self.document.id}/",
            {"description": "Edited"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200)
        downloaded = self.editor_client.get(f"/api/documents/{self.document.id}/download/")
        self.assertEqual(downloaded.status_code, 200)
        deleted = self.editor_client.delete(f"/api/documents/{self.document.id}/")
        self.assertEqual(deleted.status_code, 403)
        self.assertTrue(Document.objects.filter(pk=self.document.id).exists())
        self.assertEqual(self.editor_client.get("/api/users/").status_code, 403)
        self.assertEqual(self.editor_client.get("/api/audit-logs/").status_code, 403)

    def test_viewer_access(self):
        self.assertEqual(self.viewer_client.get("/api/documents/").status_code, 200)
        detail = self.viewer_client.get(f"/api/documents/{self.document.id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn("object_key", detail.data)
        self.assertEqual(self.viewer_client.get(f"/api/documents/{self.document.id}/download/").status_code, 200)
        upload = self.viewer_client.post(
            "/api/documents/",
            {"title": "Nope", "file": uploaded_pdf()},
            format="multipart",
        )
        self.assertEqual(upload.status_code, 403)
        updated = self.viewer_client.patch(
            f"/api/documents/{self.document.id}/",
            {"title": "Nope"},
            format="json",
        )
        self.assertEqual(updated.status_code, 403)
        self.assertEqual(self.viewer_client.delete(f"/api/documents/{self.document.id}/").status_code, 403)
        self.assertEqual(self.viewer_client.get("/api/users/").status_code, 403)

    def test_unauthorized_access(self):
        self.assertEqual(self.anonymous.get("/api/documents/").status_code, 401)
        self.assertEqual(self.anonymous.get(f"/api/documents/{self.document.id}/").status_code, 401)
        self.assertEqual(self.anonymous.get(f"/api/documents/{self.document.id}/download/").status_code, 401)
        self.assertEqual(self.anonymous.post("/api/documents/", {"title": "Nope"}, format="multipart").status_code, 401)
        self.assertEqual(self.anonymous.delete(f"/api/documents/{self.document.id}/").status_code, 401)
        self.assertEqual(self.anonymous.get("/api/audit-logs/").status_code, 401)
        denied = self.anonymous.post(
            "/api/auth/token/",
            {"username": "missing", "password": "nope"},
            format="json",
        )
        self.assertEqual(denied.status_code, 401)

    def test_role_escalation_is_rejected(self):
        own_role = self.editor_client.patch(f"/api/users/{self.editor.id}/role/", {"role": ADMIN}, format="json")
        self.assertEqual(own_role.status_code, 403)
        self.editor.refresh_from_db()
        self.assertFalse(self.editor.groups.filter(name=ADMIN).exists())

        created = self.admin_client.post(
            "/api/users/",
            {
                "username": "new-viewer",
                "password": "Long-password-1",
                "role": VIEWER,
                "is_superuser": True,
                "is_staff": True,
                "groups": [ADMIN],
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201)
        created_user = get_user_model().objects.get(username="new-viewer")
        self.assertFalse(created_user.is_superuser)
        self.assertFalse(created_user.is_staff)
        self.assertTrue(created_user.groups.filter(name=VIEWER).exists())
        self.assertFalse(created_user.groups.filter(name=ADMIN).exists())

        hidden_role = self.admin_client.patch(
            f"/api/users/{created_user.id}/",
            {"role": ADMIN, "email": "viewer@example.com"},
            format="json",
        )
        self.assertEqual(hidden_role.status_code, 200)
        created_user.refresh_from_db()
        self.assertEqual(created_user.email, "viewer@example.com")
        self.assertFalse(created_user.groups.filter(name=ADMIN).exists())

        assigned = self.admin_client.patch(
            f"/api/users/{created_user.id}/role/",
            {"role": EDITOR},
            format="json",
        )
        self.assertEqual(assigned.status_code, 200)
        self.assertEqual(assigned.data["role"], EDITOR)

        superuser = get_user_model().objects.create_superuser(username="root", password=PASSWORD)
        demoted = self.admin_client.patch(f"/api/users/{superuser.id}/role/", {"role": VIEWER}, format="json")
        self.assertEqual(demoted.status_code, 400)
        superuser.refresh_from_db()
        self.assertTrue(superuser.is_superuser)

    def test_audit_records_cannot_be_changed_through_the_api(self):
        audit = AuditLog.objects.get(document_id=self.document.id, action=AuditLog.Action.UPLOADED)
        self.assertEqual(self.admin_client.delete(f"/api/audit-logs/{audit.id}/").status_code, 405)
        self.assertEqual(
            self.admin_client.patch(f"/api/audit-logs/{audit.id}/", {"action": "deleted"}, format="json").status_code,
            405,
        )
        self.assertTrue(AuditLog.objects.filter(pk=audit.id, action=AuditLog.Action.UPLOADED).exists())
        self.assertEqual(self.viewer_client.get(f"/api/audit-logs/{audit.id}/").status_code, 403)
        self.assertEqual(self.admin_client.get(f"/api/audit-logs/{uuid4()}/").status_code, 404)
