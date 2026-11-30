from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.dms.views.document_view import AuditLogViewSet, DocumentViewSet

router = DefaultRouter()
router.register("documents", DocumentViewSet, basename="document")
router.register("audit-logs", AuditLogViewSet, basename="audit-log")

urlpatterns = [
    path("", include(router.urls)),
]
