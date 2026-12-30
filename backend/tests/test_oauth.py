import base64
import hashlib
import html
import json
import re
import socket
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import httpcore
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from apps.accounts.models import Approval
from apps.common.errors import AuthError
from apps.oauth import cimd, services
from apps.oauth.cimd import (
    CIMDError,
    PinnedSyncBackend,
    cimd_fallback_documents,
    cimd_fallback_metadata,
    fetch_cimd,
    fetch_cimd_document,
    fetch_cimd_metadata,
    is_json_content_type,
    is_special_use_addr,
    parse_cimd_metadata,
    validate_cimd_client_id,
)
from apps.oauth.models import (
    OAuthAccessToken,
    OAuthClient,
    OAuthClientResource,
    OAuthConsent,
    OAuthRefreshToken,
    OAuthResource,
)
from apps.oauth.redirects import (
    is_allowed_redirect_uri,
    redirect_uri_allowed,
    redirect_uri_allowed_for_client,
)
from apps.oauth.utils import parse_query_pairs, verify_signed_oauth_query
from apps.oauth.views import CSRF_COOKIE

pytestmark = pytest.mark.django_db

TEST_REDIRECT = "https://mishannn.github.io/gymlog/oauth/callback"


def make_user(email="user@example.com", name="Test User", approved=True, banned=False):
    User = get_user_model()
    user = User.objects.create_user(email=email, password="password12345", name=name)
    if approved:
        Approval.objects.update_or_create(
            user=user,
            defaults={"status": Approval.Status.APPROVED, "requested_at": 0, "reviewed_at": 0},
        )
    else:
        Approval.objects.update_or_create(
            user=user,
            defaults={"status": Approval.Status.PENDING, "requested_at": 0},
        )
        if not banned:
            user.banned = True
            user.save(update_fields=["banned"])
    if banned and user.banned is False:
        user.banned = True
        user.save(update_fields=["banned"])
    return user


def pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


VERIFIER = "a" * 43
OTHER_VERIFIER = "b" * 43


def html_value(document, name):
    match = re.search(rf'name="{re.escape(name)}"\s+value="([^"]*)"', document)
    if not match:
        raise AssertionError(f"hidden input {name!r} not found")
    return html.unescape(match.group(1))


def authorize_query(**overrides):
    params = {
        "client_id": "gymlog-spa",
        "redirect_uri": TEST_REDIRECT,
        "response_type": "code",
        "scope": "gymlog:read gymlog:write offline_access",
        "state": "state-1",
        "code_challenge": pkce_challenge(VERIFIER),
        "code_challenge_method": "S256",
        "resource": settings.PUBLIC_BASE_URL + "/api",
    }
    params.update(overrides)
    return urlencode(params)


def login(user):
    test_client = Client()
    assert test_client.login(email=user.email, password="password12345")
    return test_client


def complete_authorize(
    test_client,
    *,
    query=None,
    accept=True,
    use_json_consent=False,
    consent_lang="en",
):
    response = test_client.get("/api/auth/oauth2/authorize?" + (query or authorize_query()))
    assert response.status_code == 302, response.content
    location = response["Location"]
    page_html = None
    if location.startswith("/consent?"):
        page = test_client.get(location)
        assert page.status_code == 200, page.content
        page_html = page.content.decode()
        csrf = html_value(page_html, "csrf")
        oauth_query = html_value(page_html, "oauth_query")
        if use_json_consent:
            consent_response = test_client.post(
                "/api/auth/oauth2/consent",
                data=json.dumps({"oauth_query": oauth_query, "accept": accept}),
                content_type="application/json",
            )
            assert consent_response.status_code == 200, consent_response.content
            return consent_response.json()["url"], page_html
        response = test_client.post(
            "/consent",
            data={
                "csrf": csrf,
                "lang": consent_lang,
                "oauth_query": oauth_query,
                "decision": "allow" if accept else "deny",
            },
            HTTP_ORIGIN=settings.PUBLIC_BASE_URL,
        )
        assert response.status_code == 302, response.content
        location = response["Location"]
    return location, page_html


def code_from_redirect(location):
    parsed = urlsplit(location)
    values = parse_qs(parsed.query)
    return values.get("code", [""])[0]


