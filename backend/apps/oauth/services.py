"""OAuth 2.1 service layer: JWTs, grants, consent, CIMD resolution and helpers.

Public integration helpers for other Gymlog apps live at module level:

* ``verify_access_token(token, audience, required_scopes=None) -> Identity``
  verifies an RS256 bearer access token, checks audience, issuer, revocation,
  user availability and required scopes. Raises ``apps.common.errors.AuthError``
  (401/403 with WWW-Authenticate challenge) on failure.
* ``revoke_user_grants(user_id) -> dict`` deletes all OAuth access tokens,
  refresh tokens, authorization codes and consents for a user (used after
  password changes / account security operations).
* ``verify_userinfo_token(token) -> dict`` backs the userinfo endpoint.
* ``resolve_client(client_id)`` resolves a pre-registered or CIMD client.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any, Callable

import jwt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.common.errors import AuthError, ToolError

from . import cimd
from .cimd import (
    CIMDError,
    cimd_fallback_metadata,
    fetch_cimd_metadata,
    is_transient_cimd_error,
    parse_cimd_metadata,
    validate_cimd_client_id,
)
from .models import (
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthClient,
    OAuthClientResource,
    OAuthConsent,
    OAuthConsentNonce,
    OAuthJWK,
    OAuthRefreshToken,
    OAuthResource,
)
from .redirects import (
    IsAllowedRedirectURI,
    IsPrivateHostname,
    IsPublicHTTPSURL,
    RedirectURIAllowed,
    RedirectURIAllowedForClient,
    is_allowed_redirect_uri,
    is_private_hostname,
    is_public_https_url,
    redirect_uri_allowed,
    redirect_uri_allowed_for_client,
)
from .utils import (
    b64url_uint,
    coerce_string_list,
    constant_time_equal,
    decode_jwt_claims_no_verify,
    new_token,
    sha256_hex,
    truthy_accept,
)

OAuthScopes = [
    "openid",
    "profile",
    "email",
    "offline_access",
    "gymlog:read",
    "gymlog:write",
]
MCPScopes = ["gymlog:read", "gymlog:write"]
WriteTools = {
    "log_workout",
    "append_sets",
    "update_set",
    "delete_set",
    "delete_workout",
    "create_custom_exercise",
    "set_profile",
    "undo_last_change",
    "create_food_item",
    "update_food_item",
    "delete_food_item",
    "log_meal",
    "update_meal",
    "delete_meal",
}

ScopeRead = "gymlog:read"
ScopeWrite = "gymlog:write"
AuthorizationCodeTTL = 5 * 60
ConsentTTL = 5 * 60
RefreshReplayTTL = 60
JWKID = "gymlog-rs256"
AccessTokenTTLDef = 3600
RefreshTokenTTLDef = 30 * 24 * 3600

PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
PKCE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9\-_]{43}$")

_CIMD_FETCH_HOOK: Callable[[str], dict[str, Any]] | None = None


def set_cimd_fetch_hook(hook: Callable[[str], dict[str, Any]] | None) -> None:
    """Install a process-wide fetch override (primarily for tests)."""
    global _CIMD_FETCH_HOOK
    _CIMD_FETCH_HOOK = hook


def base_url() -> str:
    return (getattr(settings, "PUBLIC_BASE_URL", "") or "http://localhost:8000").rstrip("/")


BaseURL = base_url


def issuer() -> str:
    return base_url() + "/api/auth"


Issuer = issuer


def mcp_resource() -> str:
    return base_url() + "/mcp"


def api_resource() -> str:
    return base_url() + "/api"


def _now() -> datetime:
    return timezone.now()


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if timezone.is_naive(value):
        return value.replace(tzinfo=dt_timezone.utc)
    return value


def _is_before_now(value: datetime | None) -> bool:
    value = _aware(value)
    return value is not None and value <= _now()


def _is_after_now(value: datetime | None) -> bool:
    value = _aware(value)
    return value is not None and value > _now()


def _user_model():
    return get_user_model()


# ---------------------------------------------------------------------------
# User availability and identity
# ---------------------------------------------------------------------------


def user_may_sign_in(user) -> bool:
    if user is None:
        return False
    if getattr(user, "banned", False) or not getattr(user, "is_active", True):
        return False
    try:
        approval = user.approval
    except ObjectDoesNotExist:
        return True
    return getattr(approval, "status", "") == "approved"


UserMaySignIn = user_may_sign_in


def _get_user_by_id(user_id: str):
    if not user_id:
        return None
    return _user_model().objects.filter(pk=user_id).first()


def _check_user_available(user, *, owner_message: str = "Access token owner is not available.") -> None:
    if user is None or getattr(user, "banned", False) or not getattr(user, "is_active", True):
        raise AuthError(401, owner_message, challenge='Bearer error="invalid_token"')
    try:
        approval = user.approval
    except ObjectDoesNotExist:
        return
    if getattr(approval, "status", "") != "approved":
        raise AuthError(401, "Account is not approved.", challenge='Bearer error="invalid_token"')


# ---------------------------------------------------------------------------
# JWK storage and JWT signing / verification
# ---------------------------------------------------------------------------


def _parse_private_key(pem_text: str):
    return serialization.load_pem_private_key(pem_text.encode("utf-8"), password=None)


def _parse_public_key(pem_text: str):
    return serialization.load_pem_public_key(pem_text.encode("utf-8"))


def get_or_create_jwk() -> OAuthJWK:
    row = OAuthJWK.objects.filter(id=JWKID).first()
    if row is not None:
        return row
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    now = _now()
    try:
        with transaction.atomic():
            return OAuthJWK.objects.create(
                id=JWKID,
                public_key=public_pem,
                private_key=private_pem,
                created_at=now,
                alg="RS256",
                crv="RSA",
            )
    except IntegrityError:
        stored = OAuthJWK.objects.filter(id=JWKID).first()
        if stored is not None:
            return stored
        raise


def jwks_document(row: OAuthJWK | None = None) -> dict[str, Any]:
    if row is not None:
        rows = [row]
    else:
        rows = list(OAuthJWK.objects.order_by("-created_at", "id"))
        if not rows:
            rows = [get_or_create_jwk()]
    keys = []
    for item in rows:
        try:
            public_key = _parse_public_key(item.public_key)
        except Exception:
            continue
        numbers = public_key.public_numbers()
        keys.append(
            {
                "kty": "RSA",
                "n": b64url_uint(numbers.n),
                "e": b64url_uint(numbers.e),
                "kid": item.id,
                "alg": "RS256",
                "use": "sig",
            }
        )
    return {"keys": keys}


JWKSDocument = jwks_document


def _sign_jwt(claims: dict[str, Any], row: OAuthJWK, *, typ: str = "JWT") -> str:
    key = _parse_private_key(row.private_key)
    return jwt.encode(
        claims,
        key,
        algorithm="RS256",
        headers={"kid": row.id, "typ": typ},
    )


def _verify_jwt_with_row(
    token_str: str,
    row: OAuthJWK,
    audience: str | None,
) -> dict[str, Any]:
    key = _parse_public_key(row.public_key)
    options: dict[str, Any] = {"require": ["exp"]}
    kwargs: dict[str, Any] = {}
    if audience:
        options["verify_aud"] = True
        kwargs["audience"] = audience
    else:
        options["verify_aud"] = False
    return jwt.decode(
        token_str,
        key,
        algorithms=["RS256"],
        options=options,
        **kwargs,
    )


def _verify_jwt(token_str: str, audience: str | None) -> dict[str, Any]:
    if not isinstance(token_str, str) or token_str.count(".") != 2:
        raise ValueError("malformed JWT")
    header = jwt.get_unverified_header(token_str)
    if header.get("alg") != "RS256":
        raise ValueError("unexpected JWT algorithm")
    typ = header.get("typ")
    if typ is not None and str(typ).lower() not in ("jwt", "at+jwt"):
        raise ValueError("unexpected JWT type")
    kid = header.get("kid")
    if isinstance(kid, str) and kid:
        row = OAuthJWK.objects.filter(id=kid).first()
        if row is None:
            raise ValueError("unknown signing key")
    else:
        row = get_or_create_jwk()
    return _verify_jwt_with_row(token_str, row, audience)


def _verify_issuer_claim(claims: dict[str, Any]) -> bool:
    return claims.get("iss") == issuer()


def create_access_token(
    user,
    client_id: str,
    scopes: list[str] | None,
    resource: str,
    session_id: str | None = None,
    authorization_code_id: str | None = None,
    refresh_id: str | None = None,
) -> str:
    row = get_or_create_jwk()
    now = _now()
    now_unix = int(now.timestamp())
    ttl = int(getattr(settings, "ACCESS_TOKEN_TTL_SECONDS", AccessTokenTTLDef))
    jti = str(uuid.uuid4())
    if scopes is None:
        scopes = []
    scopes = list(scopes)
    claims = {
        "iss": issuer(),
        "aud": resource,
        "sub": user.id,
        "email": user.email,
        "name": user.name,
        "scope": " ".join(scopes),
        "client_id": client_id,
        "iat": now_unix,
        "nbf": now_unix,
        "exp": now_unix + ttl,
        "jti": jti,
    }
    token = _sign_jwt(claims, row, typ="at+jwt")
    expires_at = now + timedelta(seconds=ttl)
    OAuthAccessToken.objects.create(
        id=jti,
        token=sha256_hex(token),
        client_id=client_id,
        session_id=session_id,
        user_id=user.id,
        authorization_code_id=authorization_code_id,
        resources=[resource],
        refresh_id=refresh_id,
        expires_at=expires_at,
        created_at=now,
        scopes=scopes,
    )
    return token


CreateAccessToken = create_access_token


def create_id_token(user, client_id: str) -> str:
    row = get_or_create_jwk()
    now = _now()
    now_unix = int(now.timestamp())
    ttl = int(getattr(settings, "ACCESS_TOKEN_TTL_SECONDS", AccessTokenTTLDef))
    claims = {
        "iss": issuer(),
        "sub": user.id,
        "aud": client_id,
        "iat": now_unix,
        "nbf": now_unix,
        "exp": now_unix + ttl,
        "email": user.email,
        "email_verified": bool(getattr(user, "email_verified", False)),
        "name": user.name,
    }
    return _sign_jwt(claims, row)


CreateIDToken = create_id_token


def _load_access_token_claims(
    token: str,
    audience: str | None,
    *,
    invalid_challenge: str,
) -> tuple[dict[str, Any], OAuthAccessToken, Any]:
    try:
        claims = _verify_jwt(token, audience)
    except Exception as exc:
        raise AuthError(401, "Invalid access token.", challenge=invalid_challenge) from exc
    sub = claims.get("sub") if isinstance(claims.get("sub"), str) else ""
    jti = claims.get("jti") if isinstance(claims.get("jti"), str) else ""
    if sub == "" or jti == "" or not _verify_issuer_claim(claims):
        raise AuthError(401, "Invalid access token.", challenge=invalid_challenge)
    access = OAuthAccessToken.objects.filter(id=jti).first()
    if access is None or access.revoked is not None:
        raise AuthError(
            401,
            "Access token has been revoked.",
            challenge='Bearer error="invalid_token"',
        )
    if access.expires_at is not None and _is_before_now(access.expires_at):
        raise AuthError(
            401,
            "Access token has expired.",
            challenge='Bearer error="invalid_token"',
        )
    if access.user_id is not None and str(access.user_id) != sub:
        raise AuthError(401, "Invalid access token.", challenge=invalid_challenge)
    claim_client = claims.get("client_id")
    if isinstance(claim_client, str) and claim_client and claim_client != access.client_id:
        raise AuthError(401, "Invalid access token.", challenge=invalid_challenge)
    user = _get_user_by_id(sub)
    _check_user_available(user)
    return claims, access, user


def verify_userinfo_token(token: str) -> dict[str, Any]:
    _claims, _access, user = _load_access_token_claims(
        token,
        None,
        invalid_challenge='Bearer error="invalid_token"',
    )
    return {
        "sub": user.id,
        "email": user.email,
        "email_verified": bool(getattr(user, "email_verified", False)),
        "name": user.name,
    }


VerifyUserinfoToken = verify_userinfo_token


@dataclass
class Identity:
    user_id: str
    scopes: list[str]
    claims: dict[str, Any] = field(default_factory=dict)
    client_id: str = ""
    user: Any = None

    @property
    def id(self) -> str:
        return self.user_id


def verify_access_token(
    token: str,
    audience: str | None,
    required_scopes: list[str] | None = None,
) -> Identity:
    metadata_challenge = (
        'Bearer error="invalid_token", '
        f'resource_metadata="{base_url()}/.well-known/oauth-protected-resource/mcp"'
    )
    claims, access, user = _load_access_token_claims(
        token,
        audience,
        invalid_challenge=metadata_challenge,
    )
    scope_value = claims.get("scope") if isinstance(claims.get("scope"), str) else ""
    scopes = [part for part in scope_value.split(" ") if part]
    if isinstance(required_scopes, str):
        required_scopes = [required_scopes]
    for required in required_scopes or []:
        if required not in scopes:
            raise AuthError(
                403,
                f"Missing required scope {required}",
                challenge=f'Bearer error="insufficient_scope", scope="{required}"',
            )
    return Identity(
        user_id=user.id,
        scopes=scopes,
        claims=claims,
        client_id=access.client_id,
        user=user,
    )


VerifyAccessToken = verify_access_token


# ---------------------------------------------------------------------------
# Refresh tokens
# ---------------------------------------------------------------------------


def create_refresh_token(
    user,
    client_id: str,
    scopes: list[str] | None,
    resource: str,
    session_id: str | None = None,
    authorization_code_id: str | None = None,
    reference_id: str | None = None,
) -> tuple[str, OAuthRefreshToken]:
    raw = new_token(40)
    now = _now()
    ttl = int(getattr(settings, "REFRESH_TOKEN_TTL_SECONDS", RefreshTokenTTLDef))
    expires_at = now + timedelta(seconds=ttl)
    if scopes is None:
        scopes = []
    scopes = list(scopes)
    row_id = str(uuid.uuid4())
    row = OAuthRefreshToken.objects.create(
        id=row_id,
        token=sha256_hex(raw),
        client_id=client_id,
        session_id=session_id,
        user_id=user.id,
        reference_id=reference_id or row_id,
        authorization_code_id=authorization_code_id,
        resources=[resource],
        expires_at=expires_at,
        created_at=now,
        scopes=scopes,
    )
    return raw, row


CreateRefreshToken = create_refresh_token


def find_refresh_token(raw: str) -> OAuthRefreshToken | None:
    if not raw:
        return None
    return OAuthRefreshToken.objects.filter(token=sha256_hex(raw)).first()


FindRefreshToken = find_refresh_token


def _replay_fernet() -> Fernet:
    secret = getattr(settings, "BETTER_AUTH_SECRET", settings.SECRET_KEY)
    key = base64.urlsafe_b64encode(hashlib.sha256(str(secret).encode("utf-8")).digest())
    return Fernet(key)


def _encode_replay_response(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "enc:" + _replay_fernet().encrypt(raw).decode("ascii")


def _decode_replay_response(value: str | None) -> dict[str, Any] | None:
    if not value:
        return None
    try:
        raw = value
        if raw.startswith("enc:"):
            raw = _replay_fernet().decrypt(raw[4:].encode("ascii")).decode("utf-8")
        decoded = json.loads(raw)
    except Exception:
        return None
    return decoded if isinstance(decoded, dict) else None


def _grant_family_filter(row: OAuthRefreshToken) -> Q:
    filters = Q(id=row.id)
    family_id = row.reference_id or row.id
    if family_id:
        filters |= Q(reference_id=family_id)
    if row.authorization_code_id:
        filters |= Q(authorization_code_id=row.authorization_code_id)
    return filters


def _revoke_grant_family(row: OAuthRefreshToken, now: datetime | None = None) -> None:
    now = now or _now()
    refresh_ids = list(
        OAuthRefreshToken.objects.filter(_grant_family_filter(row)).values_list("id", flat=True)
    )
    if refresh_ids:
        OAuthRefreshToken.objects.filter(id__in=refresh_ids).update(
            revoked=now,
            rotation_replay_response=None,
            rotation_replay_expires_at=None,
        )
    access_filter = Q(refresh_id__in=refresh_ids)
    if row.authorization_code_id:
        access_filter |= Q(authorization_code_id=row.authorization_code_id)
    OAuthAccessToken.objects.filter(access_filter).update(revoked=now)


def revoke_access_token(token: str) -> None:
    if not token:
        return
    token_hash = sha256_hex(token)
    OAuthAccessToken.objects.filter(Q(token=token_hash) | Q(token=token)).update(revoked=_now())


RevokeAccessToken = revoke_access_token


def revoke_refresh_token(raw: str) -> None:
    row = find_refresh_token(raw)
    if row is not None:
        _revoke_grant_family(row)


def revoke_token(raw: str) -> None:
    """Revoke either an access JWT or a refresh token; unknown is no-op."""
    if not raw:
        return
    token_hash = sha256_hex(raw)
    access_updated = OAuthAccessToken.objects.filter(
        Q(token=token_hash) | Q(token=raw)
    ).update(revoked=_now())
    if access_updated:
        return
    revoke_refresh_token(raw)


def revoke_user_grants(user_id: str) -> dict[str, int]:
    """Delete every OAuth grant belonging to a user.

    Matches Go's password-change cleanup: access tokens, refresh tokens,
    consents (and unused authorization codes) are removed so the SPA and MCP
    clients must authorize again.
    """
    user_id = str(getattr(user_id, "pk", user_id))
    with transaction.atomic():
        deleted_access = OAuthAccessToken.objects.filter(user_id=user_id).delete()[0]
        deleted_refresh = OAuthRefreshToken.objects.filter(user_id=user_id).delete()[0]
        deleted_codes = OAuthAuthorizationCode.objects.filter(user_id=user_id).delete()[0]
        deleted_consents = OAuthConsent.objects.filter(user_id=user_id).delete()[0]
    return {
        "access_tokens": deleted_access,
        "refresh_tokens": deleted_refresh,
        "authorization_codes": deleted_codes,
        "consents": deleted_consents,
    }


RevokeUserGrants = revoke_user_grants


# ---------------------------------------------------------------------------
# Authorization codes and PKCE
# ---------------------------------------------------------------------------


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


PKCEChallenge = pkce_challenge


def validate_pkce_challenge(code_challenge: str, method: str) -> None:
    if method != "S256":
        raise ToolError("INVALID_INPUT", "PKCE with S256 is required.")
    if not isinstance(code_challenge, str) or not PKCE_CHALLENGE_RE.fullmatch(code_challenge):
        raise ToolError("INVALID_INPUT", "Invalid PKCE code_challenge.")


def _revoke_code_tokens(row: OAuthAuthorizationCode, now: datetime | None = None) -> None:
    now = now or _now()
    refresh_ids = list(
        OAuthRefreshToken.objects.filter(
            Q(authorization_code_id=row.id) | Q(reference_id=row.id)
        ).values_list("id", flat=True)
    )
    if refresh_ids:
        OAuthRefreshToken.objects.filter(id__in=refresh_ids).update(
            revoked=now,
            rotation_replay_response=None,
            rotation_replay_expires_at=None,
        )
    access_filter = Q(authorization_code_id=row.id)
    if refresh_ids:
        access_filter |= Q(refresh_id__in=refresh_ids)
    OAuthAccessToken.objects.filter(access_filter).update(revoked=now)


def issue_authorization_code(
    client_id: str,
    user_id: str,
    session_id: str | None,
    redirect_uri: str,
    scopes: list[str],
    resources: list[str],
    code_challenge: str,
    method: str = "",
) -> tuple[str, OAuthAuthorizationCode]:
    if not method:
        method = "S256"
    validate_pkce_challenge(code_challenge, method)
    raw = new_token(32)
    now = _now()
    scopes = list(scopes or [])
    resources = list(resources or [])
    row = OAuthAuthorizationCode.objects.create(
        id=sha256_hex(raw),
        client_id=client_id,
        user_id=user_id,
        session_id=session_id,
        redirect_uri=redirect_uri,
        scopes=scopes,
        resources=resources,
        code_challenge=code_challenge,
        code_challenge_method=method,
        expires_at=now + timedelta(seconds=AuthorizationCodeTTL),
        created_at=now,
    )
    return raw, row


IssueAuthorizationCode = issue_authorization_code


def consume_authorization_code(
    code: str,
    client_id: str,
    redirect_uri: str,
    code_verifier: str | None,
) -> OAuthAuthorizationCode:
    if not isinstance(code, str) or not code:
        raise ToolError("INVALID_INPUT", "Authorization code is invalid or already used.")
    pending_error: ToolError | None = None
    row = None
    with transaction.atomic():
        row = (
            OAuthAuthorizationCode.objects.select_for_update()
            .filter(id=sha256_hex(code))
            .first()
        )
        if row is None:
            raise ToolError("INVALID_INPUT", "Authorization code is invalid or already used.")
        now = _now()
        if row.consumed_at is not None:
            _revoke_code_tokens(row, now)
            pending_error = ToolError(
                "INVALID_INPUT", "Authorization code is invalid or already used."
            )
        else:
            if _is_before_now(row.expires_at):
                raise ToolError("INVALID_INPUT", "Authorization code has expired.")
            if row.client_id != client_id or row.redirect_uri != redirect_uri:
                raise ToolError("INVALID_INPUT", "Authorization code does not match the request.")
            if row.code_challenge_method != "S256":
                raise ToolError("INVALID_INPUT", "PKCE verification failed.")
            if not isinstance(code_verifier, str) or not PKCE_VERIFIER_RE.fullmatch(
                code_verifier
            ):
                raise ToolError("INVALID_INPUT", "PKCE verification failed.")
            if not constant_time_equal(pkce_challenge(code_verifier), row.code_challenge):
                raise ToolError("INVALID_INPUT", "PKCE verification failed.")
            updated = OAuthAuthorizationCode.objects.filter(
                id=row.id, consumed_at__isnull=True
            ).update(consumed_at=now)
            if not updated:
                _revoke_code_tokens(row, now)
                pending_error = ToolError(
                    "INVALID_INPUT", "Authorization code is invalid or already used."
                )
            else:
                row.consumed_at = now
    if pending_error is not None:
        raise pending_error
    return row


ConsumeAuthorizationCode = consume_authorization_code


# ---------------------------------------------------------------------------
# Clients, scopes, resources and consent
# ---------------------------------------------------------------------------


def get_client(client_id: str) -> OAuthClient | None:
    if not client_id:
        return None
    return OAuthClient.objects.filter(client_id=client_id).first()


GetClient = get_client


def _client_supports_grant(client: OAuthClient | None, grant: str) -> bool:
    if client is None:
        return False
    grants = coerce_string_list(client.grant_types)
    if len(grants) == 0:
        return True
    return grant in grants


def client_supports_grant(client: OAuthClient | None, grant: str) -> bool:
    return _client_supports_grant(client, grant)


def client_supports_response_type(client: OAuthClient | None, response_type: str) -> bool:
    if client is None:
        return False
    values = coerce_string_list(client.response_types)
    if len(values) == 0:
        return True
    return response_type in values


def authenticate_client(client: OAuthClient | None, client_secret: str | None = None) -> OAuthClient:
    if client is None or bool(client.disabled):
        raise ToolError("INVALID_CLIENT", "Unknown client.")
    method = (client.token_endpoint_auth_method or "").strip().lower()
    if not method:
        method = "client_secret_post" if client.client_secret else "none"
    if method == "none":
        return client
    if method not in ("client_secret_basic", "client_secret_post"):
        raise ToolError(
            "INVALID_CLIENT",
            "Unsupported client authentication method.",
        )
    if (
        not client.client_secret
        or client_secret is None
        or not constant_time_equal(client.client_secret, client_secret)
    ):
        raise ToolError("INVALID_CLIENT", "Invalid client credentials.")
    return client


def requested_resources(resource: str | None) -> list[str]:
    if not resource:
        return [mcp_resource()]
    values: list[str] = []
    for part in resource.split(" "):
        trimmed = part.strip()
        if trimmed:
            values.append(trimmed)
    if len(values) > 1:
        raise ToolError("INVALID_INPUT", "Only one resource is supported.")
    if len(values) == 0:
        return [mcp_resource()]
    return values


RequestedResources = requested_resources


def validate_scopes(client: OAuthClient, scopes: list[str]) -> list[str]:
    client_scopes = coerce_string_list(client.scopes)
    if len(client_scopes) == 0:
        allowed = set(OAuthScopes)
    else:
        allowed = set(client_scopes)
    known = set(OAuthScopes)
    for scope in scopes:
        if scope not in known or scope not in allowed:
            raise ToolError("INVALID_INPUT", f"Unknown or disallowed scope: {scope}")
    return scopes


ValidateScopes = validate_scopes


def has_consent(
    user_id: str,
    client_id: str,
    scopes: list[str],
    resources: list[str],
) -> bool:
    rows = OAuthConsent.objects.filter(user_id=user_id, client_id=client_id)
    for row in rows:
        stored_scopes = coerce_string_list(row.scopes)
        stored_resources = coerce_string_list(row.resources)
        if set(scopes).issubset(stored_scopes) and set(resources).issubset(stored_resources):
            return True
    return False


HasConsent = has_consent


def consume_consent_nonce(nonce: str, ttl_seconds: int | None = None) -> bool:
    """Atomically consume a one-time consent nonce in the database.

    Returns ``True`` when the nonce is fresh (or absent for legacy signed
    queries) and was consumed, ``False`` when it was already used.
    """
    if nonce is None or nonce == "":
        return True
    if not isinstance(nonce, str) or len(nonce) > 255:
        return False
    now = _now()
    ttl = ConsentTTL + 60 if ttl_seconds is None else int(ttl_seconds)
    expires_at = now + timedelta(seconds=ttl)
    with transaction.atomic():
        OAuthConsentNonce.objects.filter(expires_at__lte=now).delete()
        try:
            with transaction.atomic():
                OAuthConsentNonce.objects.create(
                    id=str(uuid.uuid4()),
                    nonce=nonce,
                    created_at=now,
                    expires_at=expires_at,
                )
        except IntegrityError:
            return False
    return True


def save_consent(
    user_id: str,
    client_id: str,
    scopes: list[str],
    resources: list[str],
) -> None:
    scopes = list(scopes or [])
    resources = list(resources or [])
    now = _now()
    with transaction.atomic():
        rows = list(
            OAuthConsent.objects.select_for_update()
            .filter(user_id=user_id, client_id=client_id)
            .order_by("created_at", "id")
        )
        if rows:
            first = rows[0]
            first.scopes = scopes
            first.resources = resources
            first.updated_at = now
            first.save(update_fields=["scopes", "resources", "updated_at"])
            extra_ids = [row.id for row in rows[1:]]
            if extra_ids:
                OAuthConsent.objects.filter(id__in=extra_ids).delete()
            return
        OAuthConsent.objects.create(
            id=str(uuid.uuid4()),
            client_id=client_id,
            user_id=user_id,
            scopes=scopes,
            resources=resources,
            created_at=now,
            updated_at=now,
        )


SaveConsent = save_consent


# ---------------------------------------------------------------------------
# CIMD client resolution and caching
# ---------------------------------------------------------------------------


def _cimd_cache_stale(client: OAuthClient) -> bool:
    updated = _aware(client.updated_at)
    if updated is None:
        return True
    return (_now() - updated).total_seconds() > cimd.CACHE_TTL_SECONDS


def _insert_cimd_client(client_id: str, metadata) -> OAuthClient:
    now = _now()
    try:
        with transaction.atomic():
            return OAuthClient.objects.create(
                id=str(uuid.uuid4()),
                client_id=client_id,
                client_discovery_id=client_id,
                disabled=False,
                skip_consent=False,
                scopes=list(OAuthScopes),
                created_at=now,
                updated_at=now,
                name=metadata.client_name,
                redirect_uris=list(metadata.redirect_uris),
                token_endpoint_auth_method="none",
                application_type="web",
                grant_types=list(metadata.grant_types),
                response_types=list(metadata.response_types),
                require_pkce=True,
            )
    except IntegrityError:
        stored = get_client(client_id)
        if stored is None:
            raise RuntimeError("oauth client was not stored")
        return stored


def _refresh_cimd_client(client: OAuthClient, metadata) -> OAuthClient:
    now = _now()
    client.name = metadata.client_name
    client.redirect_uris = list(metadata.redirect_uris)
    client.scopes = list(OAuthScopes)
    client.grant_types = list(metadata.grant_types)
    client.response_types = list(metadata.response_types)
    client.updated_at = now
    client.save(
        update_fields=[
            "name",
            "redirect_uris",
            "scopes",
            "grant_types",
            "response_types",
            "updated_at",
        ]
    )
    return client


class OAuthService:
    """Thin service façade; module-level functions are the primary API."""

    def __init__(self, cimd_fetch: Callable[[str], dict[str, Any]] | None = None):
        self.cimd_fetch = cimd_fetch

    issuer = staticmethod(issuer)
    jwks_document = staticmethod(jwks_document)
    get_or_create_jwk = staticmethod(get_or_create_jwk)
    create_access_token = staticmethod(create_access_token)
    create_id_token = staticmethod(create_id_token)
    verify_access_token = staticmethod(verify_access_token)
    verify_userinfo_token = staticmethod(verify_userinfo_token)
    revoke_user_grants = staticmethod(revoke_user_grants)
    requested_resources = staticmethod(requested_resources)
    validate_scopes = staticmethod(validate_scopes)
    get_client = staticmethod(get_client)
    has_consent = staticmethod(has_consent)
    save_consent = staticmethod(save_consent)
    issue_authorization_code = staticmethod(issue_authorization_code)
    consume_authorization_code = staticmethod(consume_authorization_code)
    grant_authorization_code = staticmethod(lambda *a, **k: grant_authorization_code(*a, **k))
    grant_refresh_token = staticmethod(lambda *a, **k: grant_refresh_token(*a, **k))
    authorization_metadata = staticmethod(lambda: authorization_metadata())
    protected_resource_metadata = staticmethod(lambda r: protected_resource_metadata(r))
    oauth_error_redirect = staticmethod(lambda *a, **k: oauth_error_redirect(*a, **k))
    oauth_success_redirect = staticmethod(lambda *a, **k: oauth_success_redirect(*a, **k))
    provision_clients = staticmethod(lambda base: provision_clients(base))

    def fetch_cimd_metadata(self, client_id: str) -> dict[str, Any]:
        return fetch_cimd_metadata(client_id, fetch=self.cimd_fetch)

    def resolve_client(self, client_id: str) -> OAuthClient | None:
        client = get_client(client_id)
        if client is not None:
            if not client.client_discovery_id:
                return client
            if bool(client.disabled):
                return client
            if not _cimd_cache_stale(client):
                return client
            try:
                metadata = self.fetch_cimd_metadata(client_id)
                parsed = parse_cimd_metadata(client_id, metadata)
            except CIMDError as exc:
                if exc.transient:
                    return client
                return None
            return _refresh_cimd_client(client, parsed)

        try:
            validate_cimd_client_id(client_id)
        except ValueError:
            return None
        try:
            metadata = self.fetch_cimd_metadata(client_id)
            parsed = parse_cimd_metadata(client_id, metadata)
        except CIMDError:
            return None
        return _insert_cimd_client(client_id, parsed)


def get_oauth_service() -> OAuthService:
    return OAuthService(cimd_fetch=_CIMD_FETCH_HOOK)


def resolve_client(client_id: str) -> OAuthClient | None:
    return get_oauth_service().resolve_client(client_id)


ResolveClient = resolve_client


# ---------------------------------------------------------------------------
# Token grants
# ---------------------------------------------------------------------------


def grant_authorization_code(
    code: str,
    client_id: str,
    redirect_uri: str,
    code_verifier: str,
    client_secret: str | None = None,
) -> dict[str, Any]:
    client = authenticate_client(get_client(client_id), client_secret)
    if not _client_supports_grant(client, "authorization_code"):
        raise ToolError("INVALID_CLIENT", "Unknown client.")
    row = consume_authorization_code(code, client_id, redirect_uri, code_verifier)
    user = _get_user_by_id(row.user_id)
    if user is None or not user_may_sign_in(user):
        raise ToolError("INVALID_GRANT", "The account is not available.")
    with transaction.atomic():
        resources = coerce_string_list(row.resources)
        resource = resources[0] if resources else mcp_resource()
        scopes = coerce_string_list(row.scopes)
        access = create_access_token(
            user,
            client_id,
            scopes,
            resource,
            session_id=row.session_id,
            authorization_code_id=row.id,
            refresh_id=None,
        )
        ttl = int(getattr(settings, "ACCESS_TOKEN_TTL_SECONDS", AccessTokenTTLDef))
        payload: dict[str, Any] = {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": ttl,
            "scope": " ".join(scopes),
        }
        if "openid" in scopes:
            payload["id_token"] = create_id_token(user, client_id)
        if "offline_access" in scopes and _client_supports_grant(client, "refresh_token"):
            refresh_raw, _ = create_refresh_token(
                user,
                client_id,
                scopes,
                resource,
                session_id=row.session_id,
                authorization_code_id=row.id,
            )
            payload["refresh_token"] = refresh_raw
        return payload


def grant_refresh_token(
    refresh_token: str,
    client_id: str,
    client_secret: str | None = None,
) -> dict[str, Any]:
    pending_error: ToolError | None = None
    payload: dict[str, Any] | None = None
    with transaction.atomic():
        client = authenticate_client(get_client(client_id), client_secret)
        if not _client_supports_grant(client, "refresh_token"):
            raise ToolError(
                "INVALID_CLIENT",
                "The client is not allowed to use refresh tokens.",
            )
        token_hash = sha256_hex(refresh_token) if refresh_token else ""
        row = (
            OAuthRefreshToken.objects.select_for_update()
            .filter(token=token_hash)
            .first()
        )
        if row is None or row.client_id != client_id:
            raise ToolError("INVALID_GRANT", "The refresh token is invalid.")
        now = _now()
        replay_expires = _aware(row.rotation_replay_expires_at)
        if (
            row.rotation_replay_response
            and replay_expires is not None
            and replay_expires > now
        ):
            replayed = _decode_replay_response(row.rotation_replay_response)
            if replayed is not None:
                return replayed
        if row.revoked is not None:
            if row.rotated_at is not None:
                _revoke_grant_family(row, now)
                pending_error = ToolError("INVALID_GRANT", "The refresh token is invalid.")
            else:
                pending_error = ToolError("INVALID_GRANT", "The refresh token is invalid.")
        elif row.expires_at is not None and _aware(row.expires_at) <= now:
            pending_error = ToolError("INVALID_GRANT", "The refresh token has expired.")
        else:
            user = _get_user_by_id(row.user_id)
            if user is None or not user_may_sign_in(user):
                raise ToolError("INVALID_GRANT", "The account is not available.")
            resources = coerce_string_list(row.resources)
            resource = resources[0] if resources else mcp_resource()
            scopes = coerce_string_list(row.scopes)
            access = create_access_token(
                user,
                client_id,
                scopes,
                resource,
                session_id=row.session_id,
                authorization_code_id=row.authorization_code_id,
                refresh_id=row.id,
            )
            family_id = row.reference_id or row.id
            new_refresh_raw, _ = create_refresh_token(
                user,
                client_id,
                scopes,
                resource,
                session_id=row.session_id,
                authorization_code_id=row.authorization_code_id,
                reference_id=family_id,
            )
            ttl = int(getattr(settings, "ACCESS_TOKEN_TTL_SECONDS", AccessTokenTTLDef))
            payload = {
                "access_token": access,
                "token_type": "Bearer",
                "expires_in": ttl,
                "scope": " ".join(scopes),
                "refresh_token": new_refresh_raw,
            }
            row.revoked = now
            row.rotated_at = now
            row.rotation_replay_response = _encode_replay_response(payload)
            row.rotation_replay_expires_at = now + timedelta(seconds=RefreshReplayTTL)
            row.save(
                update_fields=[
                    "revoked",
                    "rotated_at",
                    "rotation_replay_response",
                    "rotation_replay_expires_at",
                ]
            )
    if pending_error is not None:
        raise pending_error
    return payload or {}


GrantAuthorizationCode = grant_authorization_code
GrantRefreshToken = grant_refresh_token


# ---------------------------------------------------------------------------
# Metadata and redirects
# ---------------------------------------------------------------------------


def authorization_metadata() -> dict[str, Any]:
    base = base_url()
    return {
        "issuer": issuer(),
        "authorization_endpoint": base + "/api/auth/oauth2/authorize",
        "token_endpoint": base + "/api/auth/oauth2/token",
        "jwks_uri": base + "/api/auth/jwks",
        "userinfo_endpoint": base + "/api/auth/oauth2/userinfo",
        "revocation_endpoint": base + "/api/auth/oauth2/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": [
            "none",
            "client_secret_basic",
            "client_secret_post",
        ],
        "scopes_supported": list(OAuthScopes),
        "resource_indicators_supported": True,
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
        "response_modes_supported": ["query"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
    }


AuthorizationMetadata = authorization_metadata


def protected_resource_metadata(resource: str) -> dict[str, Any]:
    return {
        "resource": resource,
        "authorization_servers": [issuer()],
        "bearer_methods_supported": ["header"],
        "scopes_supported": list(MCPScopes),
    }


ProtectedResourceMetadata = protected_resource_metadata


def oauth_error_redirect(
    redirect_uri: str,
    error_code: str,
    description: str,
    state: str = "",
) -> str:
    from urllib.parse import quote_plus

    sep = "&" if "?" in redirect_uri else "?"
    parts = [
        redirect_uri + sep + "error=" + quote_plus(error_code, safe=""),
        "error_description=" + quote_plus(description, safe=""),
    ]
    if state:
        parts.append("state=" + quote_plus(state, safe=""))
    parts.append("iss=" + quote_plus(issuer(), safe=""))
    return "&".join(parts)


OAuthErrorRedirect = oauth_error_redirect


def oauth_success_redirect(redirect_uri: str, code: str, state: str = "") -> str:
    from urllib.parse import quote_plus

    sep = "&" if "?" in redirect_uri else "?"
    parts = [
        redirect_uri + sep + "code=" + quote_plus(code, safe=""),
    ]
    if state:
        parts.append("state=" + quote_plus(state, safe=""))
    parts.append("iss=" + quote_plus(issuer(), safe=""))
    return "&".join(parts)


OAuthSuccessRedirect = oauth_success_redirect


# ---------------------------------------------------------------------------
# Requirements / provisioning
# ---------------------------------------------------------------------------


def ensure_resources() -> None:
    now = _now()
    ttl_a = int(getattr(settings, "ACCESS_TOKEN_TTL_SECONDS", AccessTokenTTLDef))
    ttl_r = int(getattr(settings, "REFRESH_TOKEN_TTL_SECONDS", RefreshTokenTTLDef))
    items = [
        (mcp_resource(), "Gymlog MCP"),
        (api_resource(), "Gymlog sync API"),
    ]
    for identifier, name in items:
        if OAuthResource.objects.filter(identifier=identifier).exists():
            continue
        OAuthResource.objects.create(
            id=str(uuid.uuid4()),
            identifier=identifier,
            name=name,
            access_token_ttl=ttl_a,
            refresh_token_ttl=ttl_r,
            allowed_scopes=list(MCPScopes),
            disabled=False,
            policy_version=1,
            created_at=now,
            updated_at=now,
        )


EnsureResources = ensure_resources


def provision_clients(base: str) -> tuple[int, int, int]:
    base = (base or "").rstrip("/")
    now = _now()
    resource_items = [
        (base + "/mcp", "Gymlog MCP"),
        (base + "/api", "Gymlog sync API"),
    ]
    scopes = list(OAuthScopes)
    with transaction.atomic():
        for identifier, name in resource_items:
            existing = OAuthResource.objects.filter(identifier=identifier).first()
            if existing is None:
                OAuthResource.objects.create(
                    id=str(uuid.uuid4()),
                    identifier=identifier,
                    name=name,
                    access_token_ttl=AccessTokenTTLDef,
                    refresh_token_ttl=RefreshTokenTTLDef,
                    allowed_scopes=list(MCPScopes),
                    disabled=False,
                    policy_version=1,
                    created_at=now,
                    updated_at=now,
                )
            else:
                OAuthResource.objects.filter(pk=existing.pk).update(
                    name=name,
                    access_token_ttl=AccessTokenTTLDef,
                    refresh_token_ttl=RefreshTokenTTLDef,
                    allowed_scopes=list(MCPScopes),
                    policy_version=1,
                    updated_at=now,
                )
        client_items = [
            (
                "client_gymlog_spa",
                "gymlog-spa",
                "Gymlog SPA",
                [
                    "https://mishannn.github.io/gymlog/oauth/callback",
                    "http://localhost:5173/oauth/callback",
                ],
            ),
            (
                "client_gymlog_agent",
                "gymlog-agent",
                "Gymlog Agent",
                ["https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback"],
            ),
        ]
        for client_pk, client_id, name, redirects in client_items:
            existing = OAuthClient.objects.filter(client_id=client_id).first()
            if existing is None:
                OAuthClient.objects.create(
                    id=client_pk,
                    client_id=client_id,
                    name=name,
                    redirect_uris=list(redirects),
                    scopes=list(scopes),
                    token_endpoint_auth_method="none",
                    application_type="web",
                    grant_types=["authorization_code", "refresh_token"],
                    response_types=["code"],
                    require_pkce=True,
                    disabled=False,
                    skip_consent=False,
                    created_at=now,
                    updated_at=now,
                )
            else:
                # Deliberately preserve disabled (and skip_consent) on re-run.
                OAuthClient.objects.filter(pk=existing.pk).update(
                    name=name,
                    redirect_uris=list(redirects),
                    scopes=list(scopes),
                    updated_at=now,
                )
        links = 0
        for _, client_id, _, _ in client_items:
            for identifier, _ in resource_items:
                exists = OAuthClientResource.objects.filter(
                    client_id=client_id, resource_id=identifier
                ).exists()
                if not exists:
                    OAuthClientResource.objects.create(
                        id=str(uuid.uuid4()),
                        client_id=client_id,
                        resource_id=identifier,
                        created_at=now,
                    )
                    links += 1
    return len(resource_items), len(client_items), links


ProvisionClients = provision_clients


def required_scope_for_mcp_request(body: Any) -> str:
    messages = body if isinstance(body, list) else [body]
    needs_read = False
    for raw in messages:
        if not isinstance(raw, dict):
            continue
        method = raw.get("method")
        if method == "tools/list":
            needs_read = True
        if method == "tools/call":
            params = raw.get("params")
            name = params.get("name") if isinstance(params, dict) else ""
            if isinstance(name, str) and name in WriteTools:
                return ScopeWrite
            needs_read = True
    return ScopeRead if needs_read else ""


RequiredScopeForMCPRequest = required_scope_for_mcp_request


ValidateCIMDClientID = validate_cimd_client_id
ParseCIMDMetadata = parse_cimd_metadata
FetchCIMDMetadata = fetch_cimd_metadata
CIMDFallbackMetadata = cimd_fallback_metadata
