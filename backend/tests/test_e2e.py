"""Cross-feature HTTP verification using the same flow as the browser SPA."""

import base64
import hashlib
import html
import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.conf import settings
from django.test import Client

from apps.accounts import services as accounts
from apps.oauth import services as oauth

pytestmark = pytest.mark.django_db

REDIRECT = "https://mishannn.github.io/gymlog/oauth/callback"
VERIFIER = "e2e-" + "x" * 43


def _challenge():
    digest = hashlib.sha256(VERIFIER.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _hidden(document, name):
    match = re.search(rf'name="{re.escape(name)}"\s+value="([^"]*)"', document)
    assert match, f"missing hidden field {name}"
    return html.unescape(match.group(1))


def _mcp(client, token, tool, arguments):
    response = client.post(
        "/mcp",
        data=json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    assert response.status_code == 200, response.content
    payload = response.json()
    assert "result" in payload, payload
    structured = payload["result"].get("structuredContent")
    if structured is not None:
        return structured
    return json.loads(payload["result"]["content"][0]["text"])


def test_browser_sign_in_oauth_sync_refresh_and_mcp():
    oauth.provision_clients(settings.PUBLIC_BASE_URL)
    user = accounts.create_user("e2e@example.com", "password12345", "E2E User")
    browser = Client()

    sign_in = browser.post(
        "/api/auth/sign-in/email",
        data=json.dumps({"email": user.email, "password": "password12345"}),
        content_type="application/json",
    )
    assert sign_in.status_code == 200, sign_in.content
    assert "session_token" in sign_in.cookies

    query = urlencode(
        {
            "client_id": "gymlog-spa",
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "scope": "gymlog:read gymlog:write offline_access",
            "state": "browser-state",
            "code_challenge": _challenge(),
            "code_challenge_method": "S256",
            "resource": settings.PUBLIC_BASE_URL + "/api",
        }
    )
    authorize = browser.get("/api/auth/oauth2/authorize?" + query)
    assert authorize.status_code == 302
    assert authorize["Location"].startswith("/consent?")

    consent_page = browser.get(authorize["Location"])
    assert consent_page.status_code == 200
    document = consent_page.content.decode()
    consent = browser.post(
        "/consent",
        {
            "csrf": _hidden(document, "csrf"),
            "oauth_query": _hidden(document, "oauth_query"),
            "decision": "allow",
            "lang": "en",
        },
        HTTP_ORIGIN=settings.PUBLIC_BASE_URL,
    )
    assert consent.status_code == 302, consent.content
    redirect = consent["Location"]
    assert redirect.startswith(REDIRECT)
    values = parse_qs(urlsplit(redirect).query)
    assert values["state"] == ["browser-state"]
    code = values["code"][0]

    exchange = Client().post(
        "/api/auth/spa/exchange",
        data=json.dumps(
            {
                "code": code,
                "code_verifier": VERIFIER,
                "client_id": "gymlog-spa",
                "redirect_uri": REDIRECT,
            }
        ),
        content_type="application/json",
    )
    assert exchange.status_code == 200, exchange.content
    tokens = exchange.json()
    access = tokens["access_token"]
    refresh = tokens["refresh_token"]
    assert access and refresh

    sync = Client().get("/api/sync", HTTP_AUTHORIZATION=f"Bearer {access}")
    assert sync.status_code == 200, sync.content
    state = sync.json()
    assert state["workouts"] == []
    assert state["meals"] == []
    assert state["foodItems"] == []
    assert isinstance(state["syncedAt"], int)

    # The API token must not be accepted by the MCP resource.
    rejected = Client().post(
        "/mcp",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {access}",
    )
    assert rejected.status_code == 401

    agent_redirect = "https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback"
    mcp_code, _ = oauth.issue_authorization_code(
        "gymlog-agent",
        user.id,
        None,
        agent_redirect,
        ["gymlog:read", "gymlog:write"],
        [settings.PUBLIC_BASE_URL + "/mcp"],
        _challenge(),
    )
    mcp_tokens = oauth.grant_authorization_code(
        mcp_code, "gymlog-agent", agent_redirect, VERIFIER
    )
    mcp = Client().post(
        "/mcp",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {mcp_tokens['access_token']}",
    )
    assert mcp.status_code == 200, mcp.content
    tools = mcp.json()["result"]["tools"]
    assert len(tools) == 28
    assert {tool["name"] for tool in tools} >= {"get_context", "log_workout", "log_meal"}

    refreshed = Client().post(
        "/api/auth/spa/refresh",
        data=json.dumps({"refresh_token": refresh, "client_id": "gymlog-spa"}),
        content_type="application/json",
    )
    assert refreshed.status_code == 200, refreshed.content
    new_access = refreshed.json()["access_token"]
    assert new_access and new_access != access

    # The refreshed bearer token works for the API but cannot call MCP.
    sync_again = Client().get("/api/sync", HTTP_AUTHORIZATION=f"Bearer {new_access}")
    assert sync_again.status_code == 200
    wrong_audience = Client().post(
        "/mcp",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {new_access}",
    )
    assert wrong_audience.status_code == 401


def test_write_then_idempotent_replay_and_account_cleanup():
    oauth.provision_clients(settings.PUBLIC_BASE_URL)
    user = accounts.create_user("cleanup@example.com", "password12345", "Cleanup")
    agent_redirect = "https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback"
    code, _ = oauth.issue_authorization_code(
        "gymlog-agent",
        user.id,
        None,
        agent_redirect,
        ["gymlog:read", "gymlog:write"],
        [settings.PUBLIC_BASE_URL + "/mcp"],
        _challenge(),
    )
    tokens = oauth.grant_authorization_code(
        code, "gymlog-agent", agent_redirect, VERIFIER
    )
    access = tokens["access_token"]
    client = Client()

    # A profile update is a write with no domain prerequisites.
    first = client.post(
        "/mcp",
        data=json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "set_profile",
                    "arguments": {
                        "request_id": "e2e-profile-1",
                        "experience": "intermediate",
                        "days_per_week": 4,
                    },
                },
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {access}",
    )
    assert first.status_code == 200
    result = json.loads(first.json()["result"]["content"][0]["text"])
    assert result["ok"] is True

    replay = client.post(
        "/mcp",
        data=json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "set_profile",
                    "arguments": {
                        "request_id": "e2e-profile-1",
                        "experience": "intermediate",
                        "days_per_week": 4,
                    },
                },
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {access}",
    )
    assert replay.status_code == 200
    replay_result = json.loads(replay.json()["result"]["content"][0]["text"])
    assert replay_result.get("duplicate") is True

    accounts.delete_user_data(user.id, actor_user_id=user.id, action="user.delete")
    from apps.mcp_api.models import IdempotencyKey, McpAudit, PendingAction
    from apps.oauth.models import OAuthAccessToken, OAuthRefreshToken
    from apps.training.models import UserProfile

    assert not UserProfile.objects.filter(user_id=user.id).exists()
    assert not IdempotencyKey.objects.filter(user_id=user.id).exists()
    assert not PendingAction.objects.filter(user_id=user.id).exists()
    assert not McpAudit.objects.filter(user_id=user.id).exists()
    assert not OAuthAccessToken.objects.filter(user_id=user.id).exists()
    assert not OAuthRefreshToken.objects.filter(user_id=user.id).exists()


