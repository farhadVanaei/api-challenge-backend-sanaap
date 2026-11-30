from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError
from django.test import TestCase

from apps.dms.exceptions import DocumentNotFound, DocumentPersistenceError, DocumentValidationError, StorageError
from apps.dms.models.audit import AuditLog
from apps.dms.models.document import Document
from apps.dms.notifications import document_event_payload
from apps.dms.services.document_service import DocumentService
from apps.dms.tasks.document_tasks import process_uploaded_document
from apps.dms.tests.fakes import FakeStorage
from apps.dms.tests.helpers import make_user, uploaded_pdf


class DocumentServiceTests(TestCase):
    def setUp(self):
        self.user = make_user("owner", "Editor")
        self.storage = FakeStorage()
        self.service = DocumentService(storage=self.storage)

    def upload(self, name="report.pdf", title="Quarterly report"):
        return self.service.upload(
            user=self.user,
            title=title,
            description="Notes",
            uploaded_file=uploaded_pdf(name),
        )

    def test_successful_document_upload(self):
        document = self.upload()
        self.assertEqual(document.title, "Quarterly report")
        self.assertEqual(document.original_filename, "report.pdf")
        self.assertRegex(document.object_key, r"^documents/[0-9a-f]{32}$")
        self.assertIn(document.object_key, self.storage.objects)
        self.assertEqual(document.processing_status, Document.ProcessingStatus.PENDING)
        audit = AuditLog.objects.get(action=AuditLog.Action.UPLOADED)
        self.assertEqual(audit.document_id, document.id)
        self.assertNotIn("object_key", audit.metadata)
        self.assertNotIn("password", audit.metadata)
        payload = document_event_payload("document.created", document)
        self.assertEqual(set(payload), {"event", "document_id", "title", "updated_at"})

    def test_successful_document_update(self):
        with patch("apps.dms.tasks.document_tasks.process_uploaded_document.delay"):
            with self.captureOnCommitCallbacks(execute=True):
                document = self.upload()
            old_key = document.object_key
            with self.captureOnCommitCallbacks(execute=True):
                updated = self.service.update(
                    document.id,
                    self.user,
                    title="Revised report",
                    uploaded_file=uploaded_pdf("revised.pdf", b"%PDF-1.7\n"),
                )
        self.assertEqual(updated.title, "Revised report")
        self.assertEqual(updated.original_filename, "revised.pdf")
        self.assertNotEqual(updated.object_key, old_key)
        self.assertNotIn(old_key, self.storage.objects)
        self.assertIn(updated.object_key, self.storage.objects)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.UPDATED).exists())

    def test_successful_document_deletion(self):
        document = self.upload()
        object_key = document.object_key
        with self.captureOnCommitCallbacks(execute=True):
            self.service.delete(document.id, self.user)
        self.assertIsNone(self.service.repository.get_by_id(document.id))
        self.assertNotIn(object_key, self.storage.objects)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DELETED, document_id=document.id).exists())

    def test_missing_document_raises_not_found(self):
        missing = uuid4()
        with self.assertRaises(DocumentNotFound):
            self.service.get_document(missing)
        with self.assertRaises(DocumentNotFound):
            self.service.update(missing, self.user, title="Missing")
        with self.assertRaises(DocumentNotFound):
            self.service.delete(missing, self.user)
        with self.assertRaises(DocumentNotFound):
            self.service.download(missing, self.user)

    def test_download_log_omits_the_presigned_url(self):
        document = self.upload()
        with self.assertLogs("apps.dms.services.document_service", level="INFO") as captured:
            payload = self.service.download(document.id, self.user)
        self.assertIn(str(document.id), " ".join(captured.output))
        self.assertNotIn(payload["url"], " ".join(captured.output))
        self.assertNotIn(document.object_key, " ".join(captured.output))

    def test_storage_failure_does_not_create_a_document(self):
        service = DocumentService(storage=FakeStorage(fail_upload=True))
        with self.assertRaises(StorageError):
            service.upload(
                user=self.user,
                title="Report",
                description="",
                uploaded_file=uploaded_pdf(),
            )
        self.assertEqual(Document.objects.count(), 0)

    def test_storage_failure_during_update_keeps_the_original(self):
        document = self.upload()
        self.storage.fail_upload = True
        with self.assertRaises(StorageError):
            self.service.update(document.id, self.user, uploaded_file=uploaded_pdf("other.pdf"))
        document.refresh_from_db()
        self.assertEqual(document.original_filename, "report.pdf")
        self.assertIn(document.object_key, self.storage.objects)

    def test_database_failure_removes_the_stored_file(self):
        with patch.object(self.service.repository, "create", side_effect=IntegrityError("duplicate")):
            with self.assertRaises(DocumentPersistenceError):
                self.upload()
        self.assertEqual(self.storage.objects, {})
        self.assertEqual(Document.objects.count(), 0)

    def test_delete_storage_failure_is_retried_and_metadata_is_removed(self):
        document = self.upload()
        self.storage.fail_delete = True
        with patch("apps.dms.tasks.document_tasks.delete_stored_object.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                self.service.delete(document.id, self.user)
        delay.assert_called_once_with(document.object_key)
        self.assertFalse(Document.objects.filter(pk=document.id).exists())

    def test_duplicate_filenames_get_distinct_object_keys(self):
        first = self.upload("same.pdf", title="First")
        second = self.upload("same.pdf", title="Second")
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(first.original_filename, second.original_filename)
        self.assertNotEqual(first.object_key, second.object_key)
        self.assertEqual(len(self.storage.objects), 2)

    def test_path_traversal_filename_is_reduced_to_the_base_name(self):
        document = self.service.upload(
            user=self.user,
            title="Escaped",
            description="",
            uploaded_file=uploaded_pdf("../../etc/passwd.pdf"),
        )
        self.assertEqual(document.original_filename, "passwd.pdf")
        self.assertNotIn("..", document.object_key)

    def test_disallowed_and_mismatched_files_are_rejected(self):
        executable = uploaded_pdf("virus.exe", b"MZ")
        executable.content_type = "application/octet-stream"
        with self.assertRaises(DocumentValidationError):
            self.service.upload(user=self.user, title="Bad", description="", uploaded_file=executable)
        mismatched = uploaded_pdf("notes.pdf", b"not a pdf")
        with self.assertRaises(DocumentValidationError):
            self.service.upload(user=self.user, title="Bad", description="", uploaded_file=mismatched)
        self.assertEqual(Document.objects.count(), 0)

    def test_download_audits_without_storing_the_url(self):
        document = self.upload()
        payload = self.service.download(document.id, self.user)
        self.assertEqual(payload["filename"], "report.pdf")
        self.assertTrue(payload["url"].startswith("https://downloads.example/"))
        self.assertNotIn("object_key", payload)
        audit = AuditLog.objects.get(action=AuditLog.Action.DOWNLOADED)
        self.assertNotIn("url", audit.metadata)
        self.assertNotIn(document.object_key, audit.metadata.values())

    def test_processing_marks_a_verified_upload(self):
        document = self.upload()
        with patch("apps.dms.services.document_service.get_object_storage", return_value=self.storage):
            process_uploaded_document(str(document.id))
        document.refresh_from_db()
        self.assertEqual(document.processing_status, Document.ProcessingStatus.PROCESSED)

    def test_processing_marks_a_missing_object_failed(self):
        document = self.upload()
        self.storage.objects.pop(document.object_key)
        with patch("apps.dms.services.document_service.get_object_storage", return_value=self.storage):
            process_uploaded_document(str(document.id))
        document.refresh_from_db()
        self.assertEqual(document.processing_status, Document.ProcessingStatus.FAILED)
        self.assertNotIn(document.object_key, document.processing_error)