def token_exchange(test_client, code, verifier=VERIFIER, client_id="gymlog-spa", redirect_uri=TEST_REDIRECT):
    return test_client.post(
        "/api/auth/oauth2/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )


def decode_jwt_unverified(token):
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def verify_jwt_with_jwks(token, audience=None):
    jwks = Client().get("/api/auth/jwks").json()
    jwk = jwks["keys"][0]
    n = int.from_bytes(base64.urlsafe_b64decode(jwk["n"] + "=" * (-len(jwk["n"]) % 4)), "big")
    e = int.from_bytes(base64.urlsafe_b64decode(jwk["e"] + "=" * (-len(jwk["e"]) % 4)), "big")
    public_key = RSAPublicNumbers(e, n).public_key()
    options = {"verify_aud": audience is not None}
    kwargs = {"audience": audience} if audience is not None else {}
    return jwt.decode(token, public_key, algorithms=["RS256"], options=options, **kwargs)


@pytest.fixture
def user():
    services.provision_clients(settings.PUBLIC_BASE_URL)
    return make_user()


@pytest.fixture
def logged_client(user):
    return login(user)


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def test_discovery_endpoints_and_aliases():
    test_client = Client()
    base = settings.PUBLIC_BASE_URL
    issuer = base + "/api/auth"

    for path in (
        "/.well-known/oauth-authorization-server/api/auth",
        "/.well-known/oauth-authorization-server",
        "/.well-known/openid-configuration",
        "/.well-known/openid-configuration/api/auth",
        "/api/auth/.well-known/openid-configuration",
    ):
        response = test_client.get(path)
        assert response.status_code == 200
        metadata = response.json()
        assert metadata["issuer"] == issuer
        assert metadata["authorization_endpoint"] == base + "/api/auth/oauth2/authorize"
        assert metadata["token_endpoint"] == base + "/api/auth/oauth2/token"
        assert metadata["jwks_uri"] == base + "/api/auth/jwks"
        assert metadata["userinfo_endpoint"] == base + "/api/auth/oauth2/userinfo"
        assert metadata["revocation_endpoint"] == base + "/api/auth/oauth2/revoke"
        assert metadata["response_types_supported"] == ["code"]
        assert metadata["grant_types_supported"] == ["authorization_code", "refresh_token"]
        assert metadata["code_challenge_methods_supported"] == ["S256"]
        assert metadata["token_endpoint_auth_methods_supported"] == ["none"]
        assert metadata["scopes_supported"] == services.OAuthScopes
        assert metadata["resource_indicators_supported"] is True
        assert metadata["client_id_metadata_document_supported"] is True
        assert metadata["authorization_response_iss_parameter_supported"] is True
        assert metadata["id_token_signing_alg_values_supported"] == ["RS256"]

    for path, resource in (
        ("/.well-known/oauth-protected-resource/mcp", base + "/mcp"),
        ("/.well-known/oauth-protected-resource/api", base + "/api"),
    ):
        response = test_client.get(path)
        assert response.status_code == 200
        assert response.json() == {
            "resource": resource,
            "authorization_servers": [issuer],
            "bearer_methods_supported": ["header"],
            "scopes_supported": ["gymlog:read", "gymlog:write"],
        }

    disabled = test_client.post("/api/auth/oauth2/register", data="{}", content_type="application/json")
    assert disabled.status_code == 403
    assert disabled.json()["error"]["code"] == "REGISTRATION_DISABLED"


def test_jwks_generates_and_persists_rsa_key():
    test_client = Client()
    first = test_client.get("/api/auth/jwks").json()
    second = test_client.get("/api/auth/jwks").json()
    assert first == second
    assert len(first["keys"]) == 1
    jwk = first["keys"][0]
    assert jwk["kty"] == "RSA"
    assert jwk["alg"] == "RS256"
    assert jwk["use"] == "sig"
    assert jwk["kid"] == "gymlog-rs256"
    assert jwk["n"] and jwk["e"]


# ---------------------------------------------------------------------------
# Full PKCE flow, consent, audience, scopes, revocation
# ---------------------------------------------------------------------------


def test_full_pkce_authorization_consent_audience_and_revocation(logged_client, user):
    location, _ = complete_authorize(
        logged_client,
        query=authorize_query(
            scope="openid profile email gymlog:read gymlog:write offline_access",
            resource=settings.PUBLIC_BASE_URL + "/api",
        ),
    )
    assert location.startswith(TEST_REDIRECT)
    redirect = parse_qs(urlsplit(location).query)
    assert redirect["state"] == ["state-1"]
    assert redirect["iss"] == [settings.PUBLIC_BASE_URL + "/api/auth"]
    code = code_from_redirect(location)
    assert code

    response = token_exchange(logged_client, code)
    assert response.status_code == 200, response.content
    payload = response.json()
    assert payload["token_type"] == "Bearer"
    assert payload["expires_in"] == settings.ACCESS_TOKEN_TTL_SECONDS
    assert payload["scope"] == "openid profile email gymlog:read gymlog:write offline_access"
    assert payload["access_token"].count(".") == 2
    assert payload["id_token"].count(".") == 2
    assert payload["refresh_token"] and payload["refresh_token"].count(".") == 0
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Pragma"] == "no-cache"

    header = json.loads(
        base64.urlsafe_b64decode(payload["access_token"].split(".")[0] + "==").decode()
    )
    assert header["alg"] == "RS256"
    assert header["kid"] == "gymlog-rs256"

    claims = verify_jwt_with_jwks(
        payload["access_token"], audience=settings.PUBLIC_BASE_URL + "/api"
    )
    assert claims["sub"] == user.id
    assert claims["email"] == user.email
    assert claims["name"] == user.name
    assert claims["client_id"] == "gymlog-spa"
    assert claims["iss"] == settings.PUBLIC_BASE_URL + "/api/auth"
    assert claims["aud"] == settings.PUBLIC_BASE_URL + "/api"
    assert "gymlog:read" in claims["scope"].split(" ")

    id_claims = verify_jwt_with_jwks(payload["id_token"], audience="gymlog-spa")
    assert id_claims["sub"] == user.id
    assert id_claims["email"] == user.email
    assert id_claims["email_verified"] is False
    assert id_claims["name"] == user.name

    # Access token verification helper: correct audience and scopes.
    identity = services.verify_access_token(
        payload["access_token"],
        settings.PUBLIC_BASE_URL + "/api",
        ["gymlog:read", "gymlog:write"],
    )
    assert identity.user_id == user.id
    assert identity.client_id == "gymlog-spa"
    assert "gymlog:write" in identity.scopes
    assert identity.claims["sub"] == user.id
    assert identity.user.id == user.id

    # Wrong audience is rejected.
    with pytest.raises(AuthError) as exc_info:
        services.verify_access_token(
            payload["access_token"], settings.PUBLIC_BASE_URL + "/mcp"
        )
    assert exc_info.value.status == 401
    assert "resource_metadata=" in exc_info.value.challenge

    # Missing scope is 403 with insufficient_scope challenge.
    with pytest.raises(AuthError) as exc_info:
        services.verify_access_token(
            payload["access_token"],
            settings.PUBLIC_BASE_URL + "/api",
            ["admin:all"],
        )
    assert exc_info.value.status == 403
    assert 'insufficient_scope' in exc_info.value.challenge

    # Read-only token rejects a write requirement.
    mcp_location, _ = complete_authorize(
        logged_client,
        query=authorize_query(
            scope="gymlog:read",
            resource=settings.PUBLIC_BASE_URL + "/mcp",
            state="mcp-state",
        ),
    )
    mcp_code = code_from_redirect(mcp_location)
    mcp_payload = token_exchange(logged_client, mcp_code).json()
    assert "refresh_token" not in mcp_payload
    assert "id_token" not in mcp_payload
    mcp_claims = decode_jwt_unverified(mcp_payload["access_token"])
    assert mcp_claims["aud"] == settings.PUBLIC_BASE_URL + "/mcp"
    services.verify_access_token(
        mcp_payload["access_token"], settings.PUBLIC_BASE_URL + "/mcp", ["gymlog:read"]
    )
    with pytest.raises(AuthError) as exc_info:
        services.verify_access_token(
            mcp_payload["access_token"],
            settings.PUBLIC_BASE_URL + "/mcp",
            ["gymlog:write"],
        )
    assert exc_info.value.status == 403
    with pytest.raises(AuthError):
        services.verify_access_token(
            mcp_payload["access_token"], settings.PUBLIC_BASE_URL + "/api"
        )

    # Userinfo accepts a valid access token.
    info = logged_client.get(
        "/api/auth/oauth2/userinfo",
        HTTP_AUTHORIZATION="Bearer " + payload["access_token"],
    )
    assert info.status_code == 200
    assert info.json() == {
        "sub": user.id,
        "email": user.email,
        "email_verified": False,
        "name": user.name,
    }
    no_bearer = logged_client.get("/api/auth/oauth2/userinfo")
    assert no_bearer.status_code == 401
    assert no_bearer.headers["WWW-Authenticate"] == "Bearer"

    # Revoking the access token makes API/userinfo calls fail.
    revoke_access = logged_client.post(
        "/api/auth/oauth2/revoke",
        data={"token": payload["access_token"]},
    )
    assert revoke_access.status_code == 200
    revoked_info = logged_client.get(
        "/api/auth/oauth2/userinfo",
        HTTP_AUTHORIZATION="Bearer " + payload["access_token"],
    )
    assert revoked_info.status_code == 401
    assert revoked_info.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
    with pytest.raises(AuthError):
        services.verify_access_token(
            payload["access_token"], settings.PUBLIC_BASE_URL + "/api"
        )

    # Revoking an unknown token is still 200.
    assert (
        logged_client.post(
            "/api/auth/oauth2/revoke",
            data={"token": "not-a-token"},
            ).status_code
        == 200
    )


def test_refresh_rotation_replay_and_revoke(logged_client):
    location, _ = complete_authorize(logged_client)
    code = code_from_redirect(location)
    tokens = token_exchange(logged_client, code).json()
    refresh1 = tokens["refresh_token"]

    first = logged_client.post(
        "/api/auth/oauth2/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh1,
            "client_id": "gymlog-spa",
        },
    )
    assert first.status_code == 200, first.content
    assert first.headers["Cache-Control"] == "no-store"
    rotated = first.json()
    assert rotated["access_token"] != tokens["access_token"]
    assert rotated["refresh_token"] != refresh1
    assert "id_token" not in rotated
    assert rotated["token_type"] == "Bearer"

    # Replay inside the 60 second window returns the cached response.
    replayed = logged_client.post(
        "/api/auth/oauth2/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh1,
            "client_id": "gymlog-spa",
        },
    )
    assert replayed.status_code == 200
    assert replayed.json() == rotated

    # Revoking the new refresh token blocks it.
    revoke = logged_client.post(
        "/api/auth/oauth2/revoke",
        data={"token": rotated["refresh_token"]},
    )
    assert revoke.status_code == 200
    failed = logged_client.post(
        "/api/auth/oauth2/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": rotated["refresh_token"],
            "client_id": "gymlog-spa",
        },
    )
    assert failed.status_code == 400
    assert failed.json()["error"] == "invalid_grant"


