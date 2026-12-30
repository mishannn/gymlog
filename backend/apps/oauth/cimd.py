"""OAuth Client ID Metadata Documents (draft-ietf-oauth-client-id-metadata-document-03).

This module mirrors backend/internal/oauth/cimd.go and cimd_fallback.go:
HTTPS-only client identifier URLs, hardened fetching (no redirects, 5 KiB cap,
JSON content type, public IP pinning to prevent DNS rebinding) and pinned
fallback documents for well-known MCP clients whose metadata endpoints block
server-side fetches.
"""

from __future__ import annotations

import copy
import ipaddress
import json
import re
import socket
import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

import httpcore
import httpx
from httpcore._backends.sync import SyncStream

from .redirects import (
    SPECIAL_USE_PREFIXES,
    IsAllowedRedirectURI,
    IsPrivateHostname,
)

MAX_DOCUMENT_BYTES = 5 * 1024
CACHE_TTL_SECONDS = 60 * 60
CIMD_MAX_DOCUMENT_BYTES = MAX_DOCUMENT_BYTES
CIMD_CACHE_TTL_SECONDS = CACHE_TTL_SECONDS

SUPPORTED_GRANT_TYPES = ["authorization_code", "refresh_token"]
SUPPORTED_RESPONSE_TYPES = ["code"]

_SPECIAL_USE_PREFIXES = SPECIAL_USE_PREFIXES

_NUMERIC_HOST_RE = re.compile(r"^(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+)){0,3}$")


class CIMDError(Exception):
    """Failure resolving a Client ID Metadata Document.

    Transient failures (network errors, timeouts, 5xx) keep previously cached
    metadata usable; terminal failures invalidate it.
    """

    def __init__(self, message: str, *, transient: bool = False):
        super().__init__(message)
        self.transient = transient


def cimd_terminal(message: str) -> CIMDError:
    return CIMDError(message, transient=False)


def cimd_transient(message: str) -> CIMDError:
    return CIMDError(message, transient=True)


def is_transient_cimd_error(error: BaseException | None) -> bool:
    return isinstance(error, CIMDError) and error.transient


def validate_cimd_client_id(client_id: str) -> None:
    if not isinstance(client_id, str) or client_id == "":
        raise ValueError("invalid client identifier URL length")
    if len(client_id.encode("utf-8")) > 2048:
        raise ValueError("invalid client identifier URL length")
    if any(
        ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() or ch == "\\"
        for ch in client_id
    ):
        raise ValueError("client identifier URL contains whitespace")
    try:
        u = urlsplit(client_id)
    except Exception as exc:
        raise ValueError("client identifier URL is malformed") from exc
    if u.scheme != "https" or u.netloc == "":
        raise ValueError("client identifier URL must be an absolute https URL")
    try:
        _ = u.port
    except ValueError as exc:
        raise ValueError("client identifier URL is malformed") from exc
    if "@" in u.netloc or u.username is not None or u.password is not None:
        raise ValueError("client identifier URL must not contain userinfo")
    if "%" in u.netloc:
        raise ValueError("client identifier URL must not contain percent-encoded host")
    if "#" in client_id or u.fragment != "":
        raise ValueError("client identifier URL must not contain a fragment")
    if "?" in client_id or u.query != "":
        raise ValueError("client identifier URL must not contain a query")
    if u.path == "" or u.path == "/":
        raise ValueError("client identifier URL must contain a path other than /")
    for path_value in (u.path, unquote(u.path), unquote(unquote(u.path))):
        for segment in path_value.split("/"):
            if segment in (".", "..") or "\\" in segment:
                raise ValueError("client identifier URL must not contain dot path segments")
    host = (u.hostname or "").lower()
    if host == "" or IsPrivateHostname(host):
        raise ValueError("client identifier URL must use a public hostname")
    if _NUMERIC_HOST_RE.fullmatch(host) or ":" in host:
        raise ValueError("client identifier URL must not be an IP literal")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("client identifier URL must not be an IP literal")
    if not IsAllowedRedirectURI(f"https://{host}/x"):
        raise ValueError("client identifier URL must use a valid hostname")


ValidateCIMDClientID = validate_cimd_client_id


