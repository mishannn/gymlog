"""Security primitives ported from the Go backend: tokens, CSRF, cookies, same-origin."""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import hmac
import ipaddress
import os
import unicodedata
from functools import lru_cache
from urllib.parse import quote_plus, unquote, unquote_plus, urlsplit

from django.conf import settings

CSRF_COOKIE = "gymlog_csrf"
CSRF_MAX_AGE = 60 * 10
SESSION_COOKIE = "session_token"
LOCALE_COOKIE = "gymlog_locale"
LOCALE_MAX_AGE = 60 * 60 * 24 * 365

# Forwarded client-IP headers are only honoured when the TCP peer is a trusted
# proxy (loopback/private networks by default; override with the
# TRUSTED_PROXY_IPS setting or env variable, comma separated IPs/CIDRs).
_DEFAULT_TRUSTED_PROXY_IPS = (
    "127.0.0.0/8",
    "::1/128",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "169.254.0.0/16",
)

_OAUTH_QUERY_ALLOWED = {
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
    for ch in trimmed:
        code = ord(ch)
        if code <= 0x1F or code == 0x7F or ch == "\ufffd":
            return fallback
    try:
        parsed = urlsplit(trimmed)
    except ValueError:
        return fallback
    if parsed.scheme or parsed.netloc:
        return fallback
    # Reject encoded backslashes / protocol-relative tricks (e.g. /%5cevil.com).
    decoded = trimmed
    for _ in range(2):
        next_decoded = unquote(decoded)
        if next_decoded == decoded:
            break
        decoded = next_decoded
    if "\\" in decoded or decoded.startswith("//"):
        return fallback
    if any(ord(ch) <= 0x1F or ord(ch) == 0x7F for ch in decoded):
        return fallback
    return trimmed


@lru_cache(maxsize=8)
def _parse_proxy_networks(parts: tuple[str, ...]):
    networks = []
    for part in parts:
        try:
            networks.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _trusted_proxy_networks():
    raw = getattr(settings, "TRUSTED_PROXY_IPS", None)
    if raw is None:
        raw = os.environ.get("TRUSTED_PROXY_IPS", "")
    if isinstance(raw, str):
        parts = tuple(p.strip() for p in raw.split(",") if p.strip())
    else:
        try:
            parts = tuple(str(p).strip() for p in raw if str(p).strip())
        except TypeError:
            parts = ()
    if not parts:
        parts = _DEFAULT_TRUSTED_PROXY_IPS
    return _parse_proxy_networks(parts)


def _parse_ip(value: str):
    try:
        return ipaddress.ip_address(str(value).strip())
    except ValueError:
        return None


def _is_trusted_proxy(value: str) -> bool:
    address = _parse_ip(value)
    if address is None:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return any(address in network for network in _trusted_proxy_networks())


def _header_safe(value: str) -> bool:
    if not value or len(value) > 1000:
        return False
    return not any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in value)


def client_ip(request) -> str:
    meta = getattr(request, "META", {}) or {}
    headers = getattr(request, "headers", None)

    def header(name: str, meta_name: str) -> str:
        if headers is not None:
            value = headers.get(name)
            if value is not None:
                return str(value).strip()
        return str(meta.get(meta_name, "") or "").strip()

    remote = str(meta.get("REMOTE_ADDR", "") or "").strip()
    value = ""
    if _is_trusted_proxy(remote):
        cf_ip = header("CF-Connecting-IP", "HTTP_CF_CONNECTING_IP")
        xff = header("X-Forwarded-For", "HTTP_X_FORWARDED_FOR")
        real_ip = header("X-Real-IP", "HTTP_X_REAL_IP")
        # Prefer the proxy-maintained X-Forwarded-For chain / X-Real-IP over
        # CF-Connecting-IP, which a client may inject through a generic proxy.
        if xff:
            candidates = [part.strip() for part in xff.split(",") if part.strip()]
            # Walk from the proxy side: the rightmost untrusted hop is the
            # client address the trusted proxy actually saw.
            for candidate in reversed(candidates):
                if _is_trusted_proxy(candidate):
                    continue
                if _header_safe(candidate):
                    value = candidate
                    break
            if not value and candidates and _header_safe(candidates[0]):
                value = candidates[0]
        if not value and real_ip and _header_safe(real_ip):
            value = real_ip
        if not value and cf_ip and "," not in cf_ip and _header_safe(cf_ip):
            value = cf_ip
        if not value:
            value = remote
    else:
        value = remote
    if not value or not _header_safe(value):
        value = "unknown"
    if len(value) > 100:
        value = value[:100]
    return value


def same_origin(request, base_url: str | None = None) -> bool:
    fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
    if fetch_site and fetch_site not in ("same-origin", "none"):
        return False
    origin = (request.headers.get("Origin") or "").strip()
    if not origin:
        return True
    if origin == "null":
        return False
    base = (base_url if base_url is not None else _base_url()).rstrip("/")
    allowed = {base.lower()}
    app_origin = str(getattr(settings, "APP_ORIGIN", "") or "").rstrip("/")
    if app_origin:
        allowed.add(app_origin.lower())
    return origin.rstrip("/").lower() in allowed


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


def sanitize_oauth_query(raw_query: str | None) -> str:
    """Keep only whitelisted OAuth authorization parameters with a client_id."""
    if not raw_query:
        return ""
    pairs = parse_query_pairs(str(raw_query))
    filtered: list[tuple[str, str]] = []
    has_client = False
    for key, value in pairs:
        if key not in _OAUTH_QUERY_ALLOWED:
            continue
        text = key + value
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch == "\ufffd" for ch in text):
            continue
        if key == "client_id" and value.strip():
            has_client = True
        filtered.append((key, value))
    if not has_client:
        return ""
    return encode_pairs(filtered)


def oauth_query_from_sign_in_query(raw_query: str) -> str:
    return sanitize_oauth_query(raw_query)


def links_for(locale: str, oauth_query: str, next_path: str) -> tuple[str, str]:
    register = [("lang", locale)]
    sign_in = [("lang", locale)]
    oauth_query = sanitize_oauth_query(oauth_query)
    next_path = safe_next(next_path, "") if next_path else ""
    if oauth_query:
        register.append(("oauth_query", oauth_query))
        sign_in.append(("oauth_query", oauth_query))
    if next_path:
        register.append(("next", next_path))
        sign_in.append(("next", next_path))
    return "/register?" + encode_pairs(register), "/sign-in?" + encode_pairs(sign_in)


def locale_href(path: str, locale: str) -> str:
    path = safe_next(path, "/") if path else "/"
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
