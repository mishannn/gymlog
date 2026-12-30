"""Security primitives ported from the Go backend: tokens, CSRF, cookies, same-origin."""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import hmac
import os
import unicodedata
from urllib.parse import quote_plus, unquote_plus, urlsplit

from django.conf import settings

CSRF_COOKIE = "gymlog_csrf"
CSRF_MAX_AGE = 60 * 10
SESSION_COOKIE = "session_token"
LOCALE_COOKIE = "gymlog_locale"
LOCALE_MAX_AGE = 60 * 60 * 24 * 365


def new_token(byte_length: int = 32) -> str:
    return base64.urlsafe_b64encode(os.urandom(byte_length)).decode("ascii").rstrip("=")


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_equal(left: str, right: str) -> bool:
    if left is None or right is None:
        return False
    left_b = str(left).encode("utf-8")
    right_b = str(right).encode("utf-8")
    if len(left_b) != len(right_b):
        return False
    return hmac.compare_digest(left_b, right_b)


def hash_identifier(secret: str, value: str) -> str:
    normalized = str(value).strip().lower()
    mac = hmac.new(str(secret).encode("utf-8"), normalized.encode("utf-8"), hashlib.sha256)
    return mac.hexdigest()


def _base_url() -> str:
    return str(getattr(settings, "PUBLIC_BASE_URL", "http://localhost:8000") or "http://localhost:8000").rstrip("/")


def secure_cookies() -> bool:
    return _base_url().startswith("https://")


def safe_next(value: str | None, fallback: str = "/") -> str:
    if value is None:
        return fallback
    trimmed = str(value).strip()
    if not trimmed or len(trimmed.encode("utf-8")) > 500:
        return fallback
    if not trimmed.startswith("/") or trimmed.startswith("//"):
        return fallback
    if "\\" in trimmed:
        return fallback
    for ch in trimmed:
        code = ord(ch)
        if code <= 0x1F or code == 0x7F or ch == "\ufffd":
            return fallback
    if "\n" in trimmed or "\r" in trimmed:
        return fallback
    try:
        parsed = urlsplit(trimmed)
    except ValueError:
        return fallback
    if parsed.scheme or parsed.netloc:
        return fallback
    return trimmed


def client_ip(request) -> str:
    headers = getattr(request, "headers", None)
    if headers is not None:
        value = (headers.get("CF-Connecting-IP") or "").strip()
        xff = headers.get("X-Forwarded-For") or ""
        real_ip = headers.get("X-Real-IP") or ""
    else:
        meta = getattr(request, "META", {}) or {}
        value = (meta.get("HTTP_CF_CONNECTING_IP") or "").strip()
        xff = meta.get("HTTP_X_FORWARDED_FOR") or ""
        real_ip = meta.get("HTTP_X_REAL_IP") or ""
    if not value and xff:
        value = xff.split(",", 1)[0].strip()
    if not value:
        value = real_ip.strip()
    if not value:
        value = "unknown"
    if len(value) > 100:
        value = value[:100]
    return value


def same_origin(request, base_url: str | None = None) -> bool:
    fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip()
    if fetch_site and fetch_site not in ("same-origin", "none"):
        return False
    origin = (request.headers.get("Origin") or "").strip()
    if not origin or origin == "null":
        return True
    base = (base_url if base_url is not None else _base_url()).rstrip("/")
    return origin.rstrip("/") == base


def current_path(request) -> str:
    raw_query = request.META.get("QUERY_STRING", "")
    path = request.path
    if raw_query:
        return path + "?" + raw_query
    return path


