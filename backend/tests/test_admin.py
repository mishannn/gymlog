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
)


def panel_form(client, cookie, path, data):
    return client.post(
        path,
        data=data,
        headers={"origin": BASE, "cookie": cookie},
        follow_redirects=False,
    )


def test_admin_panel_soft_delete_restore_and_audit(client, admin_cookie):
    email = f"panel-{uuid.uuid4().hex[:8]}@example.com"
    user = create_admin_user(client, admin_cookie, email, "password12345", "Panel User")
    cookie = sign_in(client, email, "password12345")
    token = oauth_token(client, cookie, resource=f"{BASE}/api")["access_token"]
    workout_id = str(uuid.uuid4())
    body = {
        "workouts": [
            {
                "workout": {"id": workout_id, "date": "2026-12-02", "createdAt": 1, "updatedAt": 1},
                "exercises": [
                    {
                        "id": f"{workout_id}-entry",
                        "exerciseId": "ds-0025",
                        "position": 1,
                        "sets": [
                            {"id": f"{workout_id}-set", "position": 1, "weight": 70, "reps": 5, "createdAt": 1, "updatedAt": 1}
                        ],
                    }
                ],
            }
        ]
    }
    response = client.post(
        "/api/sync",
        content=__import__("json").dumps(body),
        headers={"authorization": f"Bearer {token}", "content-type": "application/json"},
    )
    assert response.status_code == 200

    detail = client.get(f"/admin/panel/workouts/{workout_id}", headers={"cookie": admin_cookie})
    assert detail.status_code == 200
    assert "ds-0025" in detail.text
    csrf = html_value(detail.text, "csrf")
    page_cookie = cookie_header(detail)
    deleted = panel_form(
        client,
        f"{admin_cookie}; {page_cookie}",
        f"/admin/panel/workouts/{workout_id}/delete",
        {"csrf": csrf, "lang": "en"},
    )
    assert deleted.status_code == 302
    assert "notice=workoutDeleted" in deleted.headers["location"]

    async def deleted_at():
        from sqlalchemy import select

        from app.db import get_session_factory
        from app.models import Workout

        factory = get_session_factory()
        async with factory() as session:
            return (
                await session.execute(select(Workout).where(Workout.id == workout_id))
            ).scalar_one().deleted_at

    assert asyncio.run(deleted_at()) is not None

    detail = client.get(f"/admin/panel/workouts/{workout_id}", headers={"cookie": admin_cookie})
    restore_csrf = html_value(detail.text, "csrf")
    restored = panel_form(
        client,
        f"{admin_cookie}; {cookie_header(detail)}",
        f"/admin/panel/workouts/{workout_id}/restore",
        {"csrf": restore_csrf, "lang": "en"},
    )
    assert restored.status_code == 302
    assert "notice=workoutRestored" in restored.headers["location"]
    assert asyncio.run(deleted_at()) is None

    async def audit_count():
        from sqlalchemy import and_, func, select

        from app.db import get_session_factory
        from app.models import AdminAudit

        factory = get_session_factory()
        async with factory() as session:
            return (
                await session.execute(
                    select(func.count()).select_from(AdminAudit).where(
                        and_(
                            AdminAudit.target_type == "workout",
                            AdminAudit.target_id == workout_id,
                        )
                    )
                )
            ).scalar_one()

    assert asyncio.run(audit_count()) >= 2

    # Keep this fixture out of later sync assertions.
    async def cleanup():
        from sqlalchemy import delete

        from app.db import get_session_factory
        from app.models import SetEntry, Workout, WorkoutExercise

        factory = get_session_factory()
        async with factory() as session:
            await session.execute(delete(SetEntry).where(SetEntry.workout_id == workout_id))
            await session.execute(
                delete(WorkoutExercise).where(WorkoutExercise.workout_id == workout_id)
            )
            await session.execute(delete(Workout).where(Workout.id == workout_id))
            await session.commit()

    asyncio.run(cleanup())


