from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode

from fastapi import Request, Response

from .config import Settings, get_settings
from .i18n import LOCALE_COOKIE, resolve_locale

CSRF_COOKIE = "gymlog_csrf"
CSRF_MAX_AGE = 60 * 10
SESSION_COOKIE = "session_token"
LOCALE_MAX_AGE = 60 * 60 * 24 * 365


def new_token(byte_length: int = 32) -> str:
    return secrets.token_urlsafe(byte_length)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_equal(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def hash_identifier(secret: str, value: str) -> str:
    normalized = value.strip().lower()
    return hmac.new(secret.encode("utf-8"), normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def safe_next(value: str | None, fallback: str = "/") -> str:
    if not value:
        return fallback
    trimmed = value.strip()
    if not trimmed or len(trimmed) > 500:
        return fallback
    if not trimmed.startswith("/") or trimmed.startswith("//"):
        return fallback
    if "\\" in trimmed or re.search(r"[\x00-\x1f\x7f]", trimmed):
        return fallback
    # Build a local URL and compare origins rather than trusting a parser.
    from urllib.parse import urljoin, urlsplit

    base = "https://gymlog.invalid"
    parsed = urlsplit(urljoin(base, trimmed))
    base_parsed = urlsplit(base)
    if (parsed.scheme, parsed.netloc) != (base_parsed.scheme, base_parsed.netloc):
        return fallback
    return parsed.path + (f"?{parsed.query}" if parsed.query else "") + (
        f"#{parsed.fragment}" if parsed.fragment else ""
    )


def client_ip(request: Request) -> str:
    value = (
        request.headers.get("cf-connecting-ip")
        or (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        or request.headers.get("x-real-ip")
        or "unknown"
    )
    return value[:100]


def same_origin(request: Request, settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site and fetch_site not in ("same-origin", "none"):
        return False
    origin = request.headers.get("origin")
    if not origin or origin == "null":
        return True
    try:
        return origin.rstrip("/") == settings.base_url
    except Exception:
        return False


def current_path(request: Request) -> str:
    path = request.url.path
    return f"{path}?{request.url.query}" if request.url.query else path


def request_locale(request: Request, explicit: str | None = None) -> str:
    return resolve_locale(
        explicit=explicit or request.query_params.get("lang"),
        cookie=request.cookies.get(LOCALE_COOKIE),
        accept_language=request.headers.get("accept-language"),
    )


def set_locale_cookie(response: Response, locale: str, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    response.set_cookie(
        LOCALE_COOKIE,
        locale,
        max_age=LOCALE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
    )


def csrf_token() -> str:
    return new_token(32)


def set_csrf_cookie(response: Response, token: str, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=CSRF_MAX_AGE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
    )


def issue_csrf(request: Request, response: Response, settings: Settings | None = None) -> str:
    token = csrf_token()
    set_csrf_cookie(response, token, settings)
    return token


def csrf_valid(request: Request, form_token: str | None) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE)
    return bool(cookie_token and form_token and constant_time_equal(cookie_token, form_token))


def set_session_cookie(
    response: Response, token: str, settings: Settings | None = None, max_age: int | None = None
) -> None:
    settings = settings or get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age if max_age is not None else settings.session_ttl_seconds,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
    )


def clear_session_cookie(response: Response, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
    )


def sign_oauth_query(query: str, secret: str | None = None) -> str:
    """Sign the authorization query carried through the sign-in/consent pages."""
    settings = get_settings()
    secret = secret or settings.better_auth_secret
    pairs = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k not in ("sig", "lang_override")]
    pairs.sort()
    canonical = urlencode(pairs)
    digest = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_signed_oauth_query(query: str, secret: str | None = None) -> bool:
    settings = get_settings()
    secret = secret or settings.better_auth_secret
    pairs = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k not in ("sig", "lang_override")]
    raw_sig = ""
    for key, value in parse_qsl(query, keep_blank_values=True):
        if key == "sig":
            raw_sig = value
    pairs = [(k, v) for k, v in pairs]
    pairs.sort()
    canonical = urlencode(pairs)
    digest = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return bool(raw_sig and constant_time_equal(raw_sig, expected))


def with_signed_query(query: str, secret: str | None = None) -> str:
    signature = sign_oauth_query(query, secret)
    return f"{query}&sig={signature}" if query else f"sig={signature}"


def password_hash_format() -> None:
    return None


def utcnow() -> datetime:
    return datetime.now(UTC)
