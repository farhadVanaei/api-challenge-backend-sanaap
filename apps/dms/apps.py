from django.apps import AppConfig


class DmsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.dms"
    label = "dms"
    verbose_name = "Document management"

    def ready(self) -> None:
        from django.db.models.signals import post_migrate

        from apps.accounts.roles import ensure_roles

        post_migrate.connect(ensure_roles, sender=self, dispatch_uid="dms.ensure_roles")
        import config.schema  # noqa: F401
        from config.celery import app as celery_app

        celery_app.set_default()
        import apps.dms.tasks.document_tasks  # noqa: F401
        from config.telemetry import setup_telemetry

        setup_telemetry()
