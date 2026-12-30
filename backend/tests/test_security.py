import json

import pytest
from django.http import HttpResponse
from django.test import Client, RequestFactory, override_settings

from apps.accounts import i18n
from apps.accounts.middleware import (
    CSP,
    PERMISSIONS_POLICY,
    SecurityHeadersMiddleware,
    SessionAuthMiddleware,
    add_security_headers,
)
from apps.accounts.security import (
    client_ip,
    links_for,
    locale_href,
    oauth_query_from_sign_in_query,
    parse_query_pairs,
    safe_next,
    same_origin,
    sanitize_oauth_query,
    sign_oauth_query,
    switch_locale_href,
    verify_signed_oauth_query,
    with_signed_query,
)


class TestLocaleAndHelpers:
    def test_detect_locale_cases(self):
        cases = {
            "ru-RU,ru;q=0.9,en;q=0.8": "ru",
            "en-US,en;q=0.9,ru;q=0.8": "en",
            "de-DE,de;q=0.9,ru;q=0.4": "ru",
            "de-DE,de;q=0.9": "en",
            "ru;q=0,en;q=0.5": "en",
            "": "en",
        }
        for header, want in cases.items():
            assert i18n.detect_locale(header) == want
        assert i18n.resolve_locale("en", "ru", "ru-RU") == "en"
        assert i18n.resolve_locale("", "ru", "en-US") == "ru"
        assert i18n.resolve_locale("de", "de", "ru-RU") == "ru"

    def test_safe_next_cases(self):
        cases = {
            "/admin/panel": "/admin/panel",
            "/admin/panel?tab=users": "/admin/panel?tab=users",
            "https://evil.example": "/",
            "//evil.example/path": "/",
            "/\\evil.example": "/",
            "/%5cevil.example": "/",
            "/%255cevil.example": "/",
            "/%2f%2fevil.example": "/",
            "javascript:alert(1)": "/",
            "/path\nSet-Cookie: x=1": "/",
            "": "/",
        }
        for value, want in cases.items():
            assert safe_next(value, "/") == want
        assert safe_next(None, "/") == "/"
        assert safe_next("x", "") == ""

    def test_query_helpers(self):
        assert oauth_query_from_sign_in_query(
            "client_id=gymlog-spa&redirect_uri=https%3A%2F%2Fexample.com%2Fcb&state=a&evil=1"
        ) == "client_id=gymlog-spa&redirect_uri=https%3A%2F%2Fexample.com%2Fcb&state=a"
        assert oauth_query_from_sign_in_query("state=abc") == ""
        assert sanitize_oauth_query("client_id=x&state=a%0d%0ab&evil=1") == "client_id=x"
        assert sanitize_oauth_query("client_id=&state=a") == ""
        assert sanitize_oauth_query("client_id=x&lang=ru") == "client_id=x&lang=ru"
        reg, sign = links_for("ru", "client_id=x", "/account")
        assert reg == "/register?lang=ru&oauth_query=client_id%3Dx&next=%2Faccount"
        assert sign == "/sign-in?lang=ru&oauth_query=client_id%3Dx&next=%2Faccount"
        reg, sign = links_for("ru", "client_id=x&evil=1", "https://evil.example/")
        assert reg == "/register?lang=ru&oauth_query=client_id%3Dx"
        assert sign == "/sign-in?lang=ru&oauth_query=client_id%3Dx"
        assert locale_href("/account?lang=ru&x=1", "en") == "/account?x=1&lang=en"
        assert locale_href("https://evil.example/x", "en") == "/?lang=en"
        assert switch_locale_href("ru", "/account") == "/account?lang=en"
        assert parse_query_pairs("a=1&a=2&b=x+y") == [("a", "1"), ("a", "2"), ("b", "x y")]

    def test_signed_oauth_query_helpers(self):
        secret = "test-secret"
        query = "client_id=gymlog-spa&state=a&scope=gymlog%3Aread"
        signed = with_signed_query(query, secret)
        assert verify_signed_oauth_query(signed, secret)
        reordered = "scope=gymlog%3Aread&state=a&client_id=gymlog-spa&sig=" + sign_oauth_query(query, secret)
        assert verify_signed_oauth_query(reordered, secret)
        assert verify_signed_oauth_query(signed + "&lang_override=ru", secret)
        assert not verify_signed_oauth_query(signed + "&state=evil", secret)
        assert not verify_signed_oauth_query(signed, "other-secret")

    def test_client_ip_precedence_and_truncation(self):
        rf = RequestFactory()
        req = rf.get(
            "/",
            REMOTE_ADDR="127.0.0.1",
            HTTP_CF_CONNECTING_IP="1.1.1.1",
            HTTP_X_FORWARDED_FOR="2.2.2.2, 3.3.3.3",
            HTTP_X_REAL_IP="4.4.4.4",
        )
        # XFF is preferred over client-spoofable CF-Connecting-IP; rightmost untrusted hop wins.
        assert client_ip(req) == "3.3.3.3"
        req = rf.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.5, 10.0.0.1")
        assert client_ip(req) == "203.0.113.5"
        req = rf.get("/", REMOTE_ADDR="127.0.0.1", HTTP_CF_CONNECTING_IP="1.1.1.1", HTTP_X_REAL_IP="4.4.4.4")
        assert client_ip(req) == "4.4.4.4"
        req = rf.get("/", REMOTE_ADDR="127.0.0.1", HTTP_CF_CONNECTING_IP="1.1.1.1")
        assert client_ip(req) == "1.1.1.1"
        req = rf.get("/", REMOTE_ADDR="127.0.0.1")
        assert client_ip(req) == "127.0.0.1"
        # Untrusted direct peers cannot spoof forwarding headers.
        req = rf.get(
            "/",
            REMOTE_ADDR="203.0.113.9",
            HTTP_CF_CONNECTING_IP="1.1.1.1",
            HTTP_X_FORWARDED_FOR="2.2.2.2, 3.3.3.3",
            HTTP_X_REAL_IP="4.4.4.4",
        )
        assert client_ip(req) == "203.0.113.9"
        req = rf.get("/", REMOTE_ADDR="::ffff:127.0.0.1", HTTP_X_REAL_IP="4.4.4.4")
        assert client_ip(req) == "4.4.4.4"
        req = rf.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="x" * 200)
        assert len(client_ip(req)) == 100
        req = rf.get("/", REMOTE_ADDR="")
        assert client_ip(req) == "unknown"

    @override_settings(TRUSTED_PROXY_IPS="10.0.0.0/8")
    def test_client_ip_trusted_proxy_setting(self):
        rf = RequestFactory()
        req = rf.get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="198.51.100.7")
        assert client_ip(req) == "198.51.100.7"
        req = rf.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="198.51.100.7")
        assert client_ip(req) == "127.0.0.1"

    @override_settings(PUBLIC_BASE_URL="https://example.com", APP_ORIGIN="https://app.example")
    def test_same_origin(self):
        rf = RequestFactory()
        assert same_origin(rf.post("/", HTTP_ORIGIN="https://example.com"))
        assert same_origin(rf.post("/", HTTP_ORIGIN="https://example.com/"))
        assert same_origin(rf.post("/", HTTP_ORIGIN="https://app.example"))
        assert not same_origin(rf.post("/", HTTP_ORIGIN="https://evil.example"))
        assert not same_origin(rf.post("/", HTTP_SEC_FETCH_SITE="cross-site"))
        assert same_origin(rf.post("/", HTTP_SEC_FETCH_SITE="same-origin"))
        assert same_origin(rf.post("/"))
        assert not same_origin(rf.post("/", HTTP_ORIGIN="null"))


