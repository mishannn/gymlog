from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings, get_settings
from ..errors import ApiAuthError, ToolError
from ..models import (
    Jwk,
    OauthAccessToken,
    OauthAuthorizationCode,
    OauthClient,
    OauthConsent,
    OauthRefreshToken,
    OauthResource,
    User,
)
from ..security import constant_time_equal, sha256_hex
from .accounts import approval_status
from .db_utils import insert_ignore

SCOPES = {"read": "gymlog:read", "write": "gymlog:write"}
MCP_SCOPES = (SCOPES["read"], SCOPES["write"])
OAUTH_SCOPES = ("openid", "profile", "email", "offline_access", *MCP_SCOPES)
WRITE_TOOLS = {
    "log_workout",
    "append_sets",
    "update_set",
    "delete_set",
    "delete_workout",
    "create_custom_exercise",
    "set_profile",
    "undo_last_change",
}
AUTHORIZATION_CODE_TTL = 5 * 60
CONSENT_TTL = 5 * 60


def _base(settings: Settings) -> str:
    return settings.base_url


def issuer(settings: Settings | None = None) -> str:
    return f"{_base(settings or get_settings())}/api/auth"


def is_allowed_redirect_uri(value: str) -> bool:
    try:
        url = urlparse(value)
        if url.username or url.password or url.fragment:
            return False
        if url.scheme == "https":
            return True
        if url.scheme != "http":
            return False
        return url.hostname in ("localhost", "127.0.0.1", "::1")
    except ValueError:
        return False


def is_public_https_url(value: str) -> bool:
    try:
        url = urlparse(value)
        if url.username or url.password or url.fragment:
            return False
        return url.scheme == "https" and not is_private_hostname(url.hostname or "")
    except ValueError:
        return False


def is_private_hostname(hostname: str) -> bool:
    host = hostname.lower()
    if host == "localhost" or host.endswith((".localhost", ".local")):
        return True
    if host.startswith("[") or ":" in host:
        return True
    parts = host.split(".")
    if len(parts) == 4 and all(part.isdigit() for part in parts):
        a, b = int(parts[0]), int(parts[1])
        return (
            a == 0
            or a == 10
            or a == 127
            or (a == 100 and 64 <= b <= 127)
            or (a == 169 and b == 254)
            or (a == 172 and 16 <= b <= 31)
            or (a == 192 and b == 168)
            or a >= 224
        )
    return False


async def get_or_create_jwk(session: AsyncSession) -> Jwk:
    row = await session.get(Jwk, "gymlog-rs256")
    if row:
        return row
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    now = datetime.now(UTC)
    await insert_ignore(
        session,
        Jwk,
        {
            "id": "gymlog-rs256",
            "publicKey": public_pem,
            "privateKey": private_pem,
            "createdAt": now,
            "alg": "RS256",
            "crv": "RSA",
        },
    )
    row = await session.get(Jwk, "gymlog-rs256")
    if row is None:  # pragma: no cover - impossible after insert
        raise RuntimeError("Could not create JWKS")
    return row


def jwks_document(row: Jwk) -> dict[str, Any]:
    public_key = serialization.load_pem_public_key(row.public_key.encode("utf-8"))
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public_key))
    jwk.update({"kid": row.id, "alg": "RS256", "use": "sig"})
    return {"keys": [jwk]}


def _decode_unverified(token: str) -> dict:
    try:
        return jwt.decode(token, options={"verify_signature": False})
    except jwt.InvalidTokenError as error:
        raise ApiAuthError(401, "Invalid access token.", 'Bearer error="invalid_token"') from error


async def create_access_token(
    session: AsyncSession,
    *,
    user: User,
    client_id: str,
    scopes: list[str],
    resource: str,
    session_id: str | None = None,
    auth_code_id: str | None = None,
    refresh_id: str | None = None,
    settings: Settings | None = None,
) -> str:
    settings = settings or get_settings()
    key_row = await get_or_create_jwk(session)
    now = int(time.time())
    jti = str(uuid.uuid4())
    claims = {
        "iss": issuer(settings),
        "aud": resource,
        "sub": user.id,
        "email": user.email,
        "name": user.name,
        "scope": " ".join(scopes),
        "client_id": client_id,
        "iat": now,
        "exp": now + settings.access_token_ttl_seconds,
        "jti": jti,
    }
    token = jwt.encode(
        claims,
        key_row.private_key,
        algorithm="RS256",
        headers={"kid": key_row.id},
    )
    session.add(
        OauthAccessToken(
            id=jti,
            token=token,
            client_id=client_id,
            session_id=session_id,
            user_id=user.id,
            authorization_code_id=auth_code_id,
            refresh_id=refresh_id,
            resources=[resource],
            expires_at=datetime.fromtimestamp(claims["exp"], UTC),
            created_at=datetime.now(UTC),
            scopes=scopes,
        )
    )
    return token


