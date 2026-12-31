"""Security headers, CORS and cookie-session authentication middleware.

Add to ``MIDDLEWARE`` (see the final report for exact lines):

    "apps.accounts.middleware.SecurityHeadersMiddleware",   # first
    ...
    "apps.accounts.middleware.SessionAuthMiddleware",        # after AuthenticationMiddleware
"""

from __future__ import annotations

from functools import wraps

from django.conf import settings
from django.http import HttpResponse

CSP = (
    "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'"
)
# Django admin ships its own scripts and styles; public API pages stay locked down.
ADMIN_CSP = (
    "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; "
    "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'self'"
)
PERMISSIONS_POLICY = (
    "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), "
    "microphone=(), payment=(), usb=()"
)


def _base_url() -> str:
    return str(getattr(settings, "PUBLIC_BASE_URL", "http://localhost:8000") or "http://localhost:8000").rstrip("/")


def _app_origin() -> str:
    return str(getattr(settings, "APP_ORIGIN", "") or "").rstrip("/")


_RETIRED_ADMIN_PREFIXES = (
    "/admin/panel",
    "/admin/users",
    "/admin/oauth-clients",
    "/admin/csrf",
    "/admin/bootstrap",
    "/admin/seed-exercises",
)


def _admin_csp_applies(path: str) -> bool:
    return path.startswith("/admin/") and not path.startswith(_RETIRED_ADMIN_PREFIXES)


def add_security_headers(response, *, path: str = ""):
    response["Content-Security-Policy"] = ADMIN_CSP if _admin_csp_applies(path) else CSP
    response["X-Frame-Options"] = "DENY"
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    response["Permissions-Policy"] = PERMISSIONS_POLICY
    response["Cache-Control"] = "no-store"
    if _base_url().startswith("https://"):
        response["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if path.startswith("/account") or path == "/admin" or path.startswith("/admin/"):
        response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    return response


def security_headers_view(view):
    """Decorator ensuring our views carry security headers even without middleware."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        return add_security_headers(response, path=request.path)

    return wrapped


def _append_vary(response, value: str) -> None:
    existing = response.get("Vary", "")
    tokens = [part.strip() for part in existing.split(",") if part.strip()]
    if value not in tokens:
        tokens.append(value)
    response["Vary"] = ", ".join(tokens)


def _add_cors(response, allowed_origin: str):
    _append_vary(response, "Origin")
    if allowed_origin:
        response["Access-Control-Allow-Origin"] = allowed_origin
        response["Access-Control-Allow-Methods"] = "GET, POST, PATCH, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response["Access-Control-Max-Age"] = "86400"
    return response


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = (request.headers.get("Origin") or "").strip()
        allowed_origin = ""
        app_origin = _app_origin()
        if origin and app_origin and origin.rstrip("/").lower() == app_origin.lower():
            allowed_origin = app_origin
        cors_path = (
            request.path.startswith("/api/sync")
            or request.path.startswith("/api/auth/spa/")
            or request.path.startswith("/api/catalog")
        )
        if cors_path and request.method == "OPTIONS":
            response = HttpResponse(status=204)
            _add_cors(response, allowed_origin)
            return add_security_headers(response, path=request.path)
        response = self.get_response(request)
        if cors_path:
            _add_cors(response, allowed_origin)
        return add_security_headers(response, path=request.path)


class SessionAuthMiddleware:
    """Populate request.user from the public ``session_token`` cookie."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.contrib.auth.models import AnonymousUser

        from . import services
        from .security import SESSION_COOKIE

        raw = request.COOKIES.get(SESSION_COOKIE, "")
        if raw:
            session, user = services.get_session_user(raw)
            if session is not None and user is not None and services.user_may_sign_in(user):
                request.account_session = session
                request.account_user = user
                request.user = user
                request._cached_user = user
            else:
                request.account_session = None
                request.account_user = None
                existing = getattr(request, "user", None)
                if not getattr(existing, "is_authenticated", False):
                    request.user = AnonymousUser()
                    request._cached_user = request.user
        elif not hasattr(request, "user"):
            request.user = AnonymousUser()
            request._cached_user = request.user
        return self.get_response(request)