def test_django_admin_login_serves_its_static_assets_with_admin_csp():
    response = Client().get("/admin/login/")
    assert response.status_code == 200
    document = response.content.decode()
    assert "/static/admin/css/base.css" in document
    assert "/static/admin/js/" in document
    assert "script-src 'self'" in response["Content-Security-Policy"]
    assert "default-src 'self'" in response["Content-Security-Policy"]


def test_settings_fail_closed_without_production_secrets():
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parent.parent
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "DJANGO_SECRET_KEY",
            "BETTER_AUTH_SECRET",
            "DJANGO_DEBUG",
            "ALLOWED_HOSTS",
            "TRUSTED_PROXY_IPS",
        }
    }
    env["DJANGO_DEBUG"] = "0"
    env["DATABASE_URL"] = "sqlite:///:memory:"
    failed = subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=backend,
        env=env,
        capture_output=True,
        text=True,
    )
    assert failed.returncode != 0
    assert "ImproperlyConfigured" in failed.stderr

    placeholder = dict(env)
    placeholder["DJANGO_SECRET_KEY"] = "dev-only-change-me-at-least-32-characters"
    placeholder["BETTER_AUTH_SECRET"] = "replace-with-another-long-random-secret"
    rejected = subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=backend,
        env=placeholder,
        capture_output=True,
        text=True,
    )
    assert rejected.returncode != 0
    assert "ImproperlyConfigured" in rejected.stderr

    # Production requires both secrets independently; neither may fall back to the other.
    only_django = dict(env)
    only_django["DJANGO_SECRET_KEY"] = "a" * 48
    missing_better = subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=backend,
        env=only_django,
        capture_output=True,
        text=True,
    )
    assert missing_better.returncode != 0
    assert "BETTER_AUTH_SECRET" in missing_better.stderr

    only_better = dict(env)
    only_better["BETTER_AUTH_SECRET"] = "b" * 48
    missing_django = subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=backend,
        env=only_better,
        capture_output=True,
        text=True,
    )
    assert missing_django.returncode != 0
    assert "DJANGO_SECRET_KEY" in missing_django.stderr

    strong = dict(env)
    strong["DJANGO_SECRET_KEY"] = "a" * 48
    strong["BETTER_AUTH_SECRET"] = "b" * 48
    strong["TRUSTED_PROXY_IPS"] = "127.0.0.1/32,10.0.0.0/8"
    ok = subprocess.run(
        [
            sys.executable,
            "-c",
            "import config.settings as s; print(s.DEBUG, 'testserver' in s.ALLOWED_HOSTS, s.TRUSTED_PROXY_IPS)",
        ],
        cwd=backend,
        env=strong,
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0, ok.stderr
    assert ok.stdout.strip() == "False False 127.0.0.1/32,10.0.0.0/8"


def test_dockerfile_includes_executable_entrypoint_without_copying_local_files():
    import re
    from pathlib import Path

    backend = Path(__file__).resolve().parent.parent
    dockerfile = (backend / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY . ." not in dockerfile
    copy_entry = re.search(
        r"^COPY\s+docker-entrypoint\.sh\s+\S+", dockerfile, re.MULTILINE
    )
    assert copy_entry is not None
    assert copy_entry.start() < dockerfile.index("collectstatic")
    assert re.search(
        r"chmod\s+0?755\s+/app/docker-entrypoint\.sh", dockerfile
    )
    assert 'ENTRYPOINT ["/app/docker-entrypoint.sh"]' in dockerfile
    assert "COPY --from=build --chown=gymlog:gymlog /app /app" in dockerfile
    assert not re.search(r"^COPY\s+(\.env|gymlog\.db|.*\.sqlite3)", dockerfile, re.M)
    entrypoint = backend / "docker-entrypoint.sh"
    assert entrypoint.stat().st_mode & 0o111
    assert "exec gunicorn config.wsgi:application" in entrypoint.read_text(
        encoding="utf-8"
    )
