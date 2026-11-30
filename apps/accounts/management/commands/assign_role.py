from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.roles import ROLE_NAMES, ensure_roles, set_user_role


class Command(BaseCommand):
    help = "Assign the Admin, Editor, or Viewer role to an existing user."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("role", choices=ROLE_NAMES)

    def handle(self, *args, **options):
        ensure_roles()
        username = options["username"]
        role = options["role"]
        try:
            user = get_user_model().objects.get(username=username)
        except get_user_model().DoesNotExist as exc:
            raise CommandError(f"User {username} does not exist.") from exc
        if user.is_superuser:
            self.stdout.write(self.style.WARNING("Superusers already have full access. No role change was made."))
            return
        set_user_role(user, role)
        self.stdout.write(self.style.SUCCESS(f"{username} is now {role}."))
