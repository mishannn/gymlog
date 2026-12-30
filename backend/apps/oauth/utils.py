import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import quote_plus, unquote_plus


def new_token(byte_length: int) -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(byte_length)).rstrip(b"=").decode("ascii")


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_equal(left: str, right: str) -> bool:
    if left is None or right is None:
        return False
    return hmac.compare_digest(str(left).encode("utf-8"), str(right).encode("utf-8"))


def parse_query_pairs(raw: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if not raw:
        return pairs
    for part in raw.split("&"):
        if part == "":
            continue
        key, _, value = part.partition("=")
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


def encode_pairs(pairs: list[tuple[str, str]] | tuple[tuple[str, str], ...]) -> str:
    return "&".join(
        f"{quote_plus(str(key), safe='')}={quote_plus(str(value), safe='')}"
        for key, value in pairs
    )


def canonical_oauth_pairs(query: str) -> tuple[list[tuple[str, str]], str]:
    raw = parse_query_pairs(query)
    pairs: list[tuple[str, str]] = []
    signature = ""
    for key, value in raw:
        if key == "sig":
            signature = value
            continue
        if key == "lang_override":
            continue
        pairs.append((key, value))
    pairs.sort(key=lambda pair: (pair[0], pair[1]))
    return pairs, signature


def sign_oauth_query(query: str, secret: str) -> str:
    pairs, _ = canonical_oauth_pairs(query)
    canonical = encode_pairs(pairs)
    digest = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_signed_oauth_query(query: str, secret: str) -> bool:
    pairs, raw_signature = canonical_oauth_pairs(query)
    if not raw_signature:
        return False
    expiries = [value for key, value in pairs if key == "consent_exp"]
    if expiries:
        if len(expiries) != 1:
            return False
        try:
            expires_at = int(expiries[0])
        except (TypeError, ValueError):
            return False
        if expires_at <= int(time.time()):
            return False
    expected = sign_oauth_query(query, secret)
    return constant_time_equal(raw_signature, expected)


def with_signed_query(
    query: str,
    secret: str,
    *,
    ttl_seconds: int | None = None,
    nonce: str | None = None,
) -> str:
    signed_query = query
    extras: list[tuple[str, str]] = []
    if ttl_seconds is not None:
        extras.append(("consent_exp", str(int(time.time()) + int(ttl_seconds))))
    if nonce:
        extras.append(("consent_nonce", nonce))
    if extras:
        suffix = encode_pairs(extras)
        signed_query = f"{signed_query}&{suffix}" if signed_query else suffix
    signature = sign_oauth_query(signed_query, secret)
    if signed_query:
        return f"{signed_query}&sig={signature}"
    return f"sig={signature}"


def query_without_sig_preserve(raw: str, *drop: str) -> str:
    drop_set = {"sig", *drop}
    pairs = [(key, value) for key, value in parse_query_pairs(raw) if key not in drop_set]
    return encode_pairs(pairs)


def decode_jwt_claims_no_verify(token: str) -> dict | None:
    if not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) < 2:
        return None
    chunk = parts[1]
    chunk += "=" * (-len(chunk) % 4)
    try:
        raw = base64.urlsafe_b64decode(chunk.encode("ascii"))
        claims = json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    return claims if isinstance(claims, dict) else None


def coerce_string_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        if value == "":
            return []
        try:
            value = json.loads(value)
        except Exception:
            return []
    if isinstance(value, (list, tuple)):
        return [item for item in value if isinstance(item, str)]
    return []


def truthy_accept(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value in ("true", "allow", "1")
    if isinstance(value, (int, float)):
        return value == 1
    return False


def b64url_uint(value: int) -> str:
    size = max(1, (value.bit_length() + 7) // 8)
    raw = value.to_bytes(size, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
