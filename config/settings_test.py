import os

os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-enough-bytes-for-hmac")
os.environ.setdefault("DEBUG", "1")
os.environ["OTEL_ENABLED"] = "false"

from config.settings import *  # noqa: E402,F403

DEBUG = True
ALLOWED_HOSTS = ["*"]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
STATIC_ROOT.mkdir(exist_ok=True)
