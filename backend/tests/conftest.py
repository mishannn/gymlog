from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:////tmp/opencode/gymlog-pytest.db")
os.environ.setdefault("BETTER_AUTH_URL", "https://example.com")
os.environ.setdefault("APP_ORIGIN", "https://mishannn.github.io")
os.environ.setdefault("APP_HOME_URL", "https://mishannn.github.io/gymlog/")
os.environ.setdefault("BETTER_AUTH_SECRET", "test-secret-at-least-32-characters-long")
os.environ.setdefault("ADMIN_BOOTSTRAP_TOKEN", "test-bootstrap-token")

from fastapi.testclient import TestClient

from app.db import Base, get_engine, get_session_factory
from app.main import app
from app.models import OauthClient, OauthResource
from app.services.catalog_seed import KNOWN_TARGETS, seed_dataset, seed_reference

BASE = "https://example.com"
APP_HOME = "https://mishannn.github.io/gymlog/"
REDIRECT = "https://mishannn.github.io/gymlog/oauth/callback"

DATASET = [
    {
        "id": "0001",
        "name": "3/4 sit-up",
        "name_ru": "Скручивания 3/4",
        "category": "waist",
        "equipment": "body weight",
        "target": "abs",
        "muscle_group": "hip flexors",
        "secondary_muscles": ["hip flexors", "lower back"],
        "steps_ru": ["Лечь", "Подняться"],
        "image": "images/0001.jpg",
        "gif": "videos/0001.gif",
        "attribution": "test",
    },
    {
        "id": "0025",
        "name": "barbell bench press",
        "name_ru": "Жим штанги лёжа",
        "category": "chest",
        "equipment": "barbell",
        "target": "pectorals",
        "muscle_group": "pectorals",
        "secondary_muscles": ["triceps", "delts"],
        "steps_ru": ["Лечь", "Жать"],
        "image": "images/0025.jpg",
        "gif": "videos/0025.gif",
        "attribution": "test",
    },
    {
        "id": "0043",
        "name": "barbell full squat",
        "name_ru": "Приседания со штангой",
        "category": "upper legs",
        "equipment": "barbell",
        "target": "glutes",
        "muscle_group": "glutes",
        "secondary_muscles": ["quads", "hamstrings"],
        "steps_ru": ["Встать", "Присесть"],
        "image": "images/0043.jpg",
        "gif": "videos/0043.gif",
        "attribution": "test",
    },
    {
        "id": "0100",
        "name": "dumbbell bench press",
        "name_ru": "Жим гантелей лёжа",
        "category": "chest",
        "equipment": "dumbbell",
        "target": "pectorals",
        "muscle_group": "pectorals",
        "secondary_muscles": ["triceps", "delts"],
        "steps_ru": ["Лечь", "Жать"],
        "image": "images/0100.jpg",
        "gif": "videos/0100.gif",
        "attribution": "test",
    },
    {
        "id": "0200",
        "name": "barbell romanian deadlift",
        "name_ru": "Румынская тяга",
        "category": "upper legs",
        "equipment": "barbell",
        "target": "hamstrings",
        "muscle_group": "hamstrings",
        "secondary_muscles": ["glutes"],
        "steps_ru": ["Взять", "Тянуть"],
        "image": "images/0200.jpg",
        "gif": "videos/0200.gif",
        "attribution": "test",
    },
]


def html_value(text: str, name: str) -> str:
    match = re.search(rf'name="{name}" value="([^"]*)"', text)
    if not match:
        raise AssertionError(f"no {name} in page")
    return html.unescape(match.group(1))


def cookie_header(response) -> str:
    return "; ".join(value.split(";")[0] for value in response.headers.get_list("set-cookie"))


def b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def challenge(verifier: str) -> str:
    return b64url(hashlib.sha256(verifier.encode()).digest())


def new_verifier() -> str:
    return b64url(os.urandom(32))


def sign_in(client: TestClient, email: str, password: str) -> str:
    response = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": password},
        headers={"origin": BASE},
    )
    assert response.status_code == 200, response.text
    return cookie_header(response)


def admin_csrf(client: TestClient, admin_cookie: str) -> tuple[str, str]:
    response = client.get("/admin/csrf", headers={"cookie": admin_cookie})
    assert response.status_code == 200, response.text
    return response.json()["token"], cookie_header(response)


def admin_headers(admin_cookie: str, csrf: str, csrf_cookie: str) -> dict:
    return {
        "content-type": "application/json",
        "cookie": f"{admin_cookie}; {csrf_cookie}",
        "origin": BASE,
        "x-csrf-token": csrf,
    }


def create_admin_user(
    client: TestClient, admin_cookie: str, email: str, password: str, name: str, role: str = "user"
) -> dict:
    csrf, csrf_cookie = admin_csrf(client, admin_cookie)
    response = client.post(
        "/admin/users",
        json={"email": email, "password": password, "name": name, "role": role},
        headers=admin_headers(admin_cookie, csrf, csrf_cookie),
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]


