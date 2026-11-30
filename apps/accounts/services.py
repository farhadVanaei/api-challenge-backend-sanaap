import logging

from django.contrib.auth import get_user_model
from django.db import IntegrityError

from apps.accounts.exceptions import AccountError
from apps.accounts.roles import ROLE_NAMES, ensure_roles, set_user_role

logger = logging.getLogger(__name__)
User = get_user_model()


def list_users():
    return User.objects.prefetch_related("groups").order_by("username")


def get_user(user_id):
    try:
        parsed = int(user_id)
    except (TypeError, ValueError):
        return None
    return list_users().filter(pk=parsed).first()


def create_user(*, username: str, password: str, email: str = "", role: str):
    if role not in ROLE_NAMES:
        logger.warning("User creation rejected for user=%s: invalid role", username)
        raise AccountError("Role must be Admin, Editor, or Viewer.")
    ensure_roles()
    user = User(username=username, email=email or "")
    user.set_password(password)
    try:
        user.save()
    except IntegrityError as exc:
        logger.warning("User creation rejected for user=%s: username already exists", username)
        raise AccountError("A user with this username already exists.") from exc
    set_user_role(user, role)
    logger.info("Created user=%s role=%s", username, role)
    return get_user(user.pk)


def update_user(user, *, email=None, is_active=None):
    fields = []
    if email is not None:
        user.email = email
        fields.append("email")
    if is_active is not None:
        user.is_active = is_active
        fields.append("is_active")
    if fields:
        user.save(update_fields=fields)
        logger.info("Updated user=%s fields=%s", user.username, ",".join(fields))
    return user
