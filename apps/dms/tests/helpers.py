from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.roles import ensure_roles, set_user_role

PASSWORD = "pass-word-123"


def make_user(username: str, role: str, password: str = PASSWORD):
    ensure_roles()
    user = get_user_model().objects.create_user(username=username, password=password)
    set_user_role(user, role)
    return get_user_model().objects.get(pk=user.pk)


def auth_client(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def uploaded_pdf(name: str = "report.pdf", content: bytes = b"%PDF-1.4\n") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content, content_type="application/pdf")
