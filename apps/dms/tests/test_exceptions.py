from django.test import SimpleTestCase
from rest_framework.exceptions import NotAuthenticated, PermissionDenied

from apps.accounts.exceptions import AccountError
from apps.dms.exceptions import (
    DocumentNotFound,
    DocumentPersistenceError,
    DocumentValidationError,
    StorageError,
)
from apps.exceptions import _HTTP_STATUS_REGISTRY
from config.exceptions import api_exception_handler


class ExceptionHandlerTests(SimpleTestCase):
    def test_each_custom_exception_returns_its_status_and_detail(self):
        cases = [
            (DocumentNotFound(), 404, "Document not found."),
            (DocumentValidationError("Title is required."), 400, "Title is required."),
            (AccountError("Role must be Admin, Editor, or Viewer."), 400, "Role must be Admin, Editor, or Viewer."),
            (DocumentPersistenceError(), 500, "The document could not be saved."),
            (StorageError("Object storage is not configured."), 503, "Object storage is unavailable."),
            (StorageError("Stored object was not found.", not_found=True), 404, "Document file is unavailable."),
        ]
        for exc, code, detail in cases:
            with self.subTest(exc=type(exc).__name__, code=code):
                response = api_exception_handler(exc, {})
                self.assertEqual(response.status_code, code)
                self.assertEqual(response.data, {"detail": detail})
                registered = _HTTP_STATUS_REGISTRY[type(exc)]
                self.assertEqual(registered, 503 if getattr(exc, "not_found", False) else code)

    def test_drf_exceptions_keep_their_status_codes(self):
        unauthenticated = api_exception_handler(NotAuthenticated(), {})
        forbidden = api_exception_handler(PermissionDenied(), {})
        self.assertEqual(unauthenticated.status_code, 401)
        self.assertEqual(forbidden.status_code, 403)

    def test_unexpected_exception_returns_generic_500(self):
        response = api_exception_handler(RuntimeError("database password"), {})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.data, {"detail": "A server error occurred."})