def is_special_use_addr(addr: Any) -> bool:
    if isinstance(addr, str):
        try:
            addr = ipaddress.ip_address(addr)
        except ValueError:
            return True
    if not isinstance(addr, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if (
        not addr.is_global
        or addr.is_private
        or addr.is_multicast
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_unspecified
        or addr.is_reserved
    ):
        return True
    for prefix in _SPECIAL_USE_PREFIXES:
        if addr.version == prefix.version and addr in prefix:
            return True
    return False


class PinnedSyncBackend(httpcore.SyncBackend):
    """Resolves a hostname once, validates every address and pins the socket."""

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ) -> SyncStream:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise httpcore.ConnectError(str(exc)) from exc
        if not infos:
            raise httpcore.ConnectError(f"no addresses for {host}")
        targets: list[tuple[str, int]] = []
        seen: set[tuple[str, int]] = set()
        for info in infos:
            sockaddr = info[4]
            ip_text = sockaddr[0]
            try:
                addr = ipaddress.ip_address(ip_text)
            except ValueError as exc:
                raise httpcore.ConnectError(f"invalid address for {host}") from exc
            if is_special_use_addr(addr):
                raise httpcore.ConnectError(
                    f'client metadata host "{host}" resolves to a special-use address'
                )
            target = (addr.compressed, port)
            if target not in seen:
                seen.add(target)
                targets.append(target)
        last_error: Exception | None = None
        source_address = None if local_address is None else (local_address, 0)
        for target_host, target_port in targets:
            try:
                sock = socket.create_connection(
                    (target_host, target_port),
                    timeout,
                    source_address=source_address,
                )
                for option in socket_options or []:
                    sock.setsockopt(*option)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                return SyncStream(sock)
            except socket.timeout as exc:
                last_error = httpcore.ConnectTimeout(str(exc))
            except OSError as exc:
                last_error = httpcore.ConnectError(str(exc))
        if last_error is not None:
            raise last_error
        raise httpcore.ConnectError(f"could not connect to {host}")


class PinnedHTTPTransport(httpx.HTTPTransport):
    def __init__(self):
        super().__init__(
            verify=True,
            trust_env=False,
            http1=True,
            http2=False,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
            retries=0,
        )
        old_pool = self._pool
        ssl_context = httpx.create_ssl_context(verify=True, trust_env=False)
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl_context,
            max_connections=1,
            max_keepalive_connections=0,
            keepalive_expiry=0.0,
            http1=True,
            http2=False,
            retries=0,
            network_backend=PinnedSyncBackend(),
        )
        try:
            old_pool.close()
        except Exception:
            pass


def new_cimd_http_client() -> httpx.Client:
    return httpx.Client(
        transport=PinnedHTTPTransport(),
        timeout=httpx.Timeout(8.0, connect=4.0, read=4.0, write=4.0, pool=4.0),
        follow_redirects=False,
        trust_env=False,
    )


def is_json_content_type(value: str | None) -> bool:
    if not value:
        return False
    pieces = value.split(";")
    media_type = pieces[0].strip().lower()
    if not media_type or "/" not in media_type:
        return False
    for param in pieces[1:]:
        if "=" not in param:
            return False
    return media_type == "application/json" or (
        media_type.startswith("application/") and media_type.endswith("+json")
    )