def test_token_endpoint_errors(logged_client):
    location, _ = complete_authorize(logged_client)
    code = code_from_redirect(location)
    first = token_exchange(logged_client, code)
    assert first.status_code == 200

    # Code reuse.
    reused = token_exchange(logged_client, code)
    assert reused.status_code == 400
    assert reused.json()["error"] == "invalid_grant"

    # PKCE mismatch (does not consume the code before verification).
    location2, _ = complete_authorize(
        logged_client, query=authorize_query(scope="gymlog:read", state="s2")
    )
    code2 = code_from_redirect(location2)
    bad = token_exchange(logged_client, code2, verifier=OTHER_VERIFIER)
    assert bad.status_code == 400
    assert bad.json()["error"] == "invalid_grant"
    good = token_exchange(logged_client, code2)
    assert good.status_code == 200

    unknown = token_exchange(logged_client, "x", client_id="nope")
    assert unknown.status_code == 401
    assert unknown.json()["error"] == "invalid_client"

    unsupported = logged_client.post(
        "/api/auth/oauth2/token",
        data={"grant_type": "password", "client_id": "gymlog-spa"},
    )
    assert unsupported.status_code == 400
    assert unsupported.json()["error"] == "unsupported_grant_type"

    missing = logged_client.post(
        "/api/auth/oauth2/token",
        data={"grant_type": "authorization_code", "client_id": "gymlog-spa"},
    )
    assert missing.status_code == 400
    assert missing.json()["error"] == "invalid_request"


def test_spa_exchange_refresh_rotation_and_errors(logged_client, user):
    location, _ = complete_authorize(
        logged_client,
        query=authorize_query(
            scope="gymlog:read gymlog:write offline_access",
            resource=settings.PUBLIC_BASE_URL + "/api",
            state="spa-state",
        ),
    )
    code = code_from_redirect(location)
    exchange = logged_client.post(
        "/api/auth/spa/exchange",
        data=json.dumps(
            {
                "code": code,
                "code_verifier": VERIFIER,
                "client_id": "gymlog-spa",
                "redirect_uri": TEST_REDIRECT,
            }
        ),
        content_type="application/json",
    )
    assert exchange.status_code == 200, exchange.content
    assert exchange.headers["Cache-Control"] == "no-store"
    payload = exchange.json()
    assert payload["access_token"] and payload["refresh_token"]
    assert payload["token_type"] == "Bearer"
    assert payload["expires_in"] == settings.ACCESS_TOKEN_TTL_SECONDS
    claims = decode_jwt_unverified(payload["access_token"])
    assert claims["sub"] == user.id
    assert claims["email"] == user.email
    assert claims["name"] == user.name
    assert claims["aud"] == settings.PUBLIC_BASE_URL + "/api"

    # SPA refresh rotates tokens and replays idempotently.
    refresh_body = {"refresh_token": payload["refresh_token"], "client_id": "gymlog-spa"}
    refreshed_response = logged_client.post(
        "/api/auth/spa/refresh",
        data=json.dumps(refresh_body),
        content_type="application/json",
    )
    assert refreshed_response.status_code == 200, refreshed_response.content
    refreshed = refreshed_response.json()
    assert refreshed["access_token"] != payload["access_token"]
    assert refreshed["refresh_token"] != payload["refresh_token"]
    assert refreshed["token_type"] == "Bearer"
    assert refreshed["expires_in"] == settings.ACCESS_TOKEN_TTL_SECONDS

    replay = logged_client.post(
        "/api/auth/spa/refresh",
        data=json.dumps(refresh_body),
        content_type="application/json",
    )
    assert replay.status_code == 200
    assert replay.json() == refreshed

    # Wrong client and invalid input.
    wrong_client = logged_client.post(
        "/api/auth/spa/refresh",
        data=json.dumps({"refresh_token": refreshed["refresh_token"], "client_id": "gymlog-agent"}),
        content_type="application/json",
    )
    assert wrong_client.status_code == 400
    assert wrong_client.json()["error"] == "invalid_grant"

    bad_request = logged_client.post(
        "/api/auth/spa/exchange",
        data=json.dumps(
            {
                "code": "x",
                "code_verifier": "short",
                "client_id": "gymlog-spa",
                "redirect_uri": TEST_REDIRECT,
            }
        ),
        content_type="application/json",
    )
    assert bad_request.status_code == 400
    assert bad_request.json()["error"]["code"] == "INVALID_INPUT"

    invalid_json = logged_client.post(
        "/api/auth/spa/exchange", data="{", content_type="application/json"
    )
    assert invalid_json.status_code == 400
    assert invalid_json.json()["error"]["code"] == "INVALID_INPUT"

    missing_refresh = logged_client.post(
        "/api/auth/spa/refresh",
        data=json.dumps({"client_id": "gymlog-spa"}),
        content_type="application/json",
    )
    assert missing_refresh.status_code == 400
    assert missing_refresh.json()["error"]["code"] == "INVALID_INPUT"


def test_consent_page_languages_csrf_and_json_decision(logged_client, user):
    query = authorize_query(
        prompt="consent",
        lang="ru",
        scope="gymlog:read gymlog:write offline_access",
    )
    response = logged_client.get("/api/auth/oauth2/authorize?" + query)
    assert response.status_code == 302
    consent_url = response["Location"]
    assert consent_url.startswith("/consent?")
    assert "lang=ru" in consent_url

    page = logged_client.get(consent_url)
    assert page.status_code == 200
    page_html = page.content.decode()
    assert 'lang="ru"' in page_html
    assert "Разрешить доступ?" in page_html
    assert "Разрешить" in page_html and "Запретить" in page_html
    assert "Gymlog SPA" in page_html
    assert "mishannn.github.io" in page_html
    assert user.email in page_html
    assert CSRF_COOKIE in page.cookies

    switched = logged_client.get(consent_url + "&lang_override=en")
    assert switched.status_code == 200
    switched_html = switched.content.decode()
    assert 'lang="en"' in switched_html
    assert "Allow access?" in switched_html

    # Invalid/unsigned consent link.
    invalid = logged_client.get("/consent?client_id=gymlog-spa&redirect_uri=" + TEST_REDIRECT)
    assert invalid.status_code == 400

    # CSRF failure.
    bad_csrf = logged_client.post(
        "/consent",
        data={
            "csrf": "wrong",
            "oauth_query": html_value(switched_html, "oauth_query"),
            "decision": "allow",
            "lang": "en",
        },
        HTTP_ORIGIN=settings.PUBLIC_BASE_URL,
    )
    assert bad_csrf.status_code == 400

    # Foreign origin rejected even with a valid CSRF token.
    foreign = logged_client.post(
        "/consent",
        data={
            "csrf": html_value(switched_html, "csrf"),
            "oauth_query": html_value(switched_html, "oauth_query"),
            "decision": "allow",
            "lang": "en",
        },
        HTTP_ORIGIN="https://evil.example",
    )
    assert foreign.status_code == 403

    # Deny redirects back with access_denied and iss.
    denied = logged_client.post(
        "/consent",
        data={
            "csrf": html_value(switched_html, "csrf"),
            "oauth_query": html_value(switched_html, "oauth_query"),
            "decision": "deny",
            "lang": "en",
        },
        HTTP_ORIGIN=settings.PUBLIC_BASE_URL,
    )
    assert denied.status_code == 302
    denied_query = parse_qs(urlsplit(denied["Location"]).query)
    assert denied_query["error"] == ["access_denied"]
    assert denied_query["state"] == ["state-1"]
    assert denied_query["iss"] == [settings.PUBLIC_BASE_URL + "/api/auth"]

    # JSON consent endpoint can accept, and stores consent for later requests.
    location, _ = complete_authorize(
        logged_client,
        query=authorize_query(prompt="consent", state="json-state"),
        use_json_consent=True,
    )
    assert code_from_redirect(location)
    assert OAuthConsent.objects.filter(user_id=user.id, client_id="gymlog-spa").exists()

    # Subsequent authorization without prompt reuses the stored consent.
    location2, _ = complete_authorize(
        logged_client, query=authorize_query(state="cached-state")
    )
    assert location2.startswith(TEST_REDIRECT)
    assert code_from_redirect(location2)

    # JSON consent without a session is 401.
    anon = Client().post(
        "/api/auth/oauth2/consent",
        data=json.dumps({"oauth_query": "x", "accept": True}),
        content_type="application/json",
    )
    assert anon.status_code == 401


