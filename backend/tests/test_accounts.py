import hashlib
import json
import re
import time
import unicodedata

import pytest
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts import services
from apps.accounts.audit import admin_audit_rows, record_admin_audit
from apps.accounts.hashers import (
    GoArgon2idHasher,
    verify_password_hash,
    verify_raw_go_password,
    wrap_imported_hash,
)
from apps.accounts.models import AdminAudit, Approval, RateLimit, Session, User
from apps.accounts.ratelimit import (
    check as rl_check,
    email_key,
    ip_key,
    lock_duration,
    purge_expired,
    record_hit,
    reset as rl_reset,
    user_key,
)
from apps.accounts.security import (
    client_ip,
    constant_time_equal,
    csrf_valid,
    hash_identifier,
    links_for,
    oauth_query_from_sign_in_query,
    safe_next,
    same_origin,
    sha256_hex,
)


def html_value(text, name):
    m = re.search(r'name="' + re.escape(name) + r'" value="([^"]*)"', text)
    assert m, f"no {name} in page"
    return m.group(1)


def cookie_from(response, name="session_token"):
    for value in response.cookies.values():
        if value.key == name:
            return value.value
    return None


def make_csrf(client, path="/register", **kwargs):
    resp = client.get(path, **kwargs)
    token = html_value(resp.content.decode(), "csrf")
    csrf_cookie = resp.cookies.get("gymlog_csrf")
    assert csrf_cookie is not None
    return resp, token, csrf_cookie.value


@pytest.fixture(autouse=True)
def _clear_cleanup_hooks():
    from apps.accounts import cleanup

    before = list(cleanup._HOOKS)
    yield
    cleanup._HOOKS[:] = before


@pytest.mark.django_db
class TestHashing:
    def test_new_password_uses_go_argon2id(self):
        user = services.create_user("hash@example.com", "password12345", "Hash")
        assert user.password.startswith("argon2id_go$$argon2id$v=19$m=19456,t=2,p=1$")
        raw = user.password[len("argon2id_go$") :]
        ok, needs = verify_raw_go_password("password12345", raw)
        assert ok and not needs
        assert user.check_password("password12345")
        assert not user.check_password("wrong")

    def test_legacy_scrypt_raw_and_wrapped(self):
        password = "legacy-password-123"
        salt = "00112233445566778899aabbccddeeff"
        key = hashlib.scrypt(
            unicodedata.normalize("NFKC", password).encode(),
            salt=salt.encode(),
            n=16384,
            r=16,
            p=1,
            dklen=64,
            maxmem=64 * 1024 * 1024,
        )
        raw = salt + ":" + key.hex()
        valid, needs = verify_password_hash(password, raw)
        assert valid and needs
        wrapped = wrap_imported_hash(raw)
        assert wrapped.startswith("scrypt_legacy$")
        valid, needs = verify_password_hash(password, wrapped)
        assert valid and needs
        valid, needs = verify_password_hash("wrong", wrapped)
        assert not valid

    def test_go_argon2_wrong_params_needs_rehash(self):
        from argon2.low_level import Type, hash_secret_raw
        import base64

        salt = b"0123456789abcdef"
        raw = hash_secret_raw(
            secret=b"password12345",
            salt=salt,
            time_cost=3,
            memory_cost=65536,
            parallelism=4,
            hash_len=32,
            type=Type.ID,
        )
        stored = "$argon2id$v=19$m=65536,t=3,p=4$" + base64.b64encode(salt).decode().rstrip("=") + "$" + base64.b64encode(raw).decode().rstrip("=")
        valid, needs = verify_password_hash("password12345", stored)
        assert valid and needs
        wrapped = "argon2id_go$" + stored
        assert GoArgon2idHasher().must_update(wrapped)

    def test_corrupt_and_oversized_hashes_fail_closed(self, monkeypatch):
        import base64

        from apps.accounts import hashers

        salt = base64.b64encode(b"0123456789abcdef").decode().rstrip("=")
        digest = base64.b64encode(b"x" * 32).decode().rstrip("=")
        oversized = f"$argon2id$v=19$m=999999999,t=2,p=1${salt}${digest}"
        assert verify_password_hash("password12345", oversized) == (False, False)
        corrupt_values = [
            "$argon2id$v=19$m=oops,t=2,p=1$" + salt + "$" + digest,
            "$argon2id$v=19$broken",
            "argon2id_go$",
            "$argon2id$v=19$m=19456,t=2,p=1$!!!$!!!",
            "pbkdf2_sha256$999999999$salt$hash",
            "pbkdf2_sha256$abc$salt$hash",
            "!unusable-password-marker",
        ]
        for value in corrupt_values:
            assert verify_password_hash("password12345", value) == (False, False)
        assert verify_password_hash("password12345", None) == (False, False)

        burned = []
        monkeypatch.setattr(hashers, "_burn_password_check", lambda value: burned.append(value))
        assert hashers.verify_password_hash("secret", None) == (False, False)
        assert hashers.verify_password_hash("secret", "!unusable") == (False, False)
        assert burned == ["secret", "secret"]

    def test_rehash_on_sign_in(self):
        user = services.create_user("rehash@example.com", "password12345", "Rehash")
        # replace with a legacy scrypt hash
        salt = "aabbccddeeff00112233445566778899"
        key = hashlib.scrypt(
            "password12345".encode(),
            salt=salt.encode(),
            n=16384,
            r=16,
            p=1,
            dklen=64,
            maxmem=64 * 1024 * 1024,
        )
        user.password = wrap_imported_hash(salt + ":" + key.hex())
        user.save(update_fields=["password"])
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "rehash@example.com", "password": "password12345"}),
            content_type="application/json",
            **{"HTTP_ORIGIN": "http://localhost:8000"},
        )
        assert resp.status_code == 200
        user.refresh_from_db()
        assert user.password.startswith("argon2id_go$")
        assert user.check_password("password12345")


