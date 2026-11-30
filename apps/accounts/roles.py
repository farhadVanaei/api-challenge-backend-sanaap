import logging

from apps.accounts.exceptions import AccountError

logger = logging.getLogger(__name__)

ADMIN = "Admin"
EDITOR = "Editor"
VIEWER = "Viewer"
ROLE_NAMES = (ADMIN, EDITOR, VIEWER)

_DOCUMENT_CODENAMES = {
    ADMIN: ["view_document", "add_document", "change_document", "delete_document"],
    EDITOR: ["view_document", "add_document", "change_document"],
    VIEWER: ["view_document"],
}


def ensure_roles(**kwargs) -> None:
    from django.contrib.auth.models import Group, Permission
    from django.contrib.contenttypes.models import ContentType

    from apps.dms.models.audit import AuditLog
    from apps.dms.models.document import Document

    document_type = ContentType.objects.get_for_model(Document)
    audit_type = ContentType.objects.get_for_model(AuditLog)
    user_type = ContentType.objects.get(app_label="auth", model="user")

    def collect(content_type, codenames):
        found = list(Permission.objects.filter(content_type=content_type, codename__in=codenames))
        missing = set(codenames) - {item.codename for item in found}
        if missing:
            raise RuntimeError(
                f"Missing permissions {sorted(missing)} for {content_type.app_label}.{content_type.model}."
            )
        return found

    mapping = {
        ADMIN: [
            *collect(document_type, _DOCUMENT_CODENAMES[ADMIN]),
            *collect(audit_type, ["view_auditlog"]),
            *collect(user_type, ["add_user", "change_user", "view_user"]),
        ],
        EDITOR: collect(document_type, _DOCUMENT_CODENAMES[EDITOR]),
        VIEWER: collect(document_type, _DOCUMENT_CODENAMES[VIEWER]),
    }
    for name, permissions in mapping.items():
        group, _created = Group.objects.get_or_create(name=name)
        group.permissions.set(permissions)


def set_user_role(user, role: str):
    if user.is_superuser:
        logger.warning("Role assignment rejected for superuser user=%s", user.username)
        raise AccountError("Superuser accounts are managed outside role assignment.")
    if role not in ROLE_NAMES:
        logger.warning("Role assignment rejected for user=%s: invalid role", user.username)
        raise AccountError("Role must be Admin, Editor, or Viewer.")
    ensure_roles()
    from django.contrib.auth.models import Group

    user.groups.set([Group.objects.get(name=role)])
    logger.info("Assigned role=%s user=%s", role, user.username)
    return user
