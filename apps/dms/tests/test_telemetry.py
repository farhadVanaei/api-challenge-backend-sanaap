import logging
from io import BytesIO
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import TestCase
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from apps.dms.services.document_service import DocumentService
from apps.dms.services.minio_storage import MinioStorage
from apps.dms.tasks.document_tasks import process_uploaded_document
from apps.dms.tests.fakes import FakeStorage
from apps.dms.tests.helpers import make_user, uploaded_pdf
from config import telemetry
from config.telemetry import TraceContextFilter, reset_telemetry, setup_telemetry, span


class TelemetryTests(TestCase):
    def setUp(self):
        self.exporter = InMemorySpanExporter()
        setup_telemetry(force=True, span_exporter=self.exporter)

    def tearDown(self):
        reset_telemetry()

    def test_upload_span_contains_storage_repository_and_audit_children(self):
        user = make_user("tracer", "Editor")
        service = DocumentService(storage=FakeStorage())
        with span("POST /api/documents/"):
            with patch.object(service, "_enqueue_processing"):
                with self.captureOnCommitCallbacks(execute=True):
                    service.upload(user=user, title="Traced", description="", uploaded_file=uploaded_pdf())
        names = self._names()
        self.assertIn("DocumentService.upload_document", names)
        self.assertIn("DocumentRepository.create", names)
        self.assertIn("AuditRepository.create", names)
        self.assertIn("WebSocket.publish", names)
        upload = self._span("DocumentService.upload_document")
        self.assertEqual(upload.attributes["document.operation"], "upload")
        self.assertEqual(upload.attributes["document.content_type"], "application/pdf")
        self.assertNotIn("http.url", upload.attributes)
        parent = self._span("POST /api/documents/")
        self.assertEqual(upload.context.trace_id, parent.context.trace_id)
        self.assertEqual(upload.parent.span_id, parent.context.span_id)

    def test_minio_upload_span_records_provider_and_size(self):
        storage = MinioStorage()
        storage._ready = True
        storage.client = Mock()
        storage.upload(f"documents/{uuid4().hex}", BytesIO(b"%PDF"), 4, "application/pdf")
        uploaded = self._span("MinIO.upload_file")
        self.assertEqual(uploaded.attributes["storage.provider"], "minio")
        self.assertEqual(uploaded.attributes["document.size_bytes"], 4)

    def test_http_request_creates_a_server_span(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        server_spans = [item for item in self.exporter.get_finished_spans() if item.kind.name == "SERVER"]
        self.assertTrue(server_spans)

    def test_postgres_instrumentation_is_active(self):
        from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

        self.assertTrue(PsycopgInstrumentor().is_instrumented_by_opentelemetry)

    def test_celery_task_keeps_the_request_trace(self):
        with span("POST /api/documents/"):
            process_uploaded_document.delay(str(uuid4()))
        request = self._span("POST /api/documents/")
        related = [
            item
            for item in self.exporter.get_finished_spans()
            if item.context.trace_id == request.context.trace_id and item.name != "POST /api/documents/"
        ]
        self.assertTrue(any(item.name == "DocumentService.verify_stored_document" for item in related))

    def test_span_records_an_exception(self):
        with self.assertRaises(RuntimeError):
            with span("DocumentService.upload_document"):
                raise RuntimeError("storage failed")
        failed = self._span("DocumentService.upload_document")
        self.assertEqual(failed.status.status_code, StatusCode.ERROR)
        self.assertTrue(failed.events)

    def test_log_record_includes_the_trace_id(self):
        app_logger = logging.getLogger("apps.telemetry.test")
        app_logger.addFilter(TraceContextFilter())
        with self.assertLogs("apps.telemetry.test", level="INFO") as captured:
            with span("DocumentService.upload_document"):
                app_logger.info("upload started")
        trace_id = format(self._span("DocumentService.upload_document").context.trace_id, "032x")
        self.assertEqual(captured.records[0].otelTraceID, trace_id)
        self.assertNotEqual(captured.records[0].otelSpanID, "-")

    def test_disabled_telemetry_does_not_break_work(self):
        telemetry._enabled = False
        user = make_user("quiet", "Editor")
        document = DocumentService(storage=FakeStorage()).upload(
            user=user,
            title="Quiet",
            description="",
            uploaded_file=uploaded_pdf(),
        )
        self.assertEqual(document.title, "Quiet")

    def _names(self):
        return [item.name for item in self.exporter.get_finished_spans()]

    def _span(self, name):
        matches = [item for item in self.exporter.get_finished_spans() if item.name == name]
        self.assertTrue(matches, self._names())
        return matches[-1]