@pytest.mark.django_db
class TestHeadersAndCookies:
    def test_security_headers_on_pages_and_api(self):
        client = Client()
        resp = client.get("/")
        assert resp.status_code == 200
        assert "Gymlog API" in resp.content.decode()
        assert resp["Content-Security-Policy"] == CSP
        assert "frame-ancestors 'none'" in resp["Content-Security-Policy"]
        assert resp["X-Frame-Options"] == "DENY"
        assert resp["X-Content-Type-Options"] == "nosniff"
        assert resp["Referrer-Policy"] == "no-referrer"
        assert resp["Permissions-Policy"] == PERMISSIONS_POLICY
        assert "camera=()" in resp["Permissions-Policy"]
        assert resp["Cache-Control"] == "no-store"
        assert "Strict-Transport-Security" not in resp
        # health also gets headers
        resp = client.get("/health")
        assert resp.json() == {"ok": True, "service": "gymlog-api"}
        assert resp["Content-Security-Policy"] == CSP

        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "no@example.com", "password": "x"}),
            content_type="application/json",
        )
        assert resp.status_code == 401
        assert resp["Cache-Control"] == "no-store"
        assert resp["Content-Security-Policy"] == CSP

    @override_settings(PUBLIC_BASE_URL="https://example.com")
    def test_https_hsts_secure_cookies_and_login_cookie_flags(self):
        from apps.accounts import services

        services.create_user("sec@example.com", "password12345", "Sec")
        client = Client()
        resp = client.get("/sign-in")
        assert resp["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"
        assert resp["Content-Security-Policy"] == CSP
        csrf_cookie = resp.cookies["gymlog_csrf"]
        assert csrf_cookie["httponly"] is True
        assert csrf_cookie["samesite"] == "Lax"
        assert csrf_cookie["secure"] is True
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "sec@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        assert resp.status_code == 200
        cookie = resp.cookies["session_token"]
        assert cookie["httponly"] is True
        assert cookie["samesite"] == "Lax"
        assert cookie["secure"] is True
        assert int(cookie["max-age"]) == 7 * 24 * 60 * 60

    def test_noindex_on_account_and_message_guards(self):
        client = Client()
        from apps.accounts import services

        services.create_user("acc2@example.com", "password12345", "Acc2")
        resp = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": "acc2@example.com", "password": "password12345"}),
            content_type="application/json",
        )
        token = resp.cookies["session_token"].value
        resp = client.get("/account", HTTP_COOKIE=f"session_token={token}")
        assert 'name="robots"' in resp.content.decode()
        assert resp["X-Robots-Tag"].startswith("noindex")
        # CSRF guard on password page message is noindex too
        page = client.get("/account", HTTP_COOKIE=f"session_token={token}")
        csrf = page.cookies["gymlog_csrf"].value
        resp = client.post(
            "/account/password",
            {"current_password": "password12345", "new_password": "password123456", "new_password_confirm": "password123456", "lang": "en"},
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"session_token={token}; gymlog_csrf={csrf}",
        )
        assert resp.status_code == 400
        assert 'name="robots"' in resp.content.decode()
        assert resp["X-Robots-Tag"].startswith("noindex")


