from __future__ import annotations

from .conftest import (
    BASE,
    REDIRECT,
    admin_csrf,
    admin_headers,
    cookie_header,
    html_value,
    oauth_token,
)


def test_health_discovery_and_hardening(client):
    assert client.get("/health").json() == {"ok": True, "service": "gymlog-api"}
    resource = client.get("/.well-known/oauth-protected-resource/mcp")
    assert resource.status_code == 200
    assert resource.json()["resource"] == f"{BASE}/mcp"
    server = client.get("/.well-known/oauth-authorization-server/api/auth")
    assert server.status_code == 200
    assert server.json()["issuer"] == f"{BASE}/api/auth"
    api = client.get("/.well-known/oauth-protected-resource/api")
    assert api.json()["resource"] == f"{BASE}/api"
    for path in ("/api/sync", "/api/auth/spa/exchange"):
        response = client.options(
            path,
            headers={
                "origin": "https://mishannn.github.io",
                "access-control-request-method": "POST",
            },
        )
        assert response.status_code == 204
        assert response.headers["access-control-allow-origin"] == "https://mishannn.github.io"
    assert client.get("/api/sync").status_code == 401
    mcp = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"content-type": "application/json"},
    )
    assert mcp.status_code == 401
    assert "resource_metadata=" in mcp.headers["www-authenticate"]

    home = client.get("/")
    assert home.status_code == 200
    assert "Gymlog API" in home.text
    assert 'href="https://mishannn.github.io/gymlog/"' in home.text
    assert "frame-ancestors 'none'" in home.headers["content-security-policy"]
    assert home.headers["x-frame-options"] == "DENY"
    assert home.headers["cache-control"] == "no-store"
    assert "max-age=" in home.headers["strict-transport-security"]


def test_bootstrap_and_admin_json(client, admin_cookie):
    second = client.post(
        "/admin/bootstrap",
        json={"email": "x@example.com", "password": "password12345", "name": "X"},
        headers={"X-Bootstrap-Token": "test-bootstrap-token"},
    )
    assert second.status_code == 409

    csrf, csrf_cookie = admin_csrf(client, admin_cookie)
    users = client.get("/admin/users", headers={"cookie": admin_cookie})
    assert users.status_code == 200
    assert any(item["email"] == "a@example.com" for item in users.json()["items"])
    assert "clientSecret" not in users.text

    no_csrf = client.post(
        "/admin/users",
        json={"email": "csrf@example.com", "password": "password12345", "name": "No CSRF"},
        headers={"content-type": "application/json", "cookie": admin_cookie, "origin": BASE},
    )
    assert no_csrf.status_code == 403

    created = client.post(
        "/admin/users",
        json={"email": "csrf@example.com", "password": "password12345", "name": "CSRF"},
        headers=admin_headers(admin_cookie, csrf, csrf_cookie),
    )
    assert created.status_code == 201

    users_page = client.get("/admin/panel/users?q=a%40example.com", headers={"cookie": admin_cookie})
    assert users_page.status_code == 200
    assert "a@example.com" in users_page.text
    assert 'name="robots"' in users_page.text
    assert users_page.headers["x-robots-tag"].startswith("noindex")


def test_registration_is_approval_first(client, admin_cookie):
    page = client.get("/register?lang=ru", headers={"accept-language": "en-US,en;q=0.9"})
    assert page.status_code == 200
    assert 'lang="ru"' in page.text
    assert "Создайте аккаунт" in page.text
    csrf = html_value(page.text, "csrf")
    csrf_cookie = cookie_header(page)
    email = "pending@example.com"
    registered = client.post(
        "/register",
        data={
            "csrf": csrf,
            "name": "Pending User",
            "email": email,
            "password": "password12345",
            "password_confirm": "password12345",
            "website": "",
            "lang": "ru",
        },
        headers={"origin": BASE, "cookie": csrf_cookie, "cf-connecting-ip": "198.51.100.11"},
    )
    assert registered.status_code == 200
    assert "Заявка отправлена" in registered.text

    import asyncio

    from app.db import get_session_factory

    async def lookup():
        factory = get_session_factory()
        async with factory() as session:
            from sqlalchemy import select

            from app.models import User, UserApproval

            user = (
                await session.execute(select(User).where(User.email == email))
            ).scalar_one()
            approval = await session.get(UserApproval, user.id)
            return user.id, user.banned, approval.status

    user_id, banned, status = asyncio.run(lookup())
    assert banned is True
    assert status == "pending"

    blocked = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": "password12345"},
        headers={"origin": BASE, "cf-connecting-ip": "198.51.100.11"},
    )
    assert blocked.status_code in (401, 403)
    assert "session_token=" not in blocked.headers.get("set-cookie", "")

    users_page = client.get(
        f"/admin/panel/users?q={email}", headers={"cookie": admin_cookie}
    )
    csrf_token = html_value(users_page.text, "csrf")
    page_cookie = cookie_header(users_page)
    approved = client.post(
        f"/admin/panel/users/{user_id}/approve",
        data={"csrf": csrf_token, "lang": "en"},
        headers={"origin": BASE, "cookie": f"{admin_cookie}; {page_cookie}"},
        follow_redirects=False,
    )
    assert approved.status_code == 302
    assert "notice=approved" in approved.headers["location"]

    login = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": "password12345"},
        headers={"origin": BASE, "cf-connecting-ip": "198.51.100.11"},
    )
    assert login.status_code == 200
    assert "session_token=" in login.headers.get("set-cookie", "")


