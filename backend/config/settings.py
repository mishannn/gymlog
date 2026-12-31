import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name) or default)
    except ValueError:
        return default


def _database_url() -> str:
    value = _env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'gymlog.db'}")
    value = value.replace("postgres://", "postgresql://", 1)
    value = value.replace("sqlite+aiosqlite://", "sqlite://", 1)
    return value


def _is_build_or_check_command() -> bool:
    argv = sys.argv
    if not argv or Path(argv[0]).name != "manage.py" or len(argv) < 2:
        return False
    return argv[1] in {"check", "collectstatic", "makemigrations", "showmigrations"}


def _effective_secret(name: str, value: str) -> str:
    if DEBUG or _is_build_or_check_command():
        return value or "dev-only-change-me-at-least-32-characters"
    if (
        not value
        or len(value) < 32
        or value.startswith(("replace-with", "dev-only-change", "change-me"))
    ):
        raise ImproperlyConfigured(
            f"{name} must be set to a strong random value of at least 32 characters when DJANGO_DEBUG=0."
        )
    return value


DEBUG = _env("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = _effective_secret("DJANGO_SECRET_KEY", _env("DJANGO_SECRET_KEY"))
ALLOWED_HOSTS = [
    value.strip()
    for value in _env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if value.strip()
]
if not DEBUG and not _is_build_or_check_command() and not ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS must not be empty when DJANGO_DEBUG=0.")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "apps.common",
    "apps.accounts",
    "apps.oauth",
    "apps.training",
    "apps.nutrition",
    "apps.sync_api",
    "apps.catalog_api",
    "apps.mcp_api",
    "apps.web",
]

MIDDLEWARE = [
    "apps.accounts.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.SessionAuthMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": dj_database_url.parse(
        _database_url(),
        conn_max_age=_env_int("DB_CONN_MAX_AGE", 60),
        conn_health_checks=True,
    )
}

AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "apps.accounts.hashers.GoArgon2idHasher",
    "apps.accounts.hashers.LegacyBetterAuthScryptHasher",
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("ru", "Russian")]
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
WHITENOISE_MANIFEST_STRICT = False
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Public contract settings. Keep the existing deployment variable names.
PUBLIC_BASE_URL = _env("BETTER_AUTH_URL", "http://localhost:8000").rstrip("/") or "http://localhost:8000"
APP_ORIGIN = _env("APP_ORIGIN", "http://localhost:5173").rstrip("/") or "http://localhost:5173"
APP_HOME_URL = _env("APP_HOME_URL") or APP_ORIGIN
BETTER_AUTH_SECRET = _effective_secret(
    "BETTER_AUTH_SECRET", _env("BETTER_AUTH_SECRET")
)
SESSION_TTL_SECONDS = _env_int("SESSION_TTL_SECONDS", 7 * 24 * 60 * 60)
ACCESS_TOKEN_TTL_SECONDS = _env_int("ACCESS_TOKEN_TTL_SECONDS", 60 * 60)
REFRESH_TOKEN_TTL_SECONDS = _env_int("REFRESH_TOKEN_TTL_SECONDS", 30 * 24 * 60 * 60)
MAX_SYNC_PAYLOAD_BYTES = max(1024, _env_int("MAX_SYNC_PAYLOAD_BYTES", 8 * 1024 * 1024))
MCP_RATE_LIMIT_PER_MINUTE = _env_int("MCP_RATE_LIMIT_PER_MINUTE", 300)
MCP_RATE_LIMIT_WINDOW_SECONDS = max(
    1, _env_int("MCP_RATE_LIMIT_WINDOW_SECONDS", 60)
)
DATA_UPLOAD_MAX_MEMORY_SIZE = max(8 * 1024 * 1024, MAX_SYNC_PAYLOAD_BYTES + 65536)
DATA_UPLOAD_MAX_NUMBER_FIELDS = _env_int("DATA_UPLOAD_MAX_NUMBER_FIELDS", 10000)


def _origin(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme in ("http", "https") and parts.netloc:
        return f"{parts.scheme}://{parts.netloc}"
    return ""


CSRF_TRUSTED_ORIGINS = list(
    {
        origin
        for origin in (_origin(PUBLIC_BASE_URL), _origin(APP_ORIGIN))
        if origin
    }
)

SESSION_COOKIE_NAME = "gymlog_admin_session"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = PUBLIC_BASE_URL.startswith("https://")
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = PUBLIC_BASE_URL.startswith("https://")
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Comma-separated reverse-proxy IPs/CIDRs trusted for client IP headers.
# Empty keeps accounts.security defaults (loopback and private networks).
TRUSTED_PROXY_IPS = _env("TRUSTED_PROXY_IPS")
SECURE_HSTS_SECONDS = 31_536_000 if PUBLIC_BASE_URL.startswith("https://") else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = PUBLIC_BASE_URL.startswith("https://")
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "no-referrer"