def test_authorize_errors_login_redirect_and_prompt_none(user):
    anon = Client()
    query = authorize_query(lang="ru")
    response = anon.get("/api/auth/oauth2/authorize?" + query)
    assert response.status_code == 302
    location = response["Location"]
    assert location.startswith("/sign-in?")
    assert "lang=ru" in location
    assert "oauth_query=" in location
    assert "client_id=gymlog-spa" in location

    none_prompt = anon.get(
        "/api/auth/oauth2/authorize?" + authorize_query(prompt="none")
    )
    assert none_prompt.status_code == 302
    assert parse_qs(urlsplit(none_prompt["Location"]).query)["error"] == ["login_required"]

    logged = login(user)
    no_consent = logged.get(
        "/api/auth/oauth2/authorize?" + authorize_query(prompt="none")
    )
    assert no_consent.status_code == 302
    assert parse_qs(urlsplit(no_consent["Location"]).query)["error"] == [
        "consent_required"
    ]

    bad_response_type = logged.get(
        "/api/auth/oauth2/authorize?" + authorize_query(response_type="token")
    )
    assert bad_response_type.status_code == 302
    assert parse_qs(urlsplit(bad_response_type["Location"]).query)["error"] == [
        "invalid_request"
    ]

    missing_pkce = logged.get(
        "/api/auth/oauth2/authorize?" + authorize_query(code_challenge="")
    )
    assert missing_pkce.status_code == 302
    err = parse_qs(urlsplit(missing_pkce["Location"]).query)
    assert err["error"] == ["invalid_request"]
    assert "PKCE" in err["error_description"][0]

    bad_scope = logged.get(
        "/api/auth/oauth2/authorize?" + authorize_query(scope="gymlog:admin")
    )
    assert bad_scope.status_code == 302
    err = parse_qs(urlsplit(bad_scope["Location"]).query)
    assert err["error"] == ["invalid_request"]
    assert "Unknown or disallowed scope" in err["error_description"][0]

    bad_resource = logged.get(
        "/api/auth/oauth2/authorize?" + authorize_query(resource="https://evil.example/r")
    )
    assert bad_resource.status_code == 302
    assert parse_qs(urlsplit(bad_resource["Location"]).query)["error"] == [
        "invalid_request"
    ]

    multi_resource = logged.get(
        "/api/auth/oauth2/authorize?"
        + authorize_query(
            resource=settings.PUBLIC_BASE_URL + "/api " + settings.PUBLIC_BASE_URL + "/mcp"
        )
    )
    assert multi_resource.status_code == 302
    err = parse_qs(urlsplit(multi_resource["Location"]).query)
    assert "Only one resource" in err["error_description"][0]

    # Unknown client and unregistered redirect produce HTML 400 without redirect.
    unknown = logged.get(
        "/api/auth/oauth2/authorize?" + authorize_query(client_id="unknown-client")
    )
    assert unknown.status_code == 400
    assert "Location" not in unknown

    bad_redirect = logged.get(
        "/api/auth/oauth2/authorize?"
        + authorize_query(redirect_uri="https://attacker.example/callback")
    )
    assert bad_redirect.status_code == 400
    assert "Location" not in bad_redirect

    # Pending/not approved accounts cannot authorize.
    pending = make_user(email="pending@example.com", approved=False)
    pending_client = Client()
    pending_client.force_login(pending)
    pending_response = pending_client.get(
        "/api/auth/oauth2/authorize?" + authorize_query(prompt="none")
    )
    assert pending_response.status_code == 302
    assert parse_qs(urlsplit(pending_response["Location"]).query)["error"] == [
        "login_required"
    ]


def test_revoke_user_grants_and_disabled_client(logged_client, user):
    location, _ = complete_authorize(logged_client)
    tokens = token_exchange(logged_client, code_from_redirect(location)).json()
    assert OAuthAccessToken.objects.filter(user_id=user.id).exists()
    assert OAuthRefreshToken.objects.filter(user_id=user.id).exists()
    OAuthConsent.objects.create(
        id="consent-1",
        client_id="gymlog-spa",
        user_id=user.id,
        scopes=["gymlog:read"],
        resources=[settings.PUBLIC_BASE_URL + "/api"],
    )
    counts = services.revoke_user_grants(user.id)
    assert counts["access_tokens"] >= 1
    assert counts["refresh_tokens"] >= 1
    assert counts["consents"] >= 1
    assert not OAuthAccessToken.objects.filter(user_id=user.id).exists()
    assert not OAuthRefreshToken.objects.filter(user_id=user.id).exists()
    assert not OAuthConsent.objects.filter(user_id=user.id).exists()
    with pytest.raises(AuthError):
        services.verify_access_token(tokens["access_token"], settings.PUBLIC_BASE_URL + "/api")
    failed = logged_client.post(
        "/api/auth/oauth2/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": "gymlog-spa",
        },
    )
    assert failed.status_code == 400

    # Disabled pre-registered client is rejected without redirect.
    client = OAuthClient.objects.get(client_id="gymlog-spa")
    client.disabled = True
    client.save(update_fields=["disabled"])
    response = logged_client.get("/api/auth/oauth2/authorize?" + authorize_query())
    assert response.status_code == 400
    assert "Location" not in response


