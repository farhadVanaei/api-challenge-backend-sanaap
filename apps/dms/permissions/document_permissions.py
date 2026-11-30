from rest_framework.permissions import BasePermission

from config.telemetry import span

VIEW_DOCUMENT = "dms.view_document"
ADD_DOCUMENT = "dms.add_document"
CHANGE_DOCUMENT = "dms.change_document"
DELETE_DOCUMENT = "dms.delete_document"
VIEW_AUDIT = "dms.view_auditlog"


def user_can_view_documents(user) -> bool:
    return bool(getattr(user, "is_authenticated", False) and user.has_perm(VIEW_DOCUMENT))


class DocumentPermission(BasePermission):
    message = "You do not have permission to perform this action."
    action_permissions = {
        "list": VIEW_DOCUMENT,
        "retrieve": VIEW_DOCUMENT,
        "download": VIEW_DOCUMENT,
        "create": ADD_DOCUMENT,
        "partial_update": CHANGE_DOCUMENT,
        "destroy": DELETE_DOCUMENT,
    }

    def has_permission(self, request, view) -> bool:
        permission = self.action_permissions.get(getattr(view, "action", None), "unknown")
        with span("RBAC permission check", {"auth.permission": permission}):
            user = request.user
            if not getattr(user, "is_authenticated", False):
                return False
            if permission == "unknown":
                return False
            return user.has_perm(permission)


class AuditLogPermission(BasePermission):
    message = "You do not have permission to view audit logs."

    def has_permission(self, request, view) -> bool:
        with span("RBAC permission check", {"auth.permission": VIEW_AUDIT}):
            user = request.user
            return bool(getattr(user, "is_authenticated", False) and user.has_perm(VIEW_AUDIT))
