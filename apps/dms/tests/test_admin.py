from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.accounts.roles import ADMIN, EDITOR, VIEWER
from apps.dms.models.audit import AuditLog
from apps.dms.models.document import Document
from apps.dms.repositories.audit_repository import AuditRepository
from apps.dms.repositories.document_repository import DocumentRepository
from apps.dms.tests.helpers import make_user


def staff_user(username, role):
    user = make_user(username, role)
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    return user


class AdminAccessTests(TestCase):
    def setUp(self):
        self.superuser = get_user_model().objects.create_superuser("root", "root@example.com", "pass-word-123")
        self.editor = staff_user("editor", EDITOR)
        self.viewer = staff_user("viewer", VIEWER)
        self.admin_role = staff_user("dms-admin", ADMIN)
        self.plain_admin_role = make_user("api-admin", ADMIN)
        self.document = DocumentRepository().create(
            title="Policy",
            description="Internal policy",
            original_filename="policy.pdf",
            object_key=f"documents/{uuid4().hex}",
            content_type="application/pdf",
            file_size=12,
            uploaded_by=self.editor,
        )
        self.audit = AuditRepository().record(
            action=AuditLog.Action.UPLOADED,
            user=self.editor,
            document_id=self.document.id,
            metadata={"title": "Policy"},
        )

    def test_superuser_sees_document_and_audit_models(self):
        self.client.force_login(self.superuser)
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Documents")
        self.assertContains(response, "Document audit logs")

    def test_document_changelist_shows_metadata_and_searches_by_uploader(self):
        self.client.force_login(self.superuser)
        response = self.client.get("/admin/dms/document/", {"q": "editor"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Policy")
        self.assertContains(response, "policy.pdf")
        self.assertContains(response, str(self.document.id))
        self.assertNotContains(response, "X-Amz-Signature")

    def test_document_change_page_links_to_a_permission_checked_download(self):
        self.client.force_login(self.superuser)
        response = self.client.get(f"/admin/dms/document/{self.document.id}/change/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.document.object_key)
        self.assertContains(response, f"/admin/dms/document/{self.document.id}/download/")
        self.assertNotContains(response, "X-Amz-")

    def test_download_redirects_to_the_presigned_url(self):
        self.client.force_login(self.viewer)
        with patch("apps.dms.admin.DocumentService.download", return_value={"url": "https://downloads.example/signed"}):
            response = self.client.get(f"/admin/dms/document/{self.document.id}/download/")
        self.assertRedirects(response, "https://downloads.example/signed", fetch_redirect_response=False)

    def test_viewer_cannot_change_or_delete_a_document(self):
        self.client.force_login(self.viewer)
        change = self.client.post(
            f"/admin/dms/document/{self.document.id}/change/",
            {"title": "Changed", "description": "No"},
        )
        delete = self.client.post(f"/admin/dms/document/{self.document.id}/delete/", {"post": "yes"})
        self.assertEqual(change.status_code, 403)
        self.assertEqual(delete.status_code, 403)
        self.document.refresh_from_db()
        self.assertEqual(self.document.title, "Policy")

    def test_editor_cannot_open_the_audit_log_or_delete(self):
        self.client.force_login(self.editor)
        audit = self.client.get("/admin/dms/auditlog/")
        delete = self.client.post(f"/admin/dms/document/{self.document.id}/delete/", {"post": "yes"})
        users = self.client.get("/admin/auth/user/")
        self.assertEqual(audit.status_code, 403)
        self.assertEqual(delete.status_code, 403)
        self.assertEqual(users.status_code, 403)
        self.assertTrue(Document.objects.filter(pk=self.document.id).exists())

    def test_audit_records_cannot_be_changed_or_deleted(self):
        self.client.force_login(self.superuser)
        change = self.client.post(
            f"/admin/dms/auditlog/{self.audit.id}/change/",
            {"action": AuditLog.Action.DELETED},
        )
        delete = self.client.post(f"/admin/dms/auditlog/{self.audit.id}/delete/", {"post": "yes"})
        self.assertEqual(change.status_code, 403)
        self.assertEqual(delete.status_code, 403)
        self.audit.refresh_from_db()
        self.assertEqual(self.audit.action, AuditLog.Action.UPLOADED)

    def test_role_without_staff_cannot_open_admin(self):
        self.client.force_login(self.plain_admin_role)
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)

    def test_staff_admin_can_assign_a_role_without_granting_superuser(self):
        target = make_user("member", VIEWER)
        self.client.force_login(self.admin_role)
        response = self.client.post(
            f"/admin/auth/user/{target.id}/change/",
            {
                "username": "member",
                "first_name": "",
                "last_name": "",
                "email": "",
                "is_active": "on",
                "is_superuser": "on",
                "is_staff": "on",
                "role": EDITOR,
            },
        )
        self.assertEqual(response.status_code, 302, response.content)
        target.refresh_from_db()
        self.assertFalse(target.is_superuser)
        self.assertFalse(target.is_staff)
        self.assertEqual(list(target.groups.values_list("name", flat=True)), [EDITOR])

    def test_superuser_can_update_document_metadata(self):
        self.client.force_login(self.superuser)
        response = self.client.post(
            f"/admin/dms/document/{self.document.id}/change/",
            {"title": "Policy v2", "description": "Revised"},
        )
        self.assertEqual(response.status_code, 302, response.content)
        self.document.refresh_from_db()
        self.assertEqual(self.document.title, "Policy v2")
        self.assertEqual(self.document.description, "Revised")
        self.assertTrue(AuditLog.objects.filter(document_id=self.document.id, action=AuditLog.Action.UPDATED).exists())

    def test_audit_search_matches_a_document_id(self):
        self.client.force_login(self.superuser)
        response = self.client.get("/admin/dms/auditlog/", {"q": str(self.document.id)})
        self.assertContains(response, "uploaded")