def fetch_cimd_document(client_id: str, client: httpx.Client | None = None) -> dict[str, Any]:
    try:
        validate_cimd_client_id(client_id)
    except ValueError as exc:
        raise CIMDError(str(exc)) from exc
    if client is None:
        client = new_cimd_http_client()
        owned = True
    else:
        owned = False
    try:
        try:
            with client.stream(
                "GET",
                client_id,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "gymlog-api (OAuth CIMD)",
                },
                follow_redirects=False,
            ) as response:
                status = response.status_code
                if status != 200:
                    transient = (
                        status >= 500
                        or status == 429
                        or status == 408
                    )
                    raise CIMDError(
                        f"client metadata endpoint returned HTTP {status}",
                        transient=transient,
                    )
                if not is_json_content_type(response.headers.get("content-type")):
                    raise cimd_terminal("client metadata document must be served as JSON")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_DOCUMENT_BYTES:
                        raise cimd_terminal(
                            f"client metadata document exceeds {MAX_DOCUMENT_BYTES} bytes"
                        )
        except CIMDError:
            raise
        except httpx.TimeoutException as exc:
            raise cimd_transient(f"could not fetch client metadata: {exc}") from exc
        except (httpx.HTTPError, OSError) as exc:
            raise cimd_transient(f"could not fetch client metadata: {exc}") from exc
        try:
            metadata = json.loads(bytes(body).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise cimd_terminal("client metadata document is not a JSON object") from exc
        if not isinstance(metadata, dict):
            raise cimd_terminal("client metadata document is not a JSON object")
        return metadata
    finally:
        if owned:
            client.close()


# Expose ssl in module namespace so monkeypatching TLS-related helpers is easy.
_ = ssl


def fetch_cimd(client_id: str, client: httpx.Client | None = None) -> dict[str, Any]:
    try:
        validate_cimd_client_id(client_id)
    except ValueError as exc:
        raise CIMDError(str(exc)) from exc
    return fetch_cimd_document(client_id, client=client)


def _fallback_metadata(client_id: str) -> dict[str, Any] | None:
    doc = cimd_fallback_documents.get(client_id)
    if doc is None:
        return None
    return copy.deepcopy(doc)


def fetch_cimd_metadata(
    client_id: str,
    fetch: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch metadata live and fall back to a pinned copy for known clients."""
    try:
        if fetch is not None:
            try:
                metadata = fetch(client_id)
            except CIMDError:
                raise
            except Exception as exc:  # noqa: BLE001 - hook failures are transient
                raise cimd_transient(f"could not fetch client metadata: {exc}") from exc
        else:
            try:
                metadata = fetch_cimd(client_id)
            except CIMDError:
                raise
            except Exception as exc:  # noqa: BLE001 - unexpected fetcher failures
                raise cimd_transient(f"could not fetch client metadata: {exc}") from exc
    except CIMDError as exc:
        fallback = _fallback_metadata(client_id)
        if fallback is not None:
            return fallback
        raise exc
    return metadata


@dataclass
class CIMDClientMetadata:
    client_id: str
    client_name: str
    redirect_uris: list[str]
    grant_types: list[str]
    response_types: list[str]
    token_endpoint_auth_method: str

    # CamelCase aliases useful to callers porting Go code.
    @property
    def ClientID(self):
        return self.client_id

    @property
    def ClientName(self):
        return self.client_name

    @property
    def RedirectURIs(self):
        return self.redirect_uris

    @property
    def GrantTypes(self):
        return self.grant_types

    @property
    def ResponseTypes(self):
        return self.response_types

    @property
    def TokenEndpointAuthMethod(self):
        return self.token_endpoint_auth_method


def _string_list(value: Any) -> list[str] | None:
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            if not isinstance(item, str):
                return None
            out.append(item)
        return out
    return None


def _intersect_strings(declared: list[str], supported: list[str]) -> list[str]:
    supported_set = set(supported)
    seen: set[str] = set()
    out: list[str] = []
    for item in declared:
        if item in supported_set and item not in seen:
            out.append(item)
            seen.add(item)
    return out


def _select_auth_method(raw: dict[str, Any]) -> str:
    singular: str | None = None
    has_singular = False
    if "token_endpoint_auth_method" in raw and raw["token_endpoint_auth_method"] is not None:
        value = raw["token_endpoint_auth_method"]
        if not isinstance(value, str):
            raise cimd_terminal("token_endpoint_auth_method must be a string")
        singular = value
        has_singular = True
    plural: list[str] | None = None
    has_plural = False
    if (
        "token_endpoint_auth_methods_supported" in raw
        and raw["token_endpoint_auth_methods_supported"] is not None
    ):
        value = raw["token_endpoint_auth_methods_supported"]
        parsed = _string_list(value)
        if parsed is None or len(parsed) == 0:
            raise cimd_terminal(
                "token_endpoint_auth_methods_supported must be a non-empty string array"
            )
        plural = parsed
        has_plural = True

    def is_shared_secret(method: str) -> bool:
        return method in (
            "client_secret_post",
            "client_secret_basic",
            "client_secret_jwt",
        ) or method.startswith("client_secret")

    if has_singular and is_shared_secret(singular or ""):
        raise cimd_terminal(
            "client metadata must not use a shared-secret token endpoint auth method"
        )
    for method in plural or []:
        if is_shared_secret(method):
            raise cimd_terminal(
                "client metadata must not use a shared-secret token endpoint auth method"
            )
    if has_plural:
        if has_singular and singular not in (plural or []):
            raise cimd_terminal(
                "token_endpoint_auth_method must be included in token_endpoint_auth_methods_supported"
            )
        if "none" in (plural or []):
            return "none"
        raise cimd_terminal(
            "client does not support a token endpoint auth method accepted by this server"
        )
    if has_singular:
        if singular == "none":
            return "none"
        raise cimd_terminal(
            "client does not support a token endpoint auth method accepted by this server"
        )
    # Neither property is present: the CIMD specification default is "none".
    return "none"


def parse_cimd_metadata(client_id: str, raw: Any) -> CIMDClientMetadata:
    if raw is None or not isinstance(raw, dict):
        raise cimd_terminal("client metadata document is empty")
    for field in ("client_secret", "client_secret_expires_at"):
        if field in raw:
            raise cimd_terminal(f"client metadata must not contain {field}")
    if "jwks" in raw and "jwks_uri" in raw:
        raise cimd_terminal("client metadata must not contain both jwks and jwks_uri")

    cid = raw.get("client_id")
    if not isinstance(cid, str) or cid == "":
        raise cimd_terminal("client metadata must contain client_id")
    if cid != client_id:
        raise cimd_terminal(
            "client metadata client_id does not match the client identifier URL"
        )

    name = raw.get("client_name")
    if not isinstance(name, str) or name.strip() == "":
        raise cimd_terminal("client metadata must contain client_name")
    name = name.strip()[:200]

    if "redirect_uris" not in raw or raw["redirect_uris"] is None:
        raise cimd_terminal("client metadata must contain redirect_uris")
    redirect_uris = _string_list(raw["redirect_uris"])
    if redirect_uris is None or len(redirect_uris) == 0 or len(redirect_uris) > 20:
        raise cimd_terminal(
            "client metadata redirect_uris must contain between 1 and 20 URLs"
        )
    for uri in redirect_uris:
        if not IsAllowedRedirectURI(uri):
            raise cimd_terminal("client metadata contains a disallowed redirect URI")

    auth_method = _select_auth_method(raw)

    grant_types = ["authorization_code"]
    if "grant_types" in raw and raw["grant_types"] is not None:
        parsed = _string_list(raw["grant_types"])
        if parsed is None or len(parsed) == 0:
            raise cimd_terminal("client metadata grant_types must be a non-empty string array")
        grant_types = parsed
    grant_types = _intersect_strings(grant_types, SUPPORTED_GRANT_TYPES)
    if "authorization_code" not in grant_types:
        raise cimd_terminal(
            "client metadata must include the authorization_code grant type"
        )

    response_types = ["code"]
    if "response_types" in raw and raw["response_types"] is not None:
        parsed = _string_list(raw["response_types"])
        if parsed is None or len(parsed) == 0:
            raise cimd_terminal(
                "client metadata response_types must be a non-empty string array"
            )
        response_types = parsed
    response_types = _intersect_strings(response_types, SUPPORTED_RESPONSE_TYPES)
    if "code" not in response_types:
        raise cimd_terminal("client metadata must include the code response type")

    return CIMDClientMetadata(
        client_id=client_id,
        client_name=name,
        redirect_uris=redirect_uris,
        grant_types=grant_types,
        response_types=response_types,
        token_endpoint_auth_method=auth_method,
    )


ParseCIMDMetadata = parse_cimd_metadata


def _load_fallback_documents() -> dict[str, dict[str, Any]]:
    directory = Path(__file__).resolve().parent / "cimd_fallbacks"
    docs: dict[str, dict[str, Any]] = {}
    if not directory.is_dir():
        return docs
    for path in sorted(directory.glob("*.json")):
        with path.open("r", encoding="utf-8") as handle:
            doc = json.load(handle)
        client_id = doc.get("client_id") if isinstance(doc, dict) else None
        if not isinstance(client_id, str) or client_id == "":
            raise RuntimeError(f"CIMD fallback {path.name} has no client_id")
        if client_id in docs:
            raise RuntimeError(f'duplicate CIMD fallback client_id "{client_id}"')
        docs[client_id] = doc
    return docs


cimd_fallback_documents: dict[str, dict[str, Any]] = _load_fallback_documents()
CIMD_FALLBACK_DOCUMENTS = cimd_fallback_documents


def cimd_fallback_metadata(client_id: str) -> dict[str, Any] | None:
    doc = cimd_fallback_documents.get(client_id)
    if doc is None:
        return None
    return copy.deepcopy(doc)


# Go-style aliases.
CIMDError = CIMDError
