from apps.dms.exceptions import StorageError
from apps.dms.storage.base import ObjectStorage


class FakeStorage(ObjectStorage):
    def __init__(self, *, fail_upload=False, fail_delete=False):
        self.objects = {}
        self.deleted = []
        self.fail_upload = fail_upload
        self.fail_delete = fail_delete

    def ensure_bucket(self):
        return None

    def upload(self, object_key, file_obj, size, content_type):
        if self.fail_upload:
            raise StorageError("Object storage is unavailable.")
        file_obj.seek(0)
        payload = file_obj.read()
        if len(payload) != size:
            raise StorageError("Object storage is unavailable.")
        self.objects[object_key] = payload

    def delete(self, object_key):
        if self.fail_delete:
            raise StorageError("Object storage is unavailable.")
        self.deleted.append(object_key)
        self.objects.pop(object_key, None)

    def stat_size(self, object_key):
        if object_key not in self.objects:
            raise StorageError("Stored object was not found.", not_found=True)
        return len(self.objects[object_key])

    def presigned_download_url(self, object_key, filename):
        self.stat_size(object_key)
        return f"https://downloads.example/signed/{filename}"