async def create_id_token(
    session: AsyncSession,
    *,
    user: User,
    client_id: str,
    settings: Settings | None = None,
) -> str:
    settings = settings or get_settings()
    key_row = await get_or_create_jwk(session)
    now = int(time.time())
    claims = {
        "iss": issuer(settings),
        "sub": user.id,
        "aud": client_id,
        "iat": now,
        "exp": now + settings.access_token_ttl_seconds,
        "email": user.email,
        "email_verified": bool(user.email_verified),
        "name": user.name,
    }
    return jwt.encode(
        claims,
        key_row.private_key,
        algorithm="RS256",
        headers={"kid": key_row.id},
    )


async def verify_userinfo_token(
    session: AsyncSession, token: str, settings: Settings | None = None
) -> dict[str, Any]:
    settings = settings or get_settings()
    key_row = await get_or_create_jwk(session)
    try:
        claims = jwt.decode(
            token,
            key_row.public_key,
            algorithms=["RS256"],
            issuer=[issuer(settings), settings.base_url],
            options={"verify_aud": False, "require": ["exp", "sub", "iss", "jti"]},
        )
    except jwt.InvalidTokenError as error:
        raise ApiAuthError(401, "Invalid access token.", 'Bearer error="invalid_token"') from error
    row = await session.get(OauthAccessToken, str(claims.get("jti") or ""))
    if row is None or row.revoked is not None:
        raise ApiAuthError(401, "Access token has been revoked.", 'Bearer error="invalid_token"')
    if row.expires_at and row.expires_at.replace(
        tzinfo=UTC if row.expires_at.tzinfo is None else row.expires_at.tzinfo
    ) < datetime.now(UTC):
        raise ApiAuthError(401, "Access token has expired.", 'Bearer error="invalid_token"')
    user = await session.get(User, str(claims.get("sub")))
    if user is None or user.banned:
        raise ApiAuthError(401, "Access token owner is not available.", 'Bearer error="invalid_token"')
    if await approval_status(session, user.id) not in (None, "approved"):
        raise ApiAuthError(401, "Account is not approved.", 'Bearer error="invalid_token"')
    return {
        "sub": user.id,
        "email": user.email,
        "email_verified": bool(user.email_verified),
        "name": user.name,
    }


async def create_refresh_token(
    session: AsyncSession,
    *,
    user: User,
    client_id: str,
    scopes: list[str],
    resource: str,
    session_id: str | None = None,
    auth_code_id: str | None = None,
    settings: Settings | None = None,
) -> tuple[str, OauthRefreshToken]:
    settings = settings or get_settings()
    raw = secrets.token_urlsafe(40)
    now = datetime.now(UTC)
    row = OauthRefreshToken(
        id=str(uuid.uuid4()),
        token=sha256_hex(raw),
        client_id=client_id,
        session_id=session_id,
        user_id=user.id,
        authorization_code_id=auth_code_id,
        resources=[resource],
        expires_at=now + timedelta(seconds=settings.refresh_token_ttl_seconds),
        created_at=now,
        revoked=None,
        rotated_at=None,
        scopes=scopes,
    )
    session.add(row)
    return raw, row


async def find_refresh_token(session: AsyncSession, raw: str) -> OauthRefreshToken | None:
    return (
        await session.execute(
            select(OauthRefreshToken)
            .where(OauthRefreshToken.token == sha256_hex(raw))
            .limit(1)
        )
    ).scalar_one_or_none()


async def issue_authorization_code(
    session: AsyncSession,
    *,
    client_id: str,
    user_id: str,
    session_id: str | None,
    redirect_uri: str,
    scopes: list[str],
    resources: list[str],
    code_challenge: str,
    code_challenge_method: str = "S256",
    ttl: int = AUTHORIZATION_CODE_TTL,
) -> tuple[str, OauthAuthorizationCode]:
    raw = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    row = OauthAuthorizationCode(
        id=sha256_hex(raw),
        client_id=client_id,
        user_id=user_id,
        session_id=session_id,
        redirect_uri=redirect_uri,
        scopes=scopes,
        resources=resources,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        expires_at=now + timedelta(seconds=ttl),
        created_at=now,
        consumed_at=None,
    )
    session.add(row)
    return raw, row


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


