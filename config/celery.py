import os

from celery.signals import worker_process_init

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("config")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@worker_process_init.connect
def _configure_worker_telemetry(**kwargs):
    # Prefork children need their own exporter threads.
    from config.telemetry import setup_telemetry

    setup_telemetry(force=True)
