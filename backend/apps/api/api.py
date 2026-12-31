"""Django Ninja API surface for every JSON/HTTP API route.

The domain handlers keep their existing carefully tested contracts (OAuth
redirects, form posts, custom status codes and error envelopes). Django Ninja
owns routing, OpenAPI metadata, schema validation for typed endpoints and the
public docs; protocol handlers are mounted as Ninja operations so there is one
API entry point and no second set of Django URL patterns.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from django.http import HttpRequest, HttpResponseBase
from ninja import NinjaAPI, Router

from apps.accounts import views as account_views
from apps.catalog_api import services as catalog_services
from apps.common.http import json_error
from apps.mcp_api import views as mcp_views
from apps.oauth import views as oauth_views
from apps.sync_api import views as sync_views

from .schemas import CommonCatalogResponse, HealthResponse

api = NinjaAPI(
    title="Gymlog API",
    version="1.0.0",
    description=(
        "Gymlog HTTP API: account/OAuth endpoints, diary sync, the public "
        "common catalog and the MCP Streamable HTTP endpoint."
    ),
    urls_namespace="gymlog_api",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

router = Router(tags=["api"])

ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def _register_legacy(
    path: str,
    handler: Callable[[HttpRequest], HttpResponseBase],
    operation_id: str,
    *,
    tags: Iterable[str] = ("api",),
) -> None:
    """Expose an existing protocol handler through Django Ninja.

    All methods reach the handler so its established 405 envelopes, OAuth
    error payloads, redirects and content types remain byte-for-byte stable.
    The wrapped operation only accepts ``request``; Ninja therefore does not
    consume or re-parse JSON/form bodies before the handler does.
    """

    def operation(request: HttpRequest) -> HttpResponseBase:
        return handler(request)

    operation.__name__ = operation_id.replace("-", "_")
    router.add_api_operation(
        path,
        ALL_METHODS,
        operation,
        auth=None,
        operation_id=operation_id,
        tags=list(tags),
    )


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@router.get("/health", response=HealthResponse, auth=None, tags=["health"])
def health(request: HttpRequest):
    return {"ok": True, "service": "gymlog-api"}


# ---------------------------------------------------------------------------
# Catalog (typed Ninja operation)
# ---------------------------------------------------------------------------


@router.api_operation(
    ALL_METHODS,
    "/api/catalog/common",
    response=CommonCatalogResponse,
    auth=None,
    operation_id="catalog_common",
    tags=["catalog"],
)
def common_catalog(request: HttpRequest):
    if request.method != "GET":
        return json_error(405, "NOT_FOUND", "Method Not Allowed")
    return catalog_services.get_common_catalog(request.GET.get("knownRevision"))


# ---------------------------------------------------------------------------
# Diary and personal catalog sync
# ---------------------------------------------------------------------------

_register_legacy("/api/sync", sync_views.sync_view, "sync", tags=("sync",))

# ---------------------------------------------------------------------------
# Account / auth JSON endpoints
# ---------------------------------------------------------------------------

_register_legacy(
    "/api/auth/get-session",
    account_views.api_get_session,
    "auth_get_session",
    tags=("auth",),
)
_register_legacy(
    "/api/auth/sign-up/email",
    account_views.api_sign_up_email,
    "auth_sign_up_email",
    tags=("auth",),
)
_register_legacy(
    "/api/auth/sign-in/email",
    account_views.api_sign_in_email,
    "auth_sign_in_email",
    tags=("auth",),
)
_register_legacy(
    "/api/auth/sign-out",
    account_views.api_sign_out,
    "auth_sign_out",
    tags=("auth",),
)
_register_legacy(
    "/api/auth/change-password",
    account_views.api_change_password,
    "auth_change_password",
    tags=("auth",),
)
_register_legacy(
    "/api/auth/oauth2/register",
    account_views.api_oauth2_register,
    "auth_oauth2_register",
    tags=("auth",),
)

# ---------------------------------------------------------------------------
# OAuth 2.1 / OIDC protocol
# ---------------------------------------------------------------------------

_register_legacy("/api/auth/jwks", oauth_views.jwks, "oauth_jwks", tags=("oauth",))
_register_legacy(
    "/api/auth/oauth2/userinfo",
    oauth_views.userinfo,
    "oauth_userinfo",
    tags=("oauth",),
)
_register_legacy(
    "/api/auth/oauth2/revoke",
    oauth_views.revoke,
    "oauth_revoke",
    tags=("oauth",),
)
_register_legacy(
    "/api/auth/oauth2/authorize",
    oauth_views.authorize,
    "oauth_authorize",
    tags=("oauth",),
)
_register_legacy(
    "/api/auth/oauth2/consent",
    oauth_views.consent_json,
    "oauth_consent",
    tags=("oauth",),
)
_register_legacy(
    "/api/auth/oauth2/token",
    oauth_views.token,
    "oauth_token",
    tags=("oauth",),
)
_register_legacy(
    "/api/auth/spa/exchange",
    oauth_views.spa_exchange,
    "oauth_spa_exchange",
    tags=("oauth",),
)
_register_legacy(
    "/api/auth/spa/refresh",
    oauth_views.spa_refresh,
    "oauth_spa_refresh",
    tags=("oauth",),
)
_register_legacy(
    "/.well-known/oauth-protected-resource/mcp",
    oauth_views.protected_resource_mcp,
    "oauth_protected_resource_mcp",
    tags=("discovery",),
)
_register_legacy(
    "/.well-known/oauth-protected-resource/api",
    oauth_views.protected_resource_api,
    "oauth_protected_resource_api",
    tags=("discovery",),
)
_register_legacy(
    "/.well-known/oauth-authorization-server/api/auth",
    oauth_views.authorization_server_metadata,
    "oauth_as_metadata_api_auth",
    tags=("discovery",),
)
_register_legacy(
    "/.well-known/oauth-authorization-server",
    oauth_views.authorization_server_metadata,
    "oauth_as_metadata",
    tags=("discovery",),
)
_register_legacy(
    "/.well-known/openid-configuration",
    oauth_views.authorization_server_metadata,
    "oauth_openid_configuration",
    tags=("discovery",),
)
_register_legacy(
    "/.well-known/openid-configuration/api/auth",
    oauth_views.authorization_server_metadata,
    "oauth_openid_configuration_api_auth",
    tags=("discovery",),
)
_register_legacy(
    "/api/auth/.well-known/openid-configuration",
    oauth_views.authorization_server_metadata,
    "oauth_auth_openid_configuration",
    tags=("discovery",),
)

# ---------------------------------------------------------------------------
# MCP Streamable HTTP (JSON-RPC 2.0)
# ---------------------------------------------------------------------------

_register_legacy("/mcp", mcp_views.mcp_endpoint, "mcp", tags=("mcp",))
_register_legacy("/mcp/", mcp_views.mcp_endpoint, "mcp_slash", tags=("mcp",))

api.add_router("", router)
