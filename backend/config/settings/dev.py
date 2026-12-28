import os

from .base import *  # noqa: F403

DEBUG = True
SECRET_KEY = (
    os.environ.get("DJANGO_SECRET_KEY") or "dev-only-insecure-key-0123456789abcdef0123456789"
)
ALLOWED_HOSTS = ["*"]

# Fast hashing for tests/dev only
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

MIDDLEWARE = [m for m in MIDDLEWARE if "whitenoise" not in m]  # noqa: F405