@pytest.mark.django_db
class TestRegistrationAndSignIn:
    def test_register_approval_and_sign_in_flow(self):
        client = Client()
        resp, csrf, csrf_cookie = make_csrf(client, "/register?lang=ru", HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9")
        page = resp.content.decode()
        assert resp.status_code == 200
        assert 'lang="ru"' in page
        assert "Создайте аккаунт" in page
        resp = client.post(
            "/register",
            {
                "csrf": csrf,
                "name": "Pending User",
                "email": "Pending@Example.com",
                "password": "password12345",
                "password_confirm": "password12345",
                "lang": "ru",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
            HTTP_CF_CONNECTING_IP="198.51.100.11",
        )
        assert resp.status_code == 200
        assert "Заявка отправлена" in resp.content.decode()
        user = User.objects.get(email="pending@example.com")
        assert user.banned is True
        assert user.ban_reason == services.PENDING_APPROVAL_REASON
        assert Approval.objects.get(user=user).status == "pending"

        # Pending user cannot sign in through JSON API.
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "pending@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "INVALID_CREDENTIALS"

        # Unban pending must be refused.
        admin = services.create_user("admin@example.com", "password12345", "Admin", "admin", True, None)
        with pytest.raises(Exception) as exc:
            services.unban_user(admin, user.id)
        assert getattr(exc.value, "status", None) == 409

        services.approve_user(user.id, admin.id)
        user.refresh_from_db()
        assert user.banned is False
        assert Approval.objects.get(user=user).status == "approved"

        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "pending@example.com", "password": "password12345"}),
            content_type="application/json",
            HTTP_CF_CONNECTING_IP="198.51.100.11",
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["user"]["email"] == "pending@example.com"
        assert body["token"]
        assert "session_token" in resp.cookies
        token = cookie_from(resp)

        resp = client.get("/api/auth/get-session", HTTP_COOKIE=f"session_token={token}")
        assert resp.status_code == 200
        data = json.loads(resp.content)
        assert data["user"]["email"] == "pending@example.com"
        assert data["session"]["userId"] == user.id
        assert data["session"]["expiresAt"].endswith("+00:00")

        # get-session without cookie is literal null.
        anon = Client()
        resp = anon.get("/api/auth/get-session")
        assert resp.status_code == 200
        assert resp.content.strip() == b"null"

        # API sign out.
        resp = client.post("/api/auth/sign-out", HTTP_COOKIE=f"session_token={token}")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}
        resp = client.get("/api/auth/get-session", HTTP_COOKIE=f"session_token={token}")
        assert resp.content.strip() == b"null"

    def test_duplicate_register_and_honeypot(self):
        client = Client()
        services.create_user("exists@example.com", "password12345", "Exists")
        resp, csrf, csrf_cookie = make_csrf(client)
        resp = client.post(
            "/register",
            {
                "csrf": csrf,
                "name": "Exists",
                "email": "exists@example.com",
                "password": "password12345",
                "password_confirm": "password12345",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 200
        assert "Registration submitted" in resp.content.decode()
        assert User.objects.filter(email="exists@example.com").count() == 1

        resp, csrf, csrf_cookie = make_csrf(client)
        resp = client.post(
            "/register",
            {
                "csrf": csrf,
                "name": "Bot",
                "email": "bot@example.com",
                "password": "password12345",
                "password_confirm": "password12345",
                "website": "http://spam.example",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 200
        assert "Registration submitted" in resp.content.decode()
        assert not User.objects.filter(email="bot@example.com").exists()

    def test_duplicate_registration_race_returns_user_already_exists(self, monkeypatch):
        existing = services.create_user("race@example.com", "password12345", "Race")
        monkeypatch.setattr(services, "get_user_by_email", lambda email: None)
        with pytest.raises(services.UserAlreadyExists):
            services.create_user("race@example.com", "other-password-1", "Race 2")
        assert User.objects.filter(email="race@example.com").count() == 1
        existing.refresh_from_db()
        assert existing.check_password("password12345")
        assert not existing.check_password("other-password-1")

    def test_sign_in_rotates_previous_cookie_session(self):
        services.create_user("rotate@example.com", "password12345", "Rotate")
        client = Client()
        payload = json.dumps({"email": "rotate@example.com", "password": "password12345"})
        first = client.post("/api/auth/sign-in/email", payload, content_type="application/json")
        first_token = cookie_from(first)
        assert first_token
        second = client.post(
            "/api/auth/sign-in/email",
            payload,
            content_type="application/json",
            HTTP_COOKIE=f"session_token={first_token}",
        )
        second_token = cookie_from(second)
        assert second_token and second_token != first_token
        assert not Session.objects.filter(token_hash=sha256_hex(first_token)).exists()
        check = client.get("/api/auth/get-session", HTTP_COOKIE=f"session_token={first_token}")
        assert check.content.strip() == b"null"

    def test_post_sign_in_sanitizes_oauth_query(self):
        services.create_user("oauthq@example.com", "password12345", "OAuthQ")
        client = Client()
        _resp, csrf, csrf_cookie = make_csrf(client, "/sign-in")
        resp = client.post(
            "/sign-in",
            {
                "csrf": csrf,
                "oauth_query": "client_id=gymlog-spa&state=ok&redirect_uri=%0d%0aevil&evil=1",
                "next": "",
                "email": "oauthq@example.com",
                "password": "password12345",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 302
        location = resp["Location"]
        assert location == "http://localhost:8000/api/auth/oauth2/authorize?client_id=gymlog-spa&state=ok"
        assert "evil" not in location

    def test_register_validation_errors_and_csrf(self):
        client = Client()
        resp, csrf, csrf_cookie = make_csrf(client)
        # missing csrf
        resp = client.post(
            "/register",
            {"name": "X", "email": "x@example.com", "password": "password12345", "password_confirm": "password12345"},
            HTTP_ORIGIN="http://localhost:8000",
        )
        assert resp.status_code == 400
        # short password
        resp = client.post(
            "/register",
            {
                "csrf": csrf,
                "name": "X",
                "email": "x@example.com",
                "password": "short",
                "password_confirm": "short",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 400
        assert "at least 8 characters" in resp.content.decode()
        # cross-origin rejected
        resp = client.post(
            "/register",
            {"name": "X", "email": "xx@example.com", "password": "password12345", "password_confirm": "password12345"},
            HTTP_ORIGIN="https://evil.example",
        )
        assert resp.status_code == 403

    def test_sign_in_form_next_oauth_and_cookie_redirect(self):
        services.create_user("user@example.com", "password12345", "User")
        client = Client()
        resp, csrf, csrf_cookie = make_csrf(client, "/sign-in?next=%2Faccount")
        resp = client.post(
            "/sign-in",
            {
                "csrf": csrf,
                "oauth_query": "",
                "next": "/account",
                "email": "user@example.com",
                "password": "password12345",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 302
        assert resp["Location"] == "/account"
        assert "session_token" in resp.cookies
        token = cookie_from(resp)
        # existing cookie visiting /sign-in redirects to /account
        resp = client.get("/sign-in", HTTP_COOKIE=f"session_token={token}")
        assert resp.status_code == 302 and resp["Location"] == "/account"
        # unsafe next is ignored
        resp = client.get("/sign-in?next=https://evil.example", HTTP_COOKIE="")
        assert resp.status_code == 200
        # oauth_query preserved; POST redirects to authorize URL
        resp, csrf, csrf_cookie = make_csrf(
            client,
            "/sign-in?client_id=gymlog-spa&redirect_uri=https%3A%2F%2Fapp.example%2Fcb&response_type=code&state=abc&evil=1",
        )
        assert resp.status_code == 200
        page = resp.content.decode()
        assert 'name="oauth_query"' in page
        assert "client_id=gymlog-spa" in page and "state=abc" in page
        resp = client.post(
            "/sign-in",
            {
                "csrf": csrf,
                "oauth_query": "client_id=gymlog-spa&state=abc",
                "next": "",
                "email": "user@example.com",
                "password": "password12345",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 302
        assert resp["Location"].startswith("http://localhost:8000/api/auth/oauth2/authorize?client_id=gymlog-spa")

    def test_pending_and_banned_users_cannot_sign_in_ssr(self):
        admin = services.create_user("admin2@example.com", "password12345", "Admin", "admin", True, None)
        pending = services.create_user("p2@example.com", "password12345", "P", approved=False)
        banned = services.create_user("b2@example.com", "password12345", "B", approved=True)
        services.ban_user(admin, banned.id, "spam")
        for email in ("p2@example.com", "b2@example.com"):
            client = Client()
            resp, csrf, csrf_cookie = make_csrf(client, "/sign-in")
            resp = client.post(
                "/sign-in",
                {
                    "csrf": csrf,
                    "email": email,
                    "password": "password12345",
                    "lang": "en",
                },
                HTTP_ORIGIN="http://localhost:8000",
                HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
            )
            assert resp.status_code == 401
            assert "Invalid email or password." in resp.content.decode()

    def test_sign_out_form_requires_csrf(self):
        services.create_user("so@example.com", "password12345", "SO")
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "so@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        token = cookie_from(resp)
        resp = client.post("/sign-out", {"lang": "en"}, HTTP_ORIGIN="http://localhost:8000")
        assert resp.status_code == 400
        fresh = Client()
        resp, csrf, csrf_cookie = make_csrf(fresh, "/sign-in?lang=en")
        resp = client.post(
            "/sign-out",
            {"csrf": csrf, "lang": "en"},
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 302
        assert resp["Location"] == "/sign-in?lang=en"
        assert Session.objects.filter(user__email="so@example.com").count() == 0


@pytest.mark.django_db
class TestAccountPageAndDeletion:
    def test_account_page_redirects_and_ru_content(self):
        client = Client()
        resp = client.get("/account?lang=ru")
        assert resp.status_code == 302
        assert resp["Location"] == "/sign-in?next=%2Faccount&lang=ru"

        services.create_user("acc@example.com", "password12345", "Acc")
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "acc@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        token = cookie_from(resp)
        resp = client.get("/account?lang=ru", HTTP_COOKIE=f"session_token={token}")
        assert resp.status_code == 200
        page = resp.content.decode()
        assert 'lang="ru"' in page
        assert "Аккаунт и безопасность" in page
        assert "Настройки → Сброс" in page
        assert 'name="robots"' in page
        assert resp["X-Robots-Tag"].startswith("noindex")

    def test_password_change_rotates_session_and_audits(self):
        services.create_user("pw@example.com", "old-password-123", "PW")
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "pw@example.com", "password": "old-password-123"}),
            content_type="application/json",
        )
        old_token = cookie_from(resp)
        page = client.get("/account?lang=en", HTTP_COOKIE=f"session_token={old_token}")
        csrf = html_value(page.content.decode(), "csrf")
        csrf_cookie = page.cookies["gymlog_csrf"].value
        # missing csrf
        resp = client.post(
            "/account/password",
            {
                "current_password": "old-password-123",
                "new_password": "new-password-456",
                "new_password_confirm": "new-password-456",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={old_token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 400
        # wrong current
        resp = client.post(
            "/account/password",
            {
                "csrf": csrf,
                "current_password": "wrong",
                "new_password": "new-password-456",
                "new_password_confirm": "new-password-456",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={old_token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 400
        assert "Could not change the password" in resp.content.decode()
        # success
        resp = client.post(
            "/account/password",
            {
                "csrf": csrf,
                "current_password": "old-password-123",
                "new_password": "new-password-456",
                "new_password_confirm": "new-password-456",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={old_token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 302
        assert resp["Location"] == "/account?lang=en&notice=passwordChanged"
        new_token = cookie_from(resp)
        assert new_token and new_token != old_token
        assert AdminAudit.objects.filter(action="account.password_change").exists()
        assert not Session.objects.filter(token_hash=__import__("apps.accounts.security", fromlist=["sha256_hex"]).sha256_hex(old_token)).exists()
        user = User.objects.get(email="pw@example.com")
        assert user.check_password("new-password-456")

    def test_account_delete_validation_and_cleanup(self):
        from apps.accounts import cleanup

        calls = []
        cleanup.register_cleanup_hook(lambda uid: calls.append(uid))
        user = services.create_user("del@example.com", "delete-password-123", "Del")
        record_admin_audit(
            actor_user_id=user.id,
            action="registration.pending",
            target_type="user",
            target_id=user.id,
            detail={"email": user.email},
            ip_address="198.51.100.5",
        )
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "del@example.com", "password": "delete-password-123"}),
            content_type="application/json",
        )
        token = cookie_from(resp)
        page = client.get("/account", HTTP_COOKIE=f"session_token={token}")
        csrf = html_value(page.content.decode(), "csrf")
        csrf_cookie = page.cookies["gymlog_csrf"].value
        # wrong email
        resp = client.post(
            "/account/delete",
            {
                "csrf": csrf,
                "current_password": "delete-password-123",
                "confirm_email": "other@example.com",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 400
        assert User.objects.filter(pk=user.id).exists()
        # wrong password
        resp = client.post(
            "/account/delete",
            {
                "csrf": csrf,
                "current_password": "wrong",
                "confirm_email": "del@example.com",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 400
        # success
        resp = client.post(
            "/account/delete",
            {
                "csrf": csrf,
                "current_password": "delete-password-123",
                "confirm_email": "del@example.com",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 302
        assert resp["Location"] == "/sign-in?deleted=1&lang=en"
        assert not User.objects.filter(pk=user.id).exists()
        assert calls == [user.id]
        assert not AdminAudit.objects.filter(detail_json__contains="del@example.com").exists()
        assert AdminAudit.objects.filter(action="account.delete").exists()

    def test_last_admin_delete_requires_checkbox(self):
        admin = services.create_user("lastadmin@example.com", "password12345", "Admin", "admin", True, None)
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "lastadmin@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        token = cookie_from(resp)
        page = client.get("/account", HTTP_COOKIE=f"session_token={token}")
        csrf = html_value(page.content.decode(), "csrf")
        csrf_cookie = page.cookies["gymlog_csrf"].value
        data = {
            "csrf": csrf,
            "current_password": "password12345",
            "confirm_email": "lastadmin@example.com",
            "lang": "en",
        }
        resp = client.post(
            "/account/delete",
            data,
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 400
        assert "Confirm that you understand" in resp.content.decode()
        assert User.objects.filter(pk=admin.id).exists()
        data["confirm_last_admin"] = "yes"
        resp = client.post(
            "/account/delete",
            data,
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={token}; gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 302
        assert not User.objects.filter(pk=admin.id).exists()


@pytest.mark.django_db
class TestJsonAuthEndpoints:
    def test_disabled_endpoints(self):
        client = Client()
        resp = client.post("/api/auth/sign-up/email", "{}", content_type="application/json")
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "SIGN_UP_DISABLED"
        resp = client.post("/api/auth/oauth2/register", "{}", content_type="application/json")
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "REGISTRATION_DISABLED"

    def test_change_password_api_rotates_session(self):
        services.create_user("api-pw@example.com", "password12345", "API")
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "api-pw@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        cookie = cookie_from(resp)
        resp = client.post(
            "/api/auth/change-password",
            json.dumps({"currentPassword": "password12345", "newPassword": "new-password-999"}),
            content_type="application/json",
            HTTP_COOKIE=f"session_token={cookie}",
        )
        assert resp.status_code == 200 and resp.json() == {"ok": True}
        assert AdminAudit.objects.filter(action="account.password_change").exists()
        new_cookie = cookie_from(resp)
        assert new_cookie and new_cookie != cookie
        old_check = client.get("/api/auth/get-session", HTTP_COOKIE=f"session_token={cookie}")
        assert old_check.content.strip() == b"null"
        new_check = client.get("/api/auth/get-session", HTTP_COOKIE=f"session_token={new_cookie}")
        assert json.loads(new_check.content)["user"]["email"] == "api-pw@example.com"
        resp = client.post(
            "/api/auth/change-password",
            json.dumps({"currentPassword": "wrong", "newPassword": "x12345678"}),
            content_type="application/json",
            HTTP_COOKIE=f"session_token={new_cookie}",
        )
        assert resp.status_code == 400
        resp = client.post(
            "/api/auth/change-password",
            json.dumps({"currentPassword": "new-password-999", "newPassword": "short"}),
            content_type="application/json",
            HTTP_COOKIE=f"session_token={new_cookie}",
        )
        assert resp.status_code == 400

    def test_login_rate_limit_and_retry_after(self):
        ip = "198.51.100.77"
        client = Client()
        body = json.dumps({"email": "rate-limit@example.com", "password": "not-the-password"})
        for i in range(5):
            resp = client.post(
                "/api/auth/sign-in/email",
                body,
                content_type="application/json",
                HTTP_CF_CONNECTING_IP=ip,
            )
            assert resp.status_code == 401, i
        resp = client.post(
            "/api/auth/sign-in/email",
            body,
            content_type="application/json",
            HTTP_CF_CONNECTING_IP=ip,
        )
        assert resp.status_code == 429
        assert resp.json()["error"]["code"] == "RATE_LIMITED"
        assert int(resp["Retry-After"]) >= 1

    def test_successful_login_resets_keys(self):
        services.create_user("reset@example.com", "password12345", "Reset")
        ip = "198.51.100.88"
        client = Client()
        body = json.dumps({"email": "reset@example.com", "password": "wrong"})
        for _ in range(3):
            client.post("/api/auth/sign-in/email", body, content_type="application/json", HTTP_CF_CONNECTING_IP=ip)
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "reset@example.com", "password": "password12345"}),
            content_type="application/json",
            HTTP_CF_CONNECTING_IP=ip,
        )
        assert resp.status_code == 200
        # After reset another 5 failures are allowed before blocking.
        for _ in range(5):
            resp = client.post("/api/auth/sign-in/email", body, content_type="application/json", HTTP_CF_CONNECTING_IP=ip)
            assert resp.status_code == 401

    def test_api_origin_checks_reject_foreign_and_null(self):
        services.create_user("origin@example.com", "password12345", "Origin")
        client = Client()
        body = json.dumps({"email": "origin@example.com", "password": "password12345"})
        for origin in ("https://evil.example", "null"):
            resp = client.post(
                "/api/auth/sign-in/email",
                body,
                content_type="application/json",
                HTTP_ORIGIN=origin,
            )
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "FORBIDDEN"
        resp = client.post("/api/auth/sign-in/email", body, content_type="application/json")
        assert resp.status_code == 200
        token = cookie_from(resp)
        resp = client.post(
            "/api/auth/sign-out",
            HTTP_ORIGIN="https://evil.example",
            HTTP_COOKIE=f"session_token={token}",
        )
        assert resp.status_code == 403
        assert Session.objects.filter(token_hash=sha256_hex(token)).exists()
        resp = client.post(
            "/api/auth/change-password",
            json.dumps({"currentPassword": "password12345", "newPassword": "new-password-1"}),
            content_type="application/json",
            HTTP_ORIGIN="https://evil.example",
            HTTP_COOKIE=f"session_token={token}",
        )
        assert resp.status_code == 403
        resp = client.post("/api/auth/sign-out", HTTP_COOKIE=f"session_token={token}")
        assert resp.status_code == 200 and resp.json() == {"ok": True}

    def test_change_password_api_rate_limit_and_audit(self):
        services.create_user("api-rl@example.com", "password12345", "API RL")
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "api-rl@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        token = cookie_from(resp)
        wrong = json.dumps({"currentPassword": "wrong-password", "newPassword": "new-password-1"})
        for _ in range(4):
            resp = client.post(
                "/api/auth/change-password",
                wrong,
                content_type="application/json",
                HTTP_COOKIE=f"session_token={token}",
            )
            assert resp.status_code == 400
        resp = client.post(
            "/api/auth/change-password",
            wrong,
            content_type="application/json",
            HTTP_COOKIE=f"session_token={token}",
        )
        assert resp.status_code == 429
        assert resp.json()["error"]["code"] == "RATE_LIMITED"
        assert int(resp["Retry-After"]) >= 1
        resp = client.post(
            "/api/auth/change-password",
            json.dumps({"currentPassword": "password12345", "newPassword": "new-password-1"}),
            content_type="application/json",
            HTTP_COOKIE=f"session_token={token}",
        )
        assert resp.status_code == 429

    def test_banned_user_stale_session_is_rejected(self):
        user = services.create_user("stale@example.com", "password12345", "Stale")
        token = services.create_session(user)
        user.banned = True
        user.ban_reason = "banned directly"
        user.save(update_fields=["banned", "ban_reason"])
        client = Client()
        resp = client.get("/account", HTTP_COOKIE=f"session_token={token}")
        assert resp.status_code == 302 and "/sign-in" in resp["Location"]
        resp = client.get("/api/auth/get-session", HTTP_COOKIE=f"session_token={token}")
        assert resp.content.strip() == b"null"
        resp = client.post(
            "/api/auth/change-password",
            json.dumps({"currentPassword": "password12345", "newPassword": "new-password-1"}),
            content_type="application/json",
            HTTP_COOKIE=f"session_token={token}",
        )
        assert resp.status_code == 401

    def test_sign_in_accepts_form_encoded_body(self):
        services.create_user("form@example.com", "password12345", "Form")
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            {"email": "form@example.com", "password": "password12345"},
        )
        assert resp.status_code == 200
        assert resp.json()["user"]["email"] == "form@example.com"

    def test_get_session_does_not_leak_password(self):
        services.create_user("leak@example.com", "password12345", "Leak")
        client = Client()
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "leak@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        cookie = cookie_from(resp)
        resp = client.get("/api/auth/get-session", HTTP_COOKIE=f"session_token={cookie}")
        assert "password" not in resp.content.decode()


@pytest.mark.django_db
class TestServicesAndRateLimit:
    def test_public_user_shape_and_states(self):
        user = services.create_user("shape@example.com", "password12345", "Shape")
        data = services.public_user(user)
        assert set(data) == {"id", "email", "name", "role", "banned", "banReason", "approvalStatus", "createdAt"}
        assert data["role"] == "user"
        assert data["approvalStatus"] == "approved"
        assert data["banReason"] is None
        assert isinstance(data["createdAt"], int)

    def test_approval_reject_ban_unban_and_protections(self):
        admin1 = services.create_user("a1@example.com", "password12345", "A1", "admin", True, None)
        admin2 = services.create_user("a2@example.com", "password12345", "A2", "admin", True, None)
        user = services.create_user("u1@example.com", "password12345", "U1")
        # self demote and ban protections
        with pytest.raises(Exception) as exc:
            services.admin_update_user(admin1, admin1.id, role="user")
        assert getattr(exc.value, "message", "") == "You cannot remove your own admin role."
        with pytest.raises(Exception) as exc:
            services.admin_update_user(admin1, admin1.id, banned=True)
        assert getattr(exc.value, "message", "") == "You cannot ban your own account."
        # last admin protection when only one active admin
        services.set_role(admin1, admin2.id, "user")
        with pytest.raises(Exception) as exc:
            services.ban_user(admin1, admin1.id)
        assert getattr(exc.value, "message", "") == "You cannot ban your own account."
        with pytest.raises(Exception) as exc:
            services.admin_update_user(admin1, admin1.id, role="user")
        assert "own admin" in getattr(exc.value, "message", "")
        # ban and unban user
        out = services.admin_update_user(admin1, user.id, banned=True, banReason="testing")
        assert out["banned"] is True and out["ban_reason"] == "testing"
        with pytest.raises(Exception):
            services.admin_update_user(admin1, user.id, banned="yes")
        out = services.admin_update_user(admin1, user.id, banned=False)
        assert out["banned"] is False
        # pending cannot be unbanned via PATCH
        pending = services.create_user("p@example.com", "password12345", "P", approved=False)
        with pytest.raises(Exception) as exc:
            services.admin_update_user(admin1, pending.id, banned=False)
        assert getattr(exc.value, "status", None) == 409
        services.reject_user(pending.id, admin1.id, "no")
        assert Approval.objects.get(user_id=pending.id).status == "rejected"
        assert Approval.objects.get(user_id=pending.id).note == "no"
        assert User.objects.get(pk=pending.id).banned is True
        assert not services.user_may_sign_in(pending)

    def test_rate_limit_windows_and_escalation(self):
        assert lock_duration(4, 0, 0) == 0
        assert lock_duration(5, 0, 0) == 15 * 60 * 1000
        assert lock_duration(0, 10, 0) == 60 * 60 * 1000
        assert lock_duration(0, 0, 20) == 24 * 60 * 60 * 1000
        now = 1_700_000_000_000
        key = ip_key("unit", "1.2.3.4")
        for i in range(5):
            record_hit([key], now + i)
        chk = rl_check([key], now + 5)
        assert chk.blocked is True
        assert chk.retry_after > 0
        rl_reset([key])
        assert not rl_check([key], now + 5).blocked
        # window expiry resets attempts
        for _ in range(4):
            record_hit([key], now)
        record_hit([key], now + 16 * 60 * 1000)
        assert not rl_check([key], now + 16 * 60 * 1000 + 1).blocked

    def test_email_and_user_keys_and_hash_identifier(self):
        secret = "test-secret"
        assert email_key("login", hash_identifier(secret, "A@B.com")) == email_key("login", hash_identifier(secret, " a@b.com "))
        assert user_key("password", "x").startswith("password:user:")
        assert constant_time_equal("abc", "abc") and not constant_time_equal("abc", "abd")

    def test_non_admin_actor_cannot_mutate_users(self):
        admin = services.create_user("admin3@example.com", "password12345", "Admin", "admin", True, None)
        actor = services.create_user("actor@example.com", "password12345", "Actor")
        target = services.create_user("target3@example.com", "password12345", "Target")
        calls = [
            lambda: services.set_role(actor, target.id, "admin"),
            lambda: services.ban_user(actor, target.id, "nope"),
            lambda: services.admin_update_user(actor, target.id, banned=True),
            lambda: services.admin_update_user(actor, admin.id, role="user"),
        ]
        for call in calls:
            with pytest.raises(Exception) as exc:
                call()
            assert getattr(exc.value, "status", None) == 403
        target.refresh_from_db()
        admin.refresh_from_db()
        assert target.role == "user" and target.banned is False
        assert admin.role == "admin"

    def test_active_admin_count_excludes_pending_banned_and_checks_approval(self):
        admin1 = services.create_user("act1@example.com", "password12345", "A1", "admin", True, None)
        admin2 = services.create_user("act2@example.com", "password12345", "A2", "admin", True, None)
        assert services.count_active_admins() == 2
        Approval.objects.filter(user=admin2).update(status=Approval.Status.PENDING)
        assert services.count_active_admins() == 1
        Approval.objects.filter(user=admin2).update(status=Approval.Status.APPROVED)
        admin2.banned = True
        admin2.save(update_fields=["banned"])
        assert services.count_active_admins() == 1
        admin2.banned = False
        admin2.role = "admin,user"
        admin2.save(update_fields=["role", "banned"])
        assert services.count_active_admins() == 2
        assert services.is_admin_role(admin1.role) and services.is_admin_role(admin2.role)

    def test_record_hit_recovers_from_concurrent_insert_race(self, monkeypatch):
        from django.db import IntegrityError

        from apps.accounts import ratelimit

        key = ip_key("race", "9.9.9.9")
        now = 1_700_000_000_000

        def raising_create(**kwargs):
            raise IntegrityError("duplicate key")

        monkeypatch.setattr(ratelimit.RateLimit.objects, "create", raising_create)
        # Must not leak TransactionManagementError from the broken inner atomic.
        ratelimit.record_hit([key], now)
        ratelimit.record_hit([key], now + 1)

    def test_rate_limit_purge_expired(self):
        now = 1_700_000_000_000
        old_key = ip_key("purge", "1.1.1.1")
        active_key = ip_key("purge", "2.2.2.2")
        record_hit([old_key], now - 3 * 24 * 60 * 60 * 1000)
        record_hit([active_key], now)
        RateLimit.objects.filter(pk=active_key).update(blocked_until=now + 60_000)
        assert purge_expired(now) == 1
        assert not RateLimit.objects.filter(pk=old_key).exists()
        assert RateLimit.objects.filter(pk=active_key).exists()

    def test_cleanup_hook_failure_rolls_back_account_deletion(self):
        from apps.accounts import cleanup

        user = services.create_user("rollback@example.com", "password12345", "Rollback")
        token = services.create_session(user)

        def failing_hook(uid):
            raise RuntimeError("cleanup failed")

        cleanup.register_cleanup_hook(failing_hook)
        with pytest.raises(RuntimeError):
            services.delete_user_data(user.id, actor_user_id=user.id)
        assert User.objects.filter(pk=user.id).exists()
        assert Session.objects.filter(token_hash=sha256_hex(token)).exists()
        assert not AdminAudit.objects.filter(action="account.delete", target_id=user.id).exists()

    def test_delete_user_data_uses_oauth_revoke_service(self, monkeypatch):
        from apps.oauth import services as oauth_services

        user = services.create_user("oauthdel@example.com", "password12345", "OAuthDel")
        revoked = []
        monkeypatch.setattr(
            oauth_services,
            "revoke_user_grants",
            lambda uid: revoked.append(str(uid)) or {},
        )
        services.delete_user_data(user.id, actor_user_id=user.id)
        assert revoked == [user.id]