def oauth_token(
    client: TestClient,
    cookie: str,
    resource: str = f"{BASE}/api",
    scope: str = "gymlog:read gymlog:write offline_access",
) -> dict:
    verifier = new_verifier()
    params = {
        "client_id": "gymlog-spa",
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "scope": scope,
        "state": "test-state",
        "code_challenge": challenge(verifier),
        "code_challenge_method": "S256",
        "resource": resource,
    }
    response = client.get(
        "/api/auth/oauth2/authorize",
        params=params,
        headers={"cookie": cookie},
        follow_redirects=False,
    )
    location = response.headers.get("location")
    assert location, response.text
    if location.startswith(REDIRECT):
        code = re.search(r"code=([^&]+)", location).group(1)
    else:
        consent = client.get(location, headers={"cookie": cookie})
        assert consent.status_code == 200, consent.text
        csrf = html_value(consent.text, "csrf")
        oauth_query = html_value(consent.text, "oauth_query")
        consent_cookie = cookie_header(consent)
        accepted = client.post(
            "/consent",
            data={"csrf": csrf, "oauth_query": oauth_query, "decision": "allow", "lang": "en"},
            headers={"origin": BASE, "cookie": f"{cookie}; {consent_cookie}"},
            follow_redirects=False,
        )
        assert accepted.status_code == 302, accepted.text
        code = re.search(r"code=([^&]+)", accepted.headers["location"]).group(1)
    response = client.post(
        "/api/auth/spa/exchange",
        json={
            "code": code,
            "code_verifier": verifier,
            "client_id": "gymlog-spa",
            "redirect_uri": REDIRECT,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def mcp_call(client: TestClient, token: str, method: str, params=None) -> tuple[int, dict]:
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        headers={
            "authorization": f"Bearer {token}",
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
        },
    )
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    return response.status_code, payload


def tool(client: TestClient, token: str, name: str, args: dict) -> dict:
    status, payload = mcp_call(client, token, "tools/call", {"name": name, "arguments": args})
    assert status == 200, payload
    result = payload.get("result") or {}
    if result.get("structuredContent"):
        return result["structuredContent"]
    content = result.get("content") or []
    if content and content[0].get("type") == "text":
        return json.loads(content[0]["text"])
    return {}


def api(client: TestClient, token: str, path: str, method: str = "GET", body=None, headers=None):
    return client.request(
        method,
        path,
        content=json.dumps(body) if body is not None else None,
        headers={
            "authorization": f"Bearer {token}",
            "content-type": "application/json",
            **(headers or {}),
        },
    )


@pytest.fixture(scope="session", autouse=True)
def seeded_database():
    path = Path("/tmp/opencode/gymlog-pytest.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)

    async def setup():
        from app.services.accounts import create_user

        async with get_engine().begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = get_session_factory()
        async with factory() as session:
            await seed_reference(session, KNOWN_TARGETS)
            await seed_dataset(session, DATASET)
            session.add(
                OauthClient(
                    id="client_gymlog_spa",
                    client_id="gymlog-spa",
                    name="Gymlog SPA",
                    redirect_uris=[REDIRECT],
                    scopes=["openid", "profile", "email", "offline_access", "gymlog:read", "gymlog:write"],
                    token_endpoint_auth_method="none",
                    application_type="web",
                    grant_types=["authorization_code", "refresh_token"],
                    response_types=["code"],
                    require_pkce=True,
                    disabled=False,
                    skip_consent=False,
                )
            )
            for identifier, name in ((f"{BASE}/mcp", "Gymlog MCP"), (f"{BASE}/api", "Gymlog sync API")):
                session.add(
                    OauthResource(
                        id=identifier,
                        identifier=identifier,
                        name=name,
                        access_token_ttl=3600,
                        refresh_token_ttl=30 * 24 * 3600,
                        allowed_scopes=["gymlog:read", "gymlog:write"],
                        disabled=False,
                        policy_version=1,
                    )
                )
            await session.flush()
            await create_user(
                session,
                email="admin@example.com",
                password="password12345",
                name="Admin",
                role="admin",
                approved=True,
            )
            await create_user(
                session,
                email="a@example.com",
                password="password12345",
                name="A",
                role="user",
                approved=True,
            )
            await create_user(
                session,
                email="b@example.com",
                password="password12345",
                name="B",
                role="user",
                approved=True,
            )
            await session.commit()

    asyncio.run(setup())
    yield


@pytest.fixture(scope="session")
def client():
    with TestClient(app, base_url=BASE) as value:
        yield value


@pytest.fixture(autouse=True)
def _clear_client_cookies(client):
    client.cookies.clear()


@pytest.fixture()
def admin_cookie(client):
    return sign_in(client, "admin@example.com", "password12345")


@pytest.fixture()
def user_a(client):
    cookie = sign_in(client, "a@example.com", "password12345")
    return cookie, oauth_token(client, cookie)


@pytest.fixture()
def user_b(client):
    cookie = sign_in(client, "b@example.com", "password12345")
    return cookie, oauth_token(client, cookie)