def parse_query_pairs(raw: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if not raw:
        return pairs
    for part in raw.split("&"):
        if not part:
            continue
        key, sep, value = part.partition("=")
        if not sep:
            value = ""
        try:
            decoded_key = unquote_plus(key)
        except Exception:
            decoded_key = key
        try:
            decoded_value = unquote_plus(value)
        except Exception:
            decoded_value = value
        pairs.append((decoded_key, decoded_value))
    return pairs


def encode_pairs(pairs: list[tuple[str, str]]) -> str:
    parts: list[str] = []
    for key, value in pairs:
        parts.append(
            quote_plus(str(key), safe="")
            + "="
            + quote_plus(str(value), safe="")
        )
    return "&".join(parts)


def oauth_query_from_sign_in_query(raw_query: str) -> str:
    allowed = {
        "client_id",
        "redirect_uri",
        "response_type",
        "scope",
        "state",
        "code_challenge",
        "code_challenge_method",
        "resource",
        "prompt",
        "lang",
    }
    pairs = parse_query_pairs(raw_query)
    has_client = any(key == "client_id" for key, _value in pairs)
    if not has_client:
        return ""
    filtered = [(key, value) for key, value in pairs if key in allowed]
    return encode_pairs(filtered)


def links_for(locale: str, oauth_query: str, next_path: str) -> tuple[str, str]:
    register = [("lang", locale)]
    sign_in = [("lang", locale)]
    if oauth_query:
        register.append(("oauth_query", oauth_query))
        sign_in.append(("oauth_query", oauth_query))
    if next_path:
        register.append(("next", next_path))
        sign_in.append(("next", next_path))
    return "/register?" + encode_pairs(register), "/sign-in?" + encode_pairs(sign_in)


def locale_href(path: str, locale: str) -> str:
    if not path:
        path = "/"
    path_part, _sep, query = path.partition("?")
    if not path_part:
        path_part = "/"
    pairs = [(k, v) for k, v in parse_query_pairs(query) if k != "lang"]
    pairs.append(("lang", locale))
    return path_part + "?" + encode_pairs(pairs)


def switch_locale_href(locale: str, current: str) -> str:
    return locale_href(current or "/", "en" if locale == "ru" else "ru")


def csrf_token() -> str:
    return new_token(32)


def set_csrf_cookie(response, token: str) -> None:
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=CSRF_MAX_AGE,
        path="/",
        httponly=True,
        samesite="Lax",
        secure=secure_cookies(),
    )


def issue_csrf(response) -> str:
    token = csrf_token()
    set_csrf_cookie(response, token)
    return token


def csrf_valid(request, form_token: str | None) -> bool:
    if not form_token:
        return False
    cookie = request.COOKIES.get(CSRF_COOKIE, "")
    if not cookie:
        return False
    return constant_time_equal(cookie, form_token)


def set_session_cookie(response, token: str, max_age: int | None = None) -> None:
    if max_age is None:
        try:
            max_age = int(getattr(settings, "SESSION_TTL_SECONDS", 7 * 24 * 60 * 60))
        except (TypeError, ValueError):
            max_age = 7 * 24 * 60 * 60
    if max_age <= 0:
        max_age = 7 * 24 * 60 * 60
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        path="/",
        httponly=True,
        samesite="Lax",
        secure=secure_cookies(),
    )


def clear_session_cookie(response) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        "",
        max_age=0,
        expires="Thu, 01 Jan 1970 00:00:00 GMT",
        path="/",
        httponly=True,
        samesite="Lax",
        secure=secure_cookies(),
    )


def set_locale_cookie(response, locale: str) -> None:
    response.set_cookie(
        LOCALE_COOKIE,
        locale,
        max_age=LOCALE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="Lax",
        secure=secure_cookies(),
    )


def format_iso(value) -> str:
    if value is None:
        return ""
    if value.tzinfo is not None:
        value = value.astimezone(_dt.timezone.utc)
    base = value.strftime("%Y-%m-%dT%H:%M:%S")
    micro = value.microsecond
    if micro:
        base += "." + f"{micro:06d}"
    return base + "+00:00"


# ---- Query signing helpers (used by the OAuth/consent feature as well) ----

def _canonical_oauth_pairs(query: str) -> tuple[list[tuple[str, str]], str]:
    raw_pairs = parse_query_pairs(query)
    pairs: list[tuple[str, str]] = []
    sig = ""
    for key, value in raw_pairs:
        if key == "sig":
            sig = value
            continue
        if key == "lang_override":
            continue
        pairs.append((key, value))
    pairs.sort(key=lambda item: (item[0], item[1]))
    return pairs, sig


def sign_oauth_query(query: str, secret: str) -> str:
    pairs, _ = _canonical_oauth_pairs(query)
    canonical = encode_pairs(pairs)
    mac = hmac.new(str(secret).encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")


def verify_signed_oauth_query(query: str, secret: str) -> bool:
    pairs, raw_sig = _canonical_oauth_pairs(query)
    if not raw_sig:
        return False
    canonical = encode_pairs(pairs)
    mac = hmac.new(str(secret).encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).digest()
    expected = base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")
    return constant_time_equal(raw_sig, expected)


def with_signed_query(query: str, secret: str) -> str:
    sig = sign_oauth_query(query, secret)
    if query:
        return query + "&sig=" + sig
    return "sig=" + sig


def normalize_unicode(value: str) -> str:
    return unicodedata.normalize("NFKC", value)


# Go-style compatibility aliases for unit tests ported from the Go backend.
NewToken = new_token
SHA256Hex = sha256_hex
ConstantTimeEqual = constant_time_equal
HashIdentifier = hash_identifier
SafeNext = safe_next
ClientIP = client_ip
SameOrigin = same_origin
CurrentPath = current_path
ParseQueryPairs = parse_query_pairs
EncodePairs = encode_pairs
CSRFValid = csrf_valid
IssueCSRF = issue_csrf
CSRFToken = csrf_token
