import os

# Test settings always provide throwaway secrets/hosts; settings.py fails
# closed when DEBUG=0 and production secrets are missing or placeholders.
if not os.environ.get("DJANGO_SECRET_KEY"):
    os.environ["DJANGO_SECRET_KEY"] = "test-secret-key-for-pytest-only-0123456789"
if not os.environ.get("BETTER_AUTH_SECRET"):
    os.environ["BETTER_AUTH_SECRET"] = "test-better-auth-secret-for-pytest-only-0123456789"
if not os.environ.get("ALLOWED_HOSTS"):
    os.environ["ALLOWED_HOSTS"] = "localhost,127.0.0.1,testserver"

from .settings import *  # noqa: E402,F401,F403

# Tests run collectstatic-less and need the Django test client host.
if "testserver" not in ALLOWED_HOSTS:  # noqa: F405
    ALLOWED_HOSTS = [*ALLOWED_HOSTS, "testserver"]  # noqa: F405

# Tests do not run collectstatic; URL rendering must not require a manifest.
STORAGES = {
    **STORAGES,  # noqa: F405
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
MIDDLEWARE = [m for m in MIDDLEWARE if m != "whitenoise.middleware.WhiteNoiseMiddleware"]  # noqa: F405