async def consume_authorization_code(
    session: AsyncSession,
    *,
    code: str,
    client_id: str,
    redirect_uri: str,
    code_verifier: str | None,
) -> OauthAuthorizationCode:
    row = await session.get(OauthAuthorizationCode, sha256_hex(code))
    if row is None or row.consumed_at is not None:
        raise ToolError("INVALID_INPUT", "Authorization code is invalid or already used.")
    if row.expires_at.replace(tzinfo=UTC if row.expires_at.tzinfo is None else row.expires_at.tzinfo) < datetime.now(UTC):
        raise ToolError("INVALID_INPUT", "Authorization code has expired.")
    if row.client_id != client_id or row.redirect_uri != redirect_uri:
        raise ToolError("INVALID_INPUT", "Authorization code does not match the request.")
    if code_verifier is None or not constant_time_equal(
        pkce_challenge(code_verifier), row.code_challenge
    ):
        raise ToolError("INVALID_INPUT", "PKCE verification failed.")
    row.consumed_at = datetime.now(UTC)
    await session.flush()
    return row


async def get_client(session: AsyncSession, client_id: str) -> OauthClient | None:
    return (
        await session.execute(
            select(OauthClient).where(OauthClient.client_id == client_id).limit(1)
        )
    ).scalar_one_or_none()


async def _fetch_cimd(client_id: str) -> dict[str, Any] | None:
    if not is_public_https_url(client_id):
        return None
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            response = await client.get(client_id, headers={"accept": "application/json"})
    except httpx.HTTPError:
        return None
    if response.status_code >= 300:
        return None
    try:
        metadata = response.json()
    except ValueError:
        return None
    if not isinstance(metadata, dict):
        return None
    if metadata.get("client_id") not in (None, client_id):
        return None
    redirect_uris = metadata.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not redirect_uris or len(redirect_uris) > 20:
        return None
    if not all(isinstance(uri, str) and is_allowed_redirect_uri(uri) for uri in redirect_uris):
        return None
    return {
        "client_id": client_id,
        "client_name": metadata.get("client_name") or metadata.get("name") or client_id,
        "redirect_uris": redirect_uris,
        "token_endpoint_auth_method": metadata.get("token_endpoint_auth_method") or "none",
        "grant_types": metadata.get("grant_types") or ["authorization_code", "refresh_token"],
        "response_types": metadata.get("response_types") or ["code"],
    }


async def resolve_client(session: AsyncSession, client_id: str) -> OauthClient | None:
    client = await get_client(session, client_id)
    if client:
        return client
    metadata = await _fetch_cimd(client_id)
    if not metadata:
        return None
    now = datetime.now(UTC)
    client = OauthClient(
        id=str(uuid.uuid4()),
        client_id=client_id,
        client_discovery_id=client_id,
        client_secret=None,
        disabled=False,
        skip_consent=False,
        scopes=list(OAUTH_SCOPES),
        name=str(metadata["client_name"])[:200],
        redirect_uris=metadata["redirect_uris"],
        token_endpoint_auth_method="none",
        application_type="web",
        grant_types=metadata["grant_types"],
        response_types=metadata["response_types"],
        require_pkce=True,
        created_at=now,
        updated_at=now,
    )
    session.add(client)
    await session.flush()
    return client


def requested_resources(resource: str | None, settings: Settings) -> list[str]:
    if not resource:
        return [settings.mcp_resource]
    values = [part.strip() for part in resource.split(" ") if part.strip()]
    if len(values) > 1:
        raise ToolError("INVALID_INPUT", "Only one resource is supported.")
    return values or [settings.mcp_resource]


def validate_scopes(client: OauthClient, scopes: list[str]) -> list[str]:
    allowed = set(client.scopes or OAUTH_SCOPES)
    for scope in scopes:
        if scope not in OAUTH_SCOPES or scope not in allowed:
            raise ToolError("INVALID_INPUT", f"Unknown or disallowed scope: {scope}")
    return scopes


async def has_consent(
    session: AsyncSession,
    *,
    user_id: str,
    client_id: str,
    scopes: list[str],
    resources: list[str],
) -> bool:
    rows = (
        await session.execute(
            select(OauthConsent).where(
                OauthConsent.user_id == user_id, OauthConsent.client_id == client_id
            )
        )
    ).scalars().all()
    for row in rows:
        if set(row.scopes or []).issuperset(scopes) and set(row.resources or []).issuperset(
            resources
        ):
            return True
    return False


async def save_consent(
    session: AsyncSession,
    *,
    user_id: str,
    client_id: str,
    scopes: list[str],
    resources: list[str],
) -> None:
    rows = (
        await session.execute(
            select(OauthConsent).where(
                OauthConsent.user_id == user_id, OauthConsent.client_id == client_id
            )
        )
    ).scalars().all()
    now = datetime.now(UTC)
    if rows:
        row = rows[0]
        row.scopes = scopes
        row.resources = resources
        row.updated_at = now
        return
    session.add(
        OauthConsent(
            id=str(uuid.uuid4()),
            client_id=client_id,
            user_id=user_id,
            scopes=scopes,
            resources=resources,
            created_at=now,
            updated_at=now,
        )
    )