def test_provision_clients_idempotent_and_preserves_disabled():
    out = []
    call_command("provision_clients", "https://gymlog.example.com/", stdout=type("W", (), {"write": lambda self, s: out.append(s)})())
    resources = OAuthResource.objects.order_by("identifier")
    assert resources.count() == 2
    assert {r.identifier for r in resources} == {
        "https://gymlog.example.com/mcp",
        "https://gymlog.example.com/api",
    }
    assert all(r.access_token_ttl == 3600 and r.refresh_token_ttl == 30 * 24 * 3600 for r in resources)
    assert all(r.allowed_scopes == ["gymlog:read", "gymlog:write"] for r in resources)
    assert all(r.policy_version == 1 for r in resources)
    assert OAuthClient.objects.count() == 2
    spa = OAuthClient.objects.get(client_id="gymlog-spa")
    agent = OAuthClient.objects.get(client_id="gymlog-agent")
    assert spa.id == "client_gymlog_spa"
    assert spa.redirect_uris == [
        "https://mishannn.github.io/gymlog/oauth/callback",
        "http://localhost:5173/oauth/callback",
    ]
    assert spa.scopes == services.OAuthScopes
    assert spa.token_endpoint_auth_method == "none"
    assert spa.require_pkce is True
    assert spa.disabled is False
    assert agent.id == "client_gymlog_agent"
    assert agent.redirect_uris == [
        "https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback"
    ]
    assert OAuthClientResource.objects.count() == 4
    assert "Provisioned 2 resources, 2 clients and 4 links" in "".join(out)

    spa.disabled = True
    spa.save(update_fields=["disabled"])
    out2 = []
    call_command("provision_clients", base="https://gymlog.example.com", stdout=type("W", (), {"write": lambda self, s: out2.append(s)})())
    spa.refresh_from_db()
    assert spa.disabled is True
    assert OAuthClientResource.objects.count() == 4
    assert "Provisioned 2 resources, 2 clients and 0 links" in "".join(out2)

    assert admin.site.is_registered(OAuthClient)
    assert admin.site.is_registered(OAuthResource)


# ---------------------------------------------------------------------------
# CIMD validation, SSRF guards and fallback
# ---------------------------------------------------------------------------


def test_cimd_client_id_validation():
    valid = [
        "https://example.com/client.json",
        "https://client.example.com/oauth/clients/gymlog.json",
        "https://client.example.com:8443/metadata",
        "https://sub.example.com/a/b/c",
    ]
    for value in valid:
        validate_cimd_client_id(value)

    invalid = [
        "",
        "gymlog-spa",
        "http://example.com/client.json",
        "https://example.com",
        "https://example.com/",
        "https://example.com/?",
        "https://example.com/client.json?tenant=1",
        "https://example.com/client.json?",
        "https://example.com/client.json#fragment",
        "https://example.com/client.json#",
        "https://user:pass@example.com/client.json",
        "https://example.com/a/../client.json",
        "https://example.com/./client.json",
        "https://example.com/%2e%2e/client.json",
        "https://example.com/client.json ",
        "https://127.0.0.1/client.json",
        "https://10.0.0.1/client.json",
        "https://192.168.1.10/client.json",
        "https://[::1]/client.json",
        "https://8.8.8.8/client.json",
        "https://localhost/client.json",
        "https://client.local/client.json",
        "https://client.localhost/client.json",
        "javascript:alert(1)",
        "https://example.com/" + "a" * 2048,
    ]
    for value in invalid:
        with pytest.raises(ValueError, match="."):
            validate_cimd_client_id(value)


def test_cimd_special_use_addresses():
    public = [
        "8.8.8.8",
        "1.1.1.1",
        "93.184.216.34",
        "2606:4700:4700::1111",
        "2001:4860:4860::8888",
    ]
    for value in public:
        assert is_special_use_addr(value) is False, value
    special = [
        "0.0.0.0",
        "0.1.2.3",
        "10.0.0.1",
        "100.64.0.1",
        "127.0.0.1",
        "169.254.1.1",
        "172.16.5.1",
        "192.0.0.1",
        "192.0.2.1",
        "192.168.1.1",
        "198.18.0.1",
        "198.51.100.1",
        "203.0.113.1",
        "224.0.0.1",
        "240.0.0.1",
        "255.255.255.255",
        "::",
        "::1",
        "fc00::1",
        "fd12::1",
        "fe80::1",
        "ff02::1",
        "2001:db8::1",
        "2002:7f00:1::1",
        "64:ff9b::7f00:1",
        "::ffff:127.0.0.1",
    ]
    for value in special:
        assert is_special_use_addr(value) is True, value


def test_cimd_dns_rebinding_pinning_rejects_special_and_pins_public(monkeypatch):
    def fake_getaddrinfo_special(*_args, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo_special)
    backend = PinnedSyncBackend()
    with pytest.raises(httpcore.ConnectError):
        backend.connect_tcp("rebind.example.com", 443)

    def fake_getaddrinfo_public(*_args, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    recorded = {}
    fake_socket = socket.socket()

    def fake_create_connection(address, timeout=None, source_address=None):
        recorded["address"] = address
        return fake_socket

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo_public)
    monkeypatch.setattr(socket, "create_connection", fake_create_connection)
    stream = backend.connect_tcp("client.example.com", 443)
    assert recorded["address"] == ("93.184.216.34", 443)
    stream.close()
    fake_socket.close()


def test_cimd_redirect_uri_rules():
    valid = [
        "https://example.com/callback",
        "https://mishannn.github.io/gymlog/oauth/callback",
        "https://example.com:8443/callback?x=1",
        "http://localhost:5173/oauth/callback",
        "http://127.0.0.1:33418/callback",
        "http://[::1]:33418/callback",
    ]
    for value in valid:
        assert is_allowed_redirect_uri(value) is True, value
    invalid = [
        "",
        "http://example.com/callback",
        "https://example.com/callback#fragment",
        "https://example.com/callback#",
        "https://user:pass@example.com/callback",
        "https://*.example.com/callback",
        "https://example.com/call*back",
        "javascript:alert(1)",
        "/callback",
        "ftp://example.com/callback",
        "https://",
        "https://example.com/callback ",
        "https://example.com/callback\n",
        "https://example.com/" + "a" * 2048,
    ]
    for value in invalid:
        assert is_allowed_redirect_uri(value) is False, value

    registered = [
        "http://127.0.0.1/callback",
        "http://localhost/callback",
        "http://[::1]/callback",
        "https://client.example.com/callback",
    ]
    for value in [
        "http://127.0.0.1/callback",
        "http://127.0.0.1:39305/callback",
        "http://localhost/callback",
        "http://localhost:5173/callback",
        "http://[::1]:39305/callback",
        "https://client.example.com/callback",
    ]:
        assert redirect_uri_allowed(registered, value) is True, value
    for value in [
        "http://127.0.0.1:39305/other",
        "http://127.0.0.1:39305/callback?x=1",
        "https://127.0.0.1:39305/callback",
        "http://localhost:39305/other",
        "http://127.0.0.1.evil.example/callback",
        "https://client.example.com:8443/callback",
        "http://client.example.com/callback",
        "http://127.0.0.1:39305/callback#fragment",
        "http://user@127.0.0.1:39305/callback",
    ]:
        assert redirect_uri_allowed(registered, value) is False, value

    discovery = "https://client.example.com/oauth/client.json"
    cimd_client = {
        "client_id": discovery,
        "client_discovery_id": discovery,
        "redirect_uris": ["http://127.0.0.1/callback"],
    }
    assert redirect_uri_allowed_for_client(cimd_client, "http://127.0.0.1:39305/callback")
    assert not redirect_uri_allowed_for_client(cimd_client, "http://127.0.0.1:39305/other")

    spa = {
        "client_id": "gymlog-spa",
        "client_discovery_id": None,
        "redirect_uris": ["http://localhost:5173/oauth/callback"],
    }
    assert redirect_uri_allowed_for_client(spa, "http://localhost:5173/oauth/callback")
    assert not redirect_uri_allowed_for_client(spa, "http://localhost:9999/oauth/callback")


