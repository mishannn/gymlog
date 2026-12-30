from django.urls import path

from . import views

urlpatterns = [
    path("consent", views.consent_page, name="oauth_consent"),
    path("api/auth/jwks", views.jwks, name="oauth_jwks"),
    path("api/auth/oauth2/register", views.dynamic_registration_disabled, name="oauth_register_disabled"),
    path("api/auth/oauth2/userinfo", views.userinfo, name="oauth_userinfo"),
    path("api/auth/oauth2/revoke", views.revoke, name="oauth_revoke"),
    path("api/auth/oauth2/authorize", views.authorize, name="oauth_authorize"),
    path("api/auth/oauth2/consent", views.consent_json, name="oauth_consent_json"),
    path("api/auth/oauth2/token", views.token, name="oauth_token"),
    path("api/auth/spa/exchange", views.spa_exchange, name="oauth_spa_exchange"),
    path("api/auth/spa/refresh", views.spa_refresh, name="oauth_spa_refresh"),
    path(
        ".well-known/oauth-protected-resource/mcp",
        views.protected_resource_mcp,
        name="oauth_protected_resource_mcp",
    ),
    path(
        ".well-known/oauth-protected-resource/api",
        views.protected_resource_api,
        name="oauth_protected_resource_api",
    ),
    path(
        ".well-known/oauth-authorization-server/api/auth",
        views.authorization_server_metadata,
        name="oauth_as_metadata_api_auth",
    ),
    path(
        ".well-known/oauth-authorization-server",
        views.authorization_server_metadata,
        name="oauth_as_metadata",
    ),
    path(
        ".well-known/openid-configuration",
        views.authorization_server_metadata,
        name="oauth_openid_configuration",
    ),
    path(
        ".well-known/openid-configuration/api/auth",
        views.authorization_server_metadata,
        name="oauth_openid_configuration_api_auth",
    ),
    path(
        "api/auth/.well-known/openid-configuration",
        views.authorization_server_metadata,
        name="oauth_auth_openid_configuration",
    ),
]
