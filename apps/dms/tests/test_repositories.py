from datetime import timedelta
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from apps.dms.repositories.document_repository import DocumentRepository
from apps.dms.tests.helpers import make_user


class DocumentRepositoryTests(TestCase):
    def setUp(self):
        self.repository = DocumentRepository()
        self.owner = make_user("owner", "Editor")
        self.other = make_user("other", "Viewer")

    def create(self, user, title, filename="notes.pdf", content_type="application/pdf"):
        return self.repository.create(
            title=title,
            description="",
            original_filename=filename,
            object_key=f"documents/{uuid4().hex}",
            content_type=content_type,
            file_size=12,
            uploaded_by=user,
        )

    def test_document_creation_and_retrieval(self):
        document = self.create(self.owner, "Budget")
        found = self.repository.get_by_id(document.id)
        self.assertEqual(found.title, "Budget")
        self.assertEqual(found.uploaded_by_id, self.owner.id)
        self.assertIsNone(self.repository.get_by_id(uuid4()))
        self.assertIsNone(self.repository.get_by_id("not-a-uuid"))

    def test_filtering(self):
        older = self.create(self.owner, "Alpha report", filename="alpha.pdf")
        newer = self.create(self.other, "Beta sheet", filename="beta.xlsx", content_type="application/vnd.ms-excel")
        self.repository.update(older, created_at=timezone.now() - timedelta(days=10))
        older.refresh_from_db()

        self.assertEqual(list(self.repository.filtered(title="alpha")), [older])
        self.assertEqual(list(self.repository.filtered(original_filename="BETA")), [newer])
        self.assertEqual(list(self.repository.filtered(content_type="application/pdf")), [older])
        self.assertEqual(
            list(self.repository.filtered(created_before=timezone.now() - timedelta(days=1))),
            [older],
        )
        self.assertEqual(list(self.repository.filtered(created_after=timezone.now() - timedelta(days=1))), [newer])