def test_admin_ban_unban_and_permanent_delete(client, admin_cookie):
    email = f"ban-{uuid.uuid4().hex[:8]}@example.com"
    user = create_admin_user(client, admin_cookie, email, "password12345", "Ban User")
    page = client.get("/admin/panel/users", headers={"cookie": admin_cookie})
    csrf = html_value(page.text, "csrf")
    page_cookie = cookie_header(page)
    banned = panel_form(
        client,
        f"{admin_cookie}; {page_cookie}",
        f"/admin/panel/users/{user['id']}/ban",
        {"csrf": csrf, "ban_reason": "integration test", "lang": "en"},
    )
    assert banned.status_code == 302
    assert "notice=banned" in banned.headers["location"]
    denied = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": "password12345"},
        headers={"origin": BASE, "cf-connecting-ip": "198.51.100.36"},
    )
    assert denied.status_code in (401, 403)

    page = client.get("/admin/panel/users", headers={"cookie": admin_cookie})
    unbanned = panel_form(
        client,
        f"{admin_cookie}; {cookie_header(page)}",
        f"/admin/panel/users/{user['id']}/unban",
        {"csrf": html_value(page.text, "csrf"), "lang": "en"},
    )
    assert unbanned.status_code == 302
    assert "notice=unbanned" in unbanned.headers["location"]
    login = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": "password12345"},
        headers={"origin": BASE, "cf-connecting-ip": "198.51.100.36"},
    )
    assert login.status_code == 200

    page = client.get("/admin/panel/users?q=" + email, headers={"cookie": admin_cookie})
    csrf = html_value(page.text, "csrf")
    page_cookie = cookie_header(page)
    wrong_email = panel_form(
        client,
        f"{admin_cookie}; {page_cookie}",
        f"/admin/panel/users/{user['id']}/delete",
        {"csrf": csrf, "confirm_email": "wrong@example.com", "lang": "en"},
    )
    assert wrong_email.status_code == 302
    assert "notice=deleteConfirm" in wrong_email.headers["location"]
    deleted = panel_form(
        client,
        f"{admin_cookie}; {page_cookie}",
        f"/admin/panel/users/{user['id']}/delete",
        {"csrf": csrf, "confirm_email": email, "lang": "en"},
    )
    assert deleted.status_code == 302
    assert "notice=userDeleted" in deleted.headers["location"]

    async def missing():
        from app.db import get_session_factory
        from app.models import User

        factory = get_session_factory()
        async with factory() as session:
            return await session.get(User, user["id"])

    assert asyncio.run(missing()) is None


def test_admin_self_protection(client, admin_cookie):
    page = client.get("/admin/panel/users?q=admin%40example.com", headers={"cookie": admin_cookie})
    csrf = html_value(page.text, "csrf")
    page_cookie = cookie_header(page)
    async def admin_id():
        from sqlalchemy import select

        from app.db import get_session_factory
        from app.models import User

        factory = get_session_factory()
        async with factory() as session:
            return (
                await session.execute(select(User.id).where(User.email == "admin@example.com"))
            ).scalar_one()

    identifier = asyncio.run(admin_id())
    demote = panel_form(
        client,
        f"{admin_cookie}; {page_cookie}",
        f"/admin/panel/users/{identifier}/role",
        {"csrf": csrf, "role": "user", "lang": "en"},
    )
    assert demote.status_code == 302
    assert "notice=actionFailed" in demote.headers["location"]
    delete = panel_form(
        client,
        f"{admin_cookie}; {page_cookie}",
        f"/admin/panel/users/{identifier}/delete",
        {"csrf": csrf, "confirm_email": "admin@example.com", "lang": "en"},
    )
    assert delete.status_code == 302
    assert "notice=actionFailed" in delete.headers["location"]


def test_rate_limits_and_security_headers(client):
    ip = "198.51.100.77"
    for _ in range(5):
        response = client.post(
            "/api/auth/sign-in/email",
            json={"email": "rate-limit@example.com", "password": "not-the-password"},
            headers={"origin": BASE, "cf-connecting-ip": ip},
        )
        assert response.status_code == 401
    blocked = client.post(
        "/api/auth/sign-in/email",
        json={"email": "rate-limit@example.com", "password": "not-the-password"},
        headers={"origin": BASE, "cf-connecting-ip": ip},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0

    reset_ip = "198.51.100.78"
    for password in ("wrong-1", "wrong-2"):
        response = client.post(
            "/api/auth/sign-in/email",
            json={"email": "a@example.com", "password": password},
            headers={"origin": BASE, "cf-connecting-ip": reset_ip},
        )
        assert response.status_code == 401
    success = client.post(
        "/api/auth/sign-in/email",
        json={"email": "a@example.com", "password": "password12345"},
        headers={"origin": BASE, "cf-connecting-ip": reset_ip},
    )
    assert success.status_code == 200

    sign_in_page = client.get("/sign-in")
    assert "default-src 'none'" in sign_in_page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in sign_in_page.headers["content-security-policy"]
    assert sign_in_page.headers["x-frame-options"] == "DENY"
    assert sign_in_page.headers["x-content-type-options"] == "nosniff"
    assert sign_in_page.headers["referrer-policy"] == "no-referrer"
    assert "camera=()" in sign_in_page.headers["permissions-policy"]
    assert sign_in_page.headers["cache-control"] == "no-store"
    assert "max-age=" in sign_in_page.headers["strict-transport-security"]