@pytest.mark.django_db
class TestMiddleware:
    @override_settings(APP_ORIGIN="https://app.example")
    def test_cors_preflight_and_response(self):
        rf = RequestFactory()
        seen = {}

        def get_response(request):
            seen["called"] = True
            return HttpResponse("ok")

        mw = SecurityHeadersMiddleware(get_response)
        req = rf.options(
            "/api/sync",
            HTTP_ORIGIN="https://app.example",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        )
        resp = mw(req)
        assert resp.status_code == 204
        assert resp["Access-Control-Allow-Origin"] == "https://app.example"
        assert resp["Access-Control-Allow-Methods"] == "GET, POST, PATCH, OPTIONS"
        assert resp["Access-Control-Allow-Headers"] == "Authorization, Content-Type"
        assert resp["Access-Control-Max-Age"] == "86400"
        assert resp["Vary"] == "Origin"
        assert "called" not in seen

        req = rf.get("/api/sync", HTTP_ORIGIN="https://app.example")
        resp = mw(req)
        assert resp.status_code == 200
        assert resp["Access-Control-Allow-Origin"] == "https://app.example"
        assert resp["Content-Security-Policy"] == CSP
        assert resp["Cache-Control"] == "no-store"

        # Foreign origin gets no ACAO and no preflight allow headers.
        req = rf.options("/api/sync", HTTP_ORIGIN="https://evil.example")
        resp = mw(req)
        assert resp.status_code == 204
        assert "Access-Control-Allow-Origin" not in resp
        assert resp["Vary"] == "Origin"

        # Existing Vary values are preserved when Origin is appended.
        def varying_response(request):
            response = HttpResponse("ok")
            response["Vary"] = "Accept-Encoding"
            return response

        mw2 = SecurityHeadersMiddleware(varying_response)
        resp = mw2(rf.get("/api/sync", HTTP_ORIGIN="https://app.example"))
        assert "Accept-Encoding" in resp["Vary"] and "Origin" in resp["Vary"]

    @override_settings(PUBLIC_BASE_URL="https://example.com")
    def test_middleware_adds_all_headers_and_hsts(self):
        rf = RequestFactory()

        def get_response(request):
            return HttpResponse("ok")

        mw = SecurityHeadersMiddleware(get_response)
        resp = mw(rf.get("/admin/panel"))
        assert resp["Content-Security-Policy"] == CSP
        assert resp["X-Frame-Options"] == "DENY"
        assert resp["X-Content-Type-Options"] == "nosniff"
        assert resp["Referrer-Policy"] == "no-referrer"
        assert resp["Permissions-Policy"] == PERMISSIONS_POLICY
        assert resp["Cache-Control"] == "no-store"
        assert resp["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"
        assert resp["X-Robots-Tag"].startswith("noindex")

    def test_session_auth_middleware(self):
        from apps.accounts import services

        user = services.create_user("mw@example.com", "password12345", "MW")
        token = services.create_session(user)
        rf = RequestFactory()

        def get_response(request):
            user = getattr(request, "user", None)
            if user is None:
                return HttpResponse("none")
            return HttpResponse(str(getattr(user, "email", "") or user.is_authenticated))

        mw = SessionAuthMiddleware(get_response)
        resp = mw(rf.get("/account", HTTP_COOKIE=f"session_token={token}"))
        assert resp.content.decode() == "mw@example.com"
        resp = mw(rf.get("/account"))
        assert resp.content.decode() == "False"
        # A stale/invalid public session cookie must not wipe a Django-admin login.
        req = rf.get("/admin/", HTTP_COOKIE="session_token=invalid-token")
        req.user = user
        resp = mw(req)
        assert resp.content.decode() == "mw@example.com"