def valid_cimd_metadata(client_id):
    return {
        "client_id": client_id,
        "client_name": "Example MCP Client",
        "redirect_uris": ["http://127.0.0.1:33418/callback"],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }


def test_cimd_metadata_parsing_and_rejections():
    client_id = "https://client.example.com/oauth/metadata.json"
    parsed = parse_cimd_metadata(client_id, valid_cimd_metadata(client_id))
    assert parsed.client_id == client_id
    assert parsed.client_name == "Example MCP Client"
    assert parsed.token_endpoint_auth_method == "none"
    assert parsed.redirect_uris == ["http://127.0.0.1:33418/callback"]
    assert parsed.grant_types == ["authorization_code", "refresh_token"]
    assert parsed.response_types == ["code"]

    raw = valid_cimd_metadata(client_id)
    for field in ("grant_types", "response_types", "token_endpoint_auth_method"):
        raw.pop(field)
    parsed = parse_cimd_metadata(client_id, raw)
    assert parsed.token_endpoint_auth_method == "none"
    assert parsed.grant_types == ["authorization_code"]

    raw = valid_cimd_metadata(client_id)
    raw.pop("token_endpoint_auth_method")
    raw["token_endpoint_auth_methods_supported"] = ["none", "private_key_jwt"]
    assert parse_cimd_metadata(client_id, raw).token_endpoint_auth_method == "none"

    raw = valid_cimd_metadata(client_id)
    raw["grant_types"] = ["client_credentials", "authorization_code", "refresh_token"]
    raw["response_types"] = ["token", "code"]
    parsed = parse_cimd_metadata(client_id, raw)
    assert parsed.grant_types == ["authorization_code", "refresh_token"]
    assert parsed.response_types == ["code"]

    raw = valid_cimd_metadata(client_id)
    raw["client_name"] = "я" * 250
    parsed = parse_cimd_metadata(client_id, raw)
    assert len(parsed.client_name) == 200

    def mutate(func):
        raw = valid_cimd_metadata(client_id)
        func(raw)
        return raw

    bad_cases = [
        lambda m: m.pop("client_id"),
        lambda m: m.__setitem__("client_id", "https://other.example.com/metadata.json"),
        lambda m: m.__setitem__("client_id", ""),
        lambda m: m.pop("client_name"),
        lambda m: m.__setitem__("client_name", "   "),
        lambda m: m.pop("redirect_uris"),
        lambda m: m.__setitem__("redirect_uris", []),
        lambda m: m.__setitem__("redirect_uris", ["https://example.com/cb"] * 21),
        lambda m: m.__setitem__("redirect_uris", [42]),
        lambda m: m.__setitem__("redirect_uris", ["https://*.example.com/cb"]),
        lambda m: m.__setitem__("redirect_uris", ["myapp://callback"]),
        lambda m: m.__setitem__("client_secret", "secret"),
        lambda m: m.__setitem__("client_secret_expires_at", 0),
        lambda m: m.__setitem__("token_endpoint_auth_method", "client_secret_basic"),
        lambda m: (m.pop("token_endpoint_auth_method"), m.__setitem__("token_endpoint_auth_methods_supported", ["none", "client_secret_post"])),
        lambda m: (m.pop("token_endpoint_auth_method"), m.__setitem__("token_endpoint_auth_methods_supported", ["private_key_jwt"])),
        lambda m: m.__setitem__("token_endpoint_auth_methods_supported", ["private_key_jwt"]),
        lambda m: (m.pop("token_endpoint_auth_method"), m.__setitem__("token_endpoint_auth_methods_supported", [])),
        lambda m: m.__setitem__("grant_types", "authorization_code"),
        lambda m: m.__setitem__("grant_types", ["client_credentials"]),
        lambda m: m.__setitem__("grant_types", []),
        lambda m: m.__setitem__("response_types", ["token"]),
        lambda m: m.__setitem__("response_types", []),
        lambda m: (m.__setitem__("jwks", {"keys": []}), m.__setitem__("jwks_uri", "https://client.example.com/jwks.json")),
    ]
    for mutate_case in bad_cases:
        with pytest.raises(CIMDError):
            parse_cimd_metadata(client_id, mutate(mutate_case))


def test_cimd_fetch_document_http_hardening():
    def make_client(handler):
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    seen_accept = {}

    def ok_handler(request):
        seen_accept["accept"] = request.headers.get("accept")
        return httpx.Response(
            200,
            headers={"content-type": "application/json; charset=utf-8"},
            content=b'{"client_id":"https://client.example.com/client.json","client_name":"Example"}',
        )

    metadata = fetch_cimd_document(
        "https://client.example.com/client.json", client=make_client(ok_handler)
    )
    assert metadata["client_name"] == "Example"
    assert seen_accept["accept"] == "application/json"

    plus_json = fetch_cimd_document(
        "https://client.example.com/client+json",
        client=make_client(
            lambda _r: httpx.Response(
                200,
                headers={"content-type": "application/oauth-client-metadata+json"},
                content=b'{"ok":true}',
            )
        ),
    )
    assert plus_json == {"ok": True}

    hits = {"target": 0}

    def redirect_handler(request):
        if request.url.path == "/target":
            hits["target"] += 1
            return httpx.Response(200, headers={"content-type": "application/json"}, content=b"{}")
        return httpx.Response(302, headers={"location": "/target"})

    with pytest.raises(CIMDError) as exc_info:
        fetch_cimd_document(
            "https://client.example.com/redirect", client=make_client(redirect_handler)
        )
    assert exc_info.value.transient is False
    assert hits["target"] == 0

    terminal_cases = [
        lambda _r: httpx.Response(200, headers={"content-type": "text/html"}, content=b'{"x":1}'),
        lambda _r: httpx.Response(200, content=b'{"x":1}'),
        lambda _r: httpx.Response(200, headers={"content-type": "application/json"}, content=b"[]"),
        lambda _r: httpx.Response(200, headers={"content-type": "application/json"}, content=b"not json"),
        lambda _r: httpx.Response(404, headers={"content-type": "application/json"}, content=b"{}"),
        lambda _r: httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=b'{"pad":"' + b"a" * (5 * 1024) + b'"}',
        ),
    ]
    for handler in terminal_cases:
        with pytest.raises(CIMDError) as exc_info:
            fetch_cimd_document(
                "https://client.example.com/client.json", client=make_client(handler)
            )
        assert exc_info.value.transient is False

    for status in (500, 503, 429, 408):
        with pytest.raises(CIMDError) as exc_info:
            fetch_cimd_document(
                "https://client.example.com/client.json",
                client=make_client(
                    lambda _r, st=status: httpx.Response(st, content=b"error")
                ),
            )
        assert exc_info.value.transient is True

    assert is_json_content_type("application/json; charset=utf-8")
    assert is_json_content_type("application/oauth+json")
    assert not is_json_content_type("text/html")
    assert not is_json_content_type("")