def test_sign_in_page_and_next(client, user_a):
    cookie, _token = user_a
    existing = client.get("/sign-in", headers={"cookie": cookie}, follow_redirects=False)
    assert existing.status_code == 302
    assert existing.headers["location"] == "/account"

    page = client.get("/sign-in?next=%2Fadmin%2Fpanel")
    csrf = html_value(page.text, "csrf")
    csrf_cookie = cookie_header(page)
    posted = client.post(
        "/sign-in",
        data={
            "csrf": csrf,
            "oauth_query": "",
            "next": "/admin/panel",
            "email": "a@example.com",
            "password": "password12345",
            "lang": "en",
        },
        headers={"origin": BASE, "cookie": csrf_cookie, "cf-connecting-ip": "198.51.100.42"},
        follow_redirects=False,
    )
    assert posted.status_code == 302
    assert posted.headers["location"] == "/admin/panel"
    assert "session_token=" in posted.headers.get("set-cookie", "")

    foreign = client.post(
        "/sign-in",
        data={"csrf": csrf, "oauth_query": "", "email": "a@example.com", "password": "password12345"},
        headers={"origin": "https://evil.example", "cookie": csrf_cookie},
    )
    assert foreign.status_code == 403


def test_oauth_authorization_and_audience(client, user_a):
    cookie, _token = user_a
    token = oauth_token(
        client,
        cookie,
        scope="openid profile email gymlog:read gymlog:write offline_access",
    )
    assert token["access_token"].count(".") == 2
    assert token["refresh_token"]
    assert token["id_token"].count(".") == 2
    state = client.get("/api/sync", headers={"authorization": f"Bearer {token['access_token']}"})
    assert state.status_code == 200
    assert state.json() == {"workouts": [], "customExercises": [], "syncedAt": state.json()["syncedAt"]}

    mcp_token = oauth_token(client, cookie, resource=f"{BASE}/mcp")
    wrong_audience = client.get(
        "/api/sync", headers={"authorization": f"Bearer {mcp_token['access_token']}"}
    )
    assert wrong_audience.status_code == 401

    userinfo = client.get(
        "/api/auth/oauth2/userinfo",
        headers={"authorization": f"Bearer {token['access_token']}"},
    )
    assert userinfo.status_code == 200
    assert userinfo.json()["email"] == "a@example.com"

    refresh = client.post(
        "/api/auth/spa/refresh",
        json={"refresh_token": token["refresh_token"], "client_id": "gymlog-spa"},
    )
    assert refresh.status_code == 200
    assert refresh.json()["access_token"].count(".") == 2


def test_consent_page_and_oauth_lang(client):
    verifier = "v" * 43
    params = {
        "client_id": "gymlog-spa",
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "scope": "gymlog:read gymlog:write offline_access",
        "state": "locale-state",
        "code_challenge": __import__("hashlib").sha256(verifier.encode()).hexdigest(),
        "code_challenge_method": "S256",
        "resource": f"{BASE}/mcp",
        "lang": "ru",
        "prompt": "consent",
    }
    # A syntactically valid challenge is enough here; the login redirect happens first.
    response = client.get("/api/auth/oauth2/authorize", params=params, follow_redirects=False)
    assert response.status_code == 302
    assert "/sign-in?" in response.headers["location"]
    assert "lang=ru" in response.headers["location"]
    sign_in_page = client.get(response.headers["location"])
    assert 'lang="ru"' in sign_in_page.text
    assert "Дневник тренировок" in sign_in_page.text
    assert "Train." not in sign_in_page.text
    assert "form-action" not in sign_in_page.headers["content-security-policy"]
