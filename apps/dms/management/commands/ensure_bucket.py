import time

from django.core.management.base import BaseCommand, CommandError

from apps.dms.exceptions import StorageError
from apps.dms.services.minio_storage import MinioStorage


class Command(BaseCommand):
    help = "Create the private MinIO bucket if it does not already exist."

    def handle(self, *args, **options):
        last_error = None
        for attempt in range(1, 11):
            try:
                MinioStorage().ensure_bucket()
            except StorageError as exc:
                last_error = exc
                self.stderr.write(f"Waiting for object storage ({attempt}/10).")
                time.sleep(2)
            else:
                self.stdout.write(self.style.SUCCESS("Object storage bucket is ready."))
                return
        raise CommandError("Object storage is unavailable." if last_error is None else str(last_error))