def test_cimd_fetch_rejects_invalid_client_id_without_fetch(monkeypatch):
    called = {"n": 0}

    def fail_fetch(*_args, **_kwargs):
        called["n"] += 1
        return {}

    monkeypatch.setattr(cimd, "fetch_cimd_document", fail_fetch)
    with pytest.raises(CIMDError):
        fetch_cimd("http://example.com/client.json")
    for value in (
        "https://127.0.0.1/client.json",
        "https://localhost/client.json",
        "https://good.example.com/",
        "https://good.example.com/oauth/client.json?x=1",
    ):
        with pytest.raises(CIMDError):
            fetch_cimd(value)
    assert called["n"] == 0


def test_cimd_pinned_fallback_documents():
    cases = [
        ("https://chatgpt.com/oauth/client.json", "ChatGPT", "https://chatgpt.com/connector_platform_oauth_redirect"),
        ("https://chatgpt.com/oauth/codex/client.json", "Codex", "http://127.0.0.1/callback"),
        ("https://claude.ai/oauth/mcp-oauth-client-metadata", "Claude", "https://claude.ai/api/mcp/auth_callback"),
        ("https://claude.ai/oauth/claude-code-client-metadata", "Claude Code", "http://localhost/callback"),
        ("https://grok.com/oauth/mcp-client.json", "Grok", "https://grok.com/connectors-oauth-exchange-code/"),
        ("https://antigravity.google/oauth/client-metadata.json", "Google Antigravity", "https://antigravity.google/oauth-callback"),
        ("https://cursor.com/oauth/mcp-client.json", "Cursor", "https://www.cursor.com/agents/mcp/oauth/callback"),
        ("https://vscode.dev/oauth/client-metadata.json", "Visual Studio Code", "http://127.0.0.1:33418/"),
    ]
    assert len(cimd_fallback_documents) == len(cases)
    for client_id, name, redirect in cases:
        raw = cimd_fallback_metadata(client_id)
        assert raw is not None
        parsed = parse_cimd_metadata(client_id, raw)
        assert parsed.client_name == name
        assert parsed.token_endpoint_auth_method == "none"
        assert redirect in parsed.redirect_uris
        assert "authorization_code" in parsed.grant_types
        assert "refresh_token" in parsed.grant_types

    first = cimd_fallback_metadata(cases[0][0])
    first["client_name"] = "Mutated"
    second = cimd_fallback_metadata(cases[0][0])
    assert second["client_name"] == "ChatGPT"

    # fetch_cimd_metadata uses pinned fallback when live fetch fails.
    def blocked(_client_id):
        raise RuntimeError("client metadata endpoint returned HTTP 403")

    doc = fetch_cimd_metadata("https://chatgpt.com/oauth/client.json", fetch=blocked)
    assert doc["client_name"] == "ChatGPT"
    with pytest.raises(CIMDError):
        fetch_cimd_metadata("https://unknown.example.com/client.json", fetch=blocked)


