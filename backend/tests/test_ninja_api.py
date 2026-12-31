from django.test import Client
from django.urls import resolve


EXPECTED_PATHS = {
    "/health",
    "/api/sync",
    "/api/catalog/common",
    "/mcp",
    "/mcp/",
    "/api/auth/get-session",
    "/api/auth/sign-up/email",
    "/api/auth/sign-in/email",
    "/api/auth/sign-out",
    "/api/auth/change-password",
    "/api/auth/oauth2/register",
    "/api/auth/jwks",
    "/api/auth/oauth2/userinfo",
    "/api/auth/oauth2/revoke",
    "/api/auth/oauth2/authorize",
    "/api/auth/oauth2/consent",
    "/api/auth/oauth2/token",
    "/api/auth/spa/exchange",
    "/api/auth/spa/refresh",
    "/.well-known/oauth-protected-resource/mcp",
    "/.well-known/oauth-protected-resource/api",
    "/.well-known/oauth-authorization-server/api/auth",
    "/.well-known/oauth-authorization-server",
    "/.well-known/openid-configuration",
    "/.well-known/openid-configuration/api/auth",
    "/api/auth/.well-known/openid-configuration",
}


def test_openapi_schema_covers_every_api_route():
    client = Client()
    response = client.get("/api/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "Gymlog API"
    assert EXPECTED_PATHS <= set(schema["paths"])
    assert "get" in schema["paths"]["/api/catalog/common"]
    assert "get" in schema["paths"]["/health"]
    assert "get" in schema["paths"]["/mcp"]


def test_api_docs_are_served_by_django_ninja():
    response = Client().get("/api/docs")
    assert response.status_code == 200
    assert "text/html" in response["Content-Type"]
    assert b"swagger" in response.content.lower() or b"openapi" in response.content.lower()


def test_api_routes_resolve_to_ninja_operations_and_pages_stay_django():
    for path in ("/health", "/api/sync", "/api/catalog/common", "/mcp", "/api/auth/oauth2/token"):
        match = resolve(path)
        assert match.func.__module__.startswith("ninja."), (path, match.func.__module__)
    for path in ("/", "/sign-in", "/consent"):
        match = resolve(path)
        assert not match.func.__module__.startswith("ninja."), (path, match.func.__module__)