async def ensure_resources(session: AsyncSession, settings: Settings) -> None:
    now = datetime.now(UTC)
    resources = [
        (settings.mcp_resource, "Gymlog MCP"),
        (settings.api_resource, "Gymlog sync API"),
    ]
    for identifier, name in resources:
        existing = (
            await session.execute(
                select(OauthResource).where(OauthResource.identifier == identifier).limit(1)
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                OauthResource(
                    id=str(uuid.uuid4()),
                    identifier=identifier,
                    name=name,
                    access_token_ttl=settings.access_token_ttl_seconds,
                    refresh_token_ttl=settings.refresh_token_ttl_seconds,
                    allowed_scopes=list(MCP_SCOPES),
                    disabled=False,
                    policy_version=1,
                    created_at=now,
                    updated_at=now,
                )
            )


async def verify_access_token(
    session: AsyncSession,
    token: str,
    *,
    audience: str,
    required_scopes: list[str] | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    _decode_unverified(token)
    try:
        key_row = await get_or_create_jwk(session)
        claims = jwt.decode(
            token,
            key_row.public_key,
            algorithms=["RS256"],
            audience=audience,
            issuer=[issuer(settings), settings.base_url],
            options={"require": ["exp", "sub", "aud", "iss", "jti"]},
        )
    except jwt.InvalidTokenError as error:
        raise ApiAuthError(
            401,
            "Invalid access token.",
            f'Bearer error="invalid_token", resource_metadata="{settings.base_url}/.well-known/oauth-protected-resource/mcp"',
        ) from error
    jti = str(claims.get("jti") or "")
    row = await session.get(OauthAccessToken, jti)
    if row is None or row.revoked is not None:
        raise ApiAuthError(401, "Access token has been revoked.", 'Bearer error="invalid_token"')
    if row.expires_at and row.expires_at.replace(
        tzinfo=UTC if row.expires_at.tzinfo is None else row.expires_at.tzinfo
    ) < datetime.now(UTC):
        raise ApiAuthError(401, "Access token has expired.", 'Bearer error="invalid_token"')
    user = await session.get(User, str(claims.get("sub")))
    if user is None or user.banned:
        raise ApiAuthError(401, "Access token owner is not available.", 'Bearer error="invalid_token"')
    approval = await approval_status(session, user.id)
    if approval not in (None, "approved"):
        raise ApiAuthError(401, "Account is not approved.", 'Bearer error="invalid_token"')
    scopes = str(claims.get("scope") or "").split()
    for scope in required_scopes or []:
        if scope not in scopes:
            raise ApiAuthError(
                403,
                f"Missing required scope {scope}",
                f'Bearer error="insufficient_scope", scope="{scope}"',
            )
    return {"userId": user.id, "scopes": scopes, "claims": claims, "clientId": row.client_id}


async def revoke_access_token(session: AsyncSession, token: str) -> None:
    claims = _decode_unverified(token)
    row = await session.get(OauthAccessToken, str(claims.get("jti") or ""))
    if row:
        row.revoked = datetime.now(UTC)


def authorization_metadata(settings: Settings) -> dict[str, Any]:
    base = settings.base_url
    return {
        "issuer": issuer(settings),
        "authorization_endpoint": f"{base}/api/auth/oauth2/authorize",
        "token_endpoint": f"{base}/api/auth/oauth2/token",
        "jwks_uri": f"{base}/api/auth/jwks",
        "userinfo_endpoint": f"{base}/api/auth/oauth2/userinfo",
        "revocation_endpoint": f"{base}/api/auth/oauth2/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": list(OAUTH_SCOPES),
        "resource_indicators_supported": True,
        "response_modes_supported": ["query"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
    }


def protected_resource_metadata(resource: str, settings: Settings) -> dict[str, Any]:
    return {
        "resource": resource,
        "authorization_servers": [issuer(settings)],
        "bearer_methods_supported": ["header"],
        "scopes_supported": list(MCP_SCOPES),
    }


def oauth_error_redirect(
    redirect_uri: str,
    *,
    error: str,
    description: str,
    state: str | None = None,
) -> str:
    separator = "&" if "?" in redirect_uri else "?"
    params = {"error": error, "error_description": description}
    if state:
        params["state"] = state
    return f"{redirect_uri}{separator}{urlencode(params)}"


def required_scope_for_mcp_request(body: Any) -> str | None:
    messages = body if isinstance(body, list) else [body]
    needs_read = False
    for message in messages:
        if not isinstance(message, dict):
            continue
        method = message.get("method")
        if method == "tools/list":
            needs_read = True
        if method == "tools/call":
            name = (message.get("params") or {}).get("name")
            if isinstance(name, str) and name in WRITE_TOOLS:
                return SCOPES["write"]
            needs_read = True
    return SCOPES["read"] if needs_read else None