def test_cimd_authorization_flow_cache_and_failures(logged_client, user, monkeypatch):
    client_id = "https://client.example.com/oauth/client-metadata.json"
    registered_redirect = "http://127.0.0.1/callback"
    redirect_uri = "http://127.0.0.1:43123/callback"
    state = {"fetches": 0, "name": "Example MCP Client", "error": None, "metadata": None}

    def fake_fetch(cid):
        state["fetches"] += 1
        assert cid == client_id
        if state["error"] is not None:
            raise state["error"]
        if state["metadata"] is not None:
            return state["metadata"]
        return {
            "client_id": client_id,
            "client_name": state["name"],
            "redirect_uris": [registered_redirect],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }

    monkeypatch.setattr(cimd, "fetch_cimd", fake_fetch)

    query = authorize_query(
        client_id=client_id,
        redirect_uri=redirect_uri,
        scope="gymlog:read gymlog:write offline_access",
        resource=settings.PUBLIC_BASE_URL + "/mcp",
        state="cimd-state-1",
    )
    location, page_html = complete_authorize(logged_client, query=query)
    assert state["fetches"] == 1
    assert location.startswith(redirect_uri)
    assert "Example MCP Client" in (page_html or "")
    assert parse_qs(urlsplit(location).query)["state"] == ["cimd-state-1"]
    assert parse_qs(urlsplit(location).query)["iss"] == [
        settings.PUBLIC_BASE_URL + "/api/auth"
    ]
    code = code_from_redirect(location)
    token_response = token_exchange(
        logged_client,
        code,
        client_id=client_id,
        redirect_uri=redirect_uri,
    )
    assert token_response.status_code == 200, token_response.content
    tokens = token_response.json()
    assert tokens["refresh_token"]
    claims = decode_jwt_unverified(tokens["access_token"])
    assert claims["client_id"] == client_id
    assert claims["aud"] == settings.PUBLIC_BASE_URL + "/mcp"

    stored = OAuthClient.objects.get(client_id=client_id)
    assert stored.client_discovery_id == client_id
    assert stored.name == "Example MCP Client"
    assert stored.token_endpoint_auth_method == "none"
    assert stored.redirect_uris == [registered_redirect]

    # Cached metadata and cached consent: no second fetch.
    location_cached, _ = complete_authorize(
        logged_client,
        query=authorize_query(
            client_id=client_id,
            redirect_uri=redirect_uri,
            resource=settings.PUBLIC_BASE_URL + "/mcp",
            state="cimd-state-2",
        ),
    )
    assert location_cached.startswith(redirect_uri)
    assert state["fetches"] == 1

    # Refresh token grant works for CIMD clients.
    refreshed = logged_client.post(
        "/api/auth/oauth2/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert refreshed.status_code == 200, refreshed.content
    assert refreshed.json()["access_token"] != tokens["access_token"]
    assert refreshed.json()["refresh_token"] != tokens["refresh_token"]

    # Stale cache re-fetches metadata.
    OAuthClient.objects.filter(pk=stored.pk).update(
        updated_at=timezone.now() - timedelta(hours=2), name="Old Name"
    )
    state["name"] = "Example MCP Client v2"
    location_ttl, _ = complete_authorize(
        logged_client,
        query=authorize_query(
            client_id=client_id,
            redirect_uri=redirect_uri,
            resource=settings.PUBLIC_BASE_URL + "/mcp",
            state="cimd-state-3",
        ),
    )
    assert location_ttl.startswith(redirect_uri)
    assert state["fetches"] == 2
    assert OAuthClient.objects.get(client_id=client_id).name == "Example MCP Client v2"

    # Transient failure keeps cached metadata valid.
    OAuthClient.objects.filter(pk=stored.pk).update(
        updated_at=timezone.now() - timedelta(hours=2), name="Cached Name"
    )
    state["error"] = RuntimeError("temporary outage")
    location_transient, _ = complete_authorize(
        logged_client,
        query=authorize_query(
            client_id=client_id,
            redirect_uri=redirect_uri,
            resource=settings.PUBLIC_BASE_URL + "/mcp",
            state="cimd-state-4",
        ),
    )
    assert location_transient.startswith(redirect_uri)
    assert state["fetches"] == 3
    assert OAuthClient.objects.get(client_id=client_id).name == "Cached Name"

    # Terminal failure (client_id mismatch) rejects the client with HTML 400.
    state["error"] = None
    state["metadata"] = {
        "client_id": "https://other.example.com/oauth/client.json",
        "client_name": "Impostor",
        "redirect_uris": [registered_redirect],
        "grant_types": ["authorization_code"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    terminal = logged_client.get(
        "/api/auth/oauth2/authorize?"
        + authorize_query(
            client_id=client_id,
            redirect_uri=redirect_uri,
            resource=settings.PUBLIC_BASE_URL + "/mcp",
            state="cimd-state-5",
        )
    )
    assert terminal.status_code == 400
    assert "Location" not in terminal
    assert state["fetches"] == 4


def test_cimd_invalid_metadata_and_authorization_only_grant(logged_client, monkeypatch):
    good_client_id = "https://good.example.com/oauth/client.json"
    good_redirect = "https://client.example.com/callback"
    calls = {"n": 0}
    docs = {}

    def fake_fetch(cid):
        calls["n"] += 1
        if cid == "https://down.example.com/oauth/client.json":
            raise RuntimeError("metadata host is unavailable")
        if cid in docs:
            return docs[cid]
        raise RuntimeError("not found")

    monkeypatch.setattr(cimd, "fetch_cimd", fake_fetch)

    # client_id mismatch is rejected without redirecting or storing.
    mismatch_id = "https://mismatch.example.com/oauth/client.json"
    docs[mismatch_id] = {
        **valid_cimd_metadata(mismatch_id),
        "client_id": "https://other.example.com/oauth/client.json",
    }
    response = logged_client.get(
        "/api/auth/oauth2/authorize?"
        + authorize_query(client_id=mismatch_id, redirect_uri=good_redirect)
    )
    assert response.status_code == 400
    assert "Location" not in response
    assert not OAuthClient.objects.filter(client_id=mismatch_id).exists()

    # missing client_name rejected.
    noname_id = "https://noname.example.com/oauth/client.json"
    metadata = valid_cimd_metadata(noname_id)
    metadata.pop("client_name")
    docs[noname_id] = metadata
    response = logged_client.get(
        "/api/auth/oauth2/authorize?"
        + authorize_query(client_id=noname_id, redirect_uri=good_redirect)
    )
    assert response.status_code == 400

    docs[good_client_id] = valid_cimd_metadata(good_client_id)
    # unregistered redirect URI.
    response = logged_client.get(
        "/api/auth/oauth2/authorize?"
        + authorize_query(client_id=good_client_id, redirect_uri="https://attacker.example.com/callback")
    )
    assert response.status_code == 400

    # CIMD loopback redirect with different path rejected.
    loopback_id = "https://loopback.example.com/oauth/client.json"
    docs[loopback_id] = {
        **valid_cimd_metadata(loopback_id),
        "redirect_uris": ["http://127.0.0.1/callback"],
    }
    response = logged_client.get(
        "/api/auth/oauth2/authorize?"
        + authorize_query(client_id=loopback_id, redirect_uri="http://127.0.0.1:43125/other")
    )
    assert response.status_code == 400

    # Unavailable metadata host.
    response = logged_client.get(
        "/api/auth/oauth2/authorize?"
        + authorize_query(
            client_id="https://down.example.com/oauth/client.json",
            redirect_uri=good_redirect,
        )
    )
    assert response.status_code == 400

    # Invalid identifiers are never fetched.
    before = calls["n"]
    for bad_id in (
        "http://good.example.com/oauth/client.json",
        "https://127.0.0.1/oauth/client.json",
        "https://localhost/oauth/client.json",
        "https://good.example.com/",
        "https://good.example.com/oauth/client.json?x=1",
    ):
        response = logged_client.get(
            "/api/auth/oauth2/authorize?"
            + authorize_query(client_id=bad_id, redirect_uri=good_redirect)
        )
        assert response.status_code == 400
    assert calls["n"] == before

    # Authorization-only CIMD client does not receive a refresh token.
    no_refresh_id = "https://nogrant.example.com/oauth/client.json"
    no_refresh_redirect = "http://127.0.0.1:43124/callback"
    docs[no_refresh_id] = {
        "client_id": no_refresh_id,
        "client_name": "No Refresh Client",
        "redirect_uris": [no_refresh_redirect],
        "grant_types": ["authorization_code"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    location, _ = complete_authorize(
        logged_client,
        query=authorize_query(
            client_id=no_refresh_id,
            redirect_uri=no_refresh_redirect,
            scope="gymlog:read gymlog:write offline_access",
            resource=settings.PUBLIC_BASE_URL + "/mcp",
            state="no-refresh-state",
        ),
    )
    assert location.startswith(no_refresh_redirect)
    token_response = token_exchange(
        logged_client,
        code_from_redirect(location),
        client_id=no_refresh_id,
        redirect_uri=no_refresh_redirect,
    )
    assert token_response.status_code == 200, token_response.content
    assert "access_token" in token_response.json()
    assert "refresh_token" not in token_response.json()


def test_cimd_pinned_fallbacks_full_flow(user, monkeypatch):
    def blocked(_cid):
        raise RuntimeError("client metadata endpoint returned HTTP 403")

    monkeypatch.setattr(cimd, "fetch_cimd", blocked)
    test_client = login(user)
    cases = [
        ("https://chatgpt.com/oauth/client.json", "https://chatgpt.com/connector_platform_oauth_redirect", "ChatGPT"),
        ("https://chatgpt.com/oauth/codex/client.json", "http://127.0.0.1:43130/callback", "Codex"),
        ("https://claude.ai/oauth/mcp-oauth-client-metadata", "https://claude.ai/api/mcp/auth_callback", "Claude"),
        ("https://claude.ai/oauth/claude-code-client-metadata", "http://localhost:43131/callback", "Claude Code"),
        ("https://grok.com/oauth/mcp-client.json", "https://grok.com/connectors-oauth-exchange-code/", "Grok"),
        ("https://antigravity.google/oauth/client-metadata.json", "https://antigravity.google/oauth-callback", "Google Antigravity"),
        ("https://cursor.com/oauth/mcp-client.json", "https://www.cursor.com/agents/mcp/oauth/callback", "Cursor"),
        ("https://vscode.dev/oauth/client-metadata.json", "https://vscode.dev/redirect", "Visual Studio Code"),
    ]
    for client_id, redirect_uri, name in cases:
        location = test_client.get(
            "/api/auth/oauth2/authorize?"
            + authorize_query(
                client_id=client_id,
                redirect_uri=redirect_uri,
                scope="openid email offline_access gymlog:read gymlog:write",
                resource=settings.PUBLIC_BASE_URL + "/mcp",
                state="fallback-state",
            )
        )
        assert location.status_code == 302, location.content
        consent_url = location["Location"]
        assert consent_url.startswith("/consent?"), (client_id, consent_url)
        page = test_client.get(consent_url)
        assert page.status_code == 200
        assert name in page.content.decode()
        row = OAuthClient.objects.get(client_id=client_id)
        assert row.name == name
        assert row.client_discovery_id == client_id


def test_signed_oauth_query_canonicalization():
    secret = "test-secret"
    from apps.oauth.utils import sign_oauth_query, with_signed_query

    query = "client_id=gymlog-spa&scope=gymlog%3Aread+gymlog%3Awrite&state=x"
    signed = with_signed_query(query, secret)
    assert verify_signed_oauth_query(signed, secret)
    assert not verify_signed_oauth_query(signed + "&state=evil", secret)

    # Parameter order does not matter for verification.
    params = parse_query_pairs(query)
    reordered = "&".join(f"{k}={v}" for k, v in reversed(params))
    sig = sign_oauth_query(query, secret)
    assert verify_signed_oauth_query(reordered + "&sig=" + sig, secret)

    # lang_override is excluded from the canonical signature.
    assert verify_signed_oauth_query(signed + "&lang_override=ru", secret)
