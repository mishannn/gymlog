from __future__ import annotations

import asyncio
import uuid

from .conftest import (
    BASE,
    cookie_header,
    create_admin_user,
    html_value,
    oauth_token,
    sign_in,
    tool,
)


def test_account_profile_password_and_oauth_revocation(client, admin_cookie):
    email = f"account-{uuid.uuid4().hex[:8]}@example.com"
    old_password = "old-password-123"
    new_password = "new-password-456"
    user = create_admin_user(client, admin_cookie, email, old_password, "Account User")
    cookie = sign_in(client, email, old_password)
    grant = oauth_token(client, cookie, resource=f"{BASE}/mcp")

    page = client.get("/account?lang=ru", headers={"cookie": cookie})
    assert page.status_code == 200
    assert 'lang="ru"' in page.text
    assert "Аккаунт и безопасность" in page.text
    assert email in page.text
    assert 'name="current_password"' in page.text
    assert "Настройки → Сброс" in page.text
    assert page.headers["x-robots-tag"].startswith("noindex")

    csrf = html_value(page.text, "csrf")
    csrf_cookie = cookie_header(page)
    submit = lambda body: client.post(
        "/account/password",
        data=body,
        headers={
            "origin": BASE,
            "cookie": f"{cookie}; {csrf_cookie}",
            "cf-connecting-ip": "198.51.100.61",
        },
        follow_redirects=False,
    )
    missing_csrf = submit(
        {
            "current_password": old_password,
            "new_password": new_password,
            "new_password_confirm": new_password,
            "lang": "en",
        }
    )
    assert missing_csrf.status_code == 400
    wrong = submit(
        {
            "csrf": csrf,
            "current_password": "wrong-password",
            "new_password": new_password,
            "new_password_confirm": new_password,
            "lang": "en",
        }
    )
    assert wrong.status_code == 400
    assert "Could not change the password" in wrong.text
    changed = submit(
        {
            "csrf": csrf,
            "current_password": old_password,
            "new_password": new_password,
            "new_password_confirm": new_password,
            "lang": "en",
        }
    )
    assert changed.status_code == 302
    assert changed.headers["location"] == "/account?lang=en&notice=passwordChanged"
    assert "session_token=" in changed.headers.get("set-cookie", "")
    new_cookie = cookie_header(changed)

    refresh = client.post(
        "/api/auth/spa/refresh",
        json={"refresh_token": grant["refresh_token"], "client_id": "gymlog-spa"},
    )
    assert 400 <= refresh.status_code < 500

    old_login = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": old_password},
        headers={"origin": BASE, "cf-connecting-ip": "198.51.100.62"},
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": new_password},
        headers={"origin": BASE, "cf-connecting-ip": "198.51.100.62"},
    )
    assert new_login.status_code == 200
    assert client.get("/account", headers={"cookie": new_cookie}).status_code == 200

    async def audit_rows():
        from sqlalchemy import select

        from app.db import get_session_factory
        from app.models import AdminAudit

        factory = get_session_factory()
        async with factory() as session:
            return (
                await session.execute(
                    select(AdminAudit).where(
                        AdminAudit.action == "account.password_change",
                        AdminAudit.target_id == user["id"],
                    )
                )
            ).scalars().all()

    rows = asyncio.run(audit_rows())
    assert len(rows) == 1
    assert rows[0].detail_json is None


def test_last_admin_guard_and_account_deletion(client, admin_cookie):
    page = client.get("/account", headers={"cookie": admin_cookie})
    csrf = html_value(page.text, "csrf")
    csrf_cookie = cookie_header(page)
    blocked = client.post(
        "/account/delete",
        data={
            "csrf": csrf,
            "current_password": "password12345",
            "confirm_email": "admin@example.com",
            "lang": "en",
        },
        headers={"origin": BASE, "cookie": f"{admin_cookie}; {csrf_cookie}"},
    )
    assert blocked.status_code == 400
    assert "Confirm that you understand" in blocked.text

    email = f"delete-{uuid.uuid4().hex[:8]}@example.com"
    password = "delete-password-123"
    user = create_admin_user(client, admin_cookie, email, password, "Delete User")
    cookie = sign_in(client, email, password)
    mcp_token = oauth_token(client, cookie, resource=f"{BASE}/mcp")["access_token"]
    logged = tool(
        client,
        mcp_token,
        "log_workout",
        {
            "request_id": "delete-owned-1",
            "date": "2026-12-01",
            "exercises": [{"exercise": "Жим штанги лёжа", "sets": [{"weight": 40, "reps": 5}]}],
        },
    )
    workout_id = logged["workout"]["workout"]["id"]

    page = client.get("/account", headers={"cookie": cookie})
    csrf = html_value(page.text, "csrf")
    csrf_cookie = cookie_header(page)
    submit = lambda body: client.post(
        "/account/delete",
        data=body,
        headers={"origin": BASE, "cookie": f"{cookie}; {csrf_cookie}"},
        follow_redirects=False,
    )
    wrong_password = submit(
        {"csrf": csrf, "current_password": "wrong", "confirm_email": email, "lang": "en"}
    )
    assert wrong_password.status_code == 400
    wrong_email = submit(
        {"csrf": csrf, "current_password": password, "confirm_email": "other@example.com", "lang": "en"}
    )
    assert wrong_email.status_code == 400
    deleted = submit(
        {"csrf": csrf, "current_password": password, "confirm_email": email, "lang": "en"}
    )
    assert deleted.status_code == 302
    assert deleted.headers["location"] == "/sign-in?deleted=1&lang=en"

    async def check():
        from sqlalchemy import select

        from app.db import get_session_factory
        from app.models import AdminAudit, SetEntry, User, Workout

        factory = get_session_factory()
        async with factory() as session:
            assert await session.get(User, user["id"]) is None
            assert (
                await session.execute(select(Workout).where(Workout.user_id == user["id"]))
            ).scalars().all() == []
            assert (
                await session.execute(select(SetEntry).where(SetEntry.workout_id == workout_id))
            ).scalars().all() == []
            audits = (
                await session.execute(select(AdminAudit))
            ).scalars().all()
            serialized = " ".join(
                f"{row.action} {row.detail_json or ''}" for row in audits
            )
            assert email not in serialized

    asyncio.run(check())
    login = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": password},
        headers={"origin": BASE, "cf-connecting-ip": "198.51.100.65"},
    )
    assert login.status_code == 401
    page = client.get("/sign-in?deleted=1&lang=en")
    assert "Your account and its server data have been deleted" in page.text
    assert "Settings → Reset" in page.text
