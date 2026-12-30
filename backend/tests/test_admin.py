import io
import json
import re

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from apps.accounts import admin_services, services
from apps.accounts.audit import record_admin_audit
from apps.accounts.models import AdminAudit, Approval, User


def html_value(text, name):
    m = re.search(r'name="' + re.escape(name) + r'" value="([^"]*)"', text)
    assert m, f"no {name} in page"
    return m.group(1)


@pytest.mark.django_db
class TestBootstrapCommand:
    def test_bootstrap_admin_and_second_call(self):
        out = io.StringIO()
        call_command("bootstrap_admin", email="boss@example.com", password="password12345", name="Boss", stdout=out)
        user = User.objects.get(email="boss@example.com")
        assert user.role == "admin"
        assert user.banned is False
        assert Approval.objects.get(user=user).status == "approved"
        assert user.check_password("password12345")
        assert AdminAudit.objects.filter(action="admin.bootstrap", target_id=user.id).exists()
        with pytest.raises(CommandError):
            call_command("bootstrap_admin", email="other@example.com", password="password12345", name="Other")
        with pytest.raises(CommandError):
            call_command("bootstrap_admin", email="x@example.com", password="short", name="X")

    def test_no_old_admin_endpoints(self):
        client = Client()
        for path in ("/admin/panel", "/admin/users", "/admin/oauth-clients", "/admin/csrf"):
            resp = client.get(path)
            assert resp.status_code in (404,), f"{path} -> {resp.status_code}"
            resp = client.post(path, "{}", content_type="application/json")
            assert resp.status_code in (404,), f"POST {path} -> {resp.status_code}"


@pytest.mark.django_db
class TestDjangoAdmin:
    def setup_method(self):
        self.admin = services.create_user("admin@example.com", "password12345", "Admin", "admin", True, None)
        self.user = services.create_user("user@example.com", "password12345", "User")
        self.admin_client = Client()
        self.admin_client.force_login(self.admin)

    def test_admin_requires_staff(self):
        anon = Client()
        resp = anon.get("/admin/")
        assert resp.status_code == 302
        assert "/admin/login/" in resp["Location"]
        user_client = Client()
        user_client.force_login(self.user)
        resp = user_client.get("/admin/")
        assert resp.status_code == 302  # redirected to admin login (no permission)

    def test_sign_in_ssr_admin_gets_admin_access(self):
        client = Client()
        page = client.get("/sign-in?next=/admin/")
        csrf = html_value(page.content.decode(), "csrf")
        csrf_cookie = page.cookies["gymlog_csrf"].value
        resp = client.post(
            "/sign-in",
            {
                "csrf": csrf,
                "next": "/admin/",
                "email": "admin@example.com",
                "password": "password12345",
                "lang": "en",
            },
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_COOKIE=f"gymlog_csrf={csrf_cookie}",
        )
        assert resp.status_code == 302
        resp = client.get("/admin/")
        assert resp.status_code == 200
        assert "Gymlog administration" in resp.content.decode()

    def test_user_changelist_search_and_approval_queue(self):
        pending = services.create_user("pending@example.com", "password12345", "Pending", approved=False)
        resp = self.admin_client.get("/admin/accounts/user/?q=pending")
        assert resp["Content-Security-Policy"]
        assert resp["Cache-Control"] == "no-store"
        resp = self.admin_client.get("/admin/accounts/user/?approval_status=pending")
        assert resp.status_code == 200
        resp = self.admin_client.get("/admin/accounts/user/?q=pending")
        assert resp.status_code == 200
        page = resp.content.decode()
        assert "pending@example.com" in page
        resp = self.admin_client.get("/admin/accounts/user/approval-queue/")
        assert resp.status_code == 200
        assert "pending@example.com" in resp.content.decode()
        # approve via custom POST view
        resp = self.admin_client.post(f"/admin/accounts/user/{pending.id}/approve/")
        assert resp.status_code == 302
        pending.refresh_from_db()
        assert pending.banned is False
        assert Approval.objects.get(user=pending).status == "approved"
        assert AdminAudit.objects.filter(action="user.approve", target_id=pending.id).exists()

    def test_admin_actions_approve_reject_ban_unban_role(self):
        pending = services.create_user("p2@example.com", "password12345", "P2", approved=False)
        user = services.create_user("u2@example.com", "password12345", "U2")
        from apps.accounts.admin import UserAdmin
        from django.contrib import admin as dj_admin

        model_admin = dj_admin.site._registry[User]
        request = self.admin_client.get("/admin/accounts/user/").wsgi_request
        request.user = self.admin
        # approve action
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.http import QueryDict

        def make_request(post=None):
            req = type("R", (), {})()
            req.user = self.admin
            req.POST = QueryDict(post or "", mutable=False)
            req.GET = QueryDict("")
            req.session = {}
            req._messages = FallbackStorage(req)
            req.META = {"REMOTE_ADDR": "127.0.0.1"}
            return req

        req = make_request()
        model_admin.approve_selected(req, User.objects.filter(pk=pending.pk))
        pending.refresh_from_db()
        assert pending.banned is False
        assert Approval.objects.get(user=pending).status == "approved"

        req = make_request("ban_reason=spam")
        model_admin.ban_selected(req, User.objects.filter(pk=user.pk))
        user.refresh_from_db()
        assert user.banned is True
        assert user.ban_reason == "spam"
        req = make_request()
        model_admin.unban_selected(req, User.objects.filter(pk=user.pk))
        user.refresh_from_db()
        assert user.banned is False
        req = make_request()
        model_admin.make_admin_selected(req, User.objects.filter(pk=user.pk))
        user.refresh_from_db()
        assert user.role == "admin"
        req = make_request()
        model_admin.make_user_selected(req, User.objects.filter(pk=user.pk))
        user.refresh_from_db()
        assert user.role == "user"

        # changelist actions endpoint works too
        resp = self.admin_client.post(
            "/admin/accounts/user/",
            {
                "action": "ban_selected",
                "_selected_action": [str(user.pk)],
                "ban_reason": "action spam",
            },
        )
        assert resp.status_code == 302
        user.refresh_from_db()
        assert user.banned is True
        assert user.ban_reason == "action spam"

    def test_admin_self_and_last_admin_protection(self):
        # self ban / self demote via service already; check admin change form validation
        resp = self.admin_client.post(
            f"/admin/accounts/user/{self.admin.pk}/change/",
            {
                "role": "user",
                "email": self.admin.email,
                "name": self.admin.name,
                "banned": "",
                "ban_reason": "",
            },
        )
        assert resp.status_code == 200  # validation error page
        self.admin.refresh_from_db()
        assert self.admin.role == "admin"
        # last admin cannot be banned via action/service
        with pytest.raises(Exception):
            services.admin_update_user(self.admin, self.admin.id, role="user")
        # custom role view fails
        resp = self.admin_client.post(
            f"/admin/accounts/user/{self.admin.pk}/role/", {"role": "user"}
        )
        assert resp.status_code == 302
        self.admin.refresh_from_db()
        assert self.admin.role == "admin"

    def test_admin_permanent_delete_requires_exact_email(self):
        target = services.create_user("target@example.com", "password12345", "Target")
        record_admin_audit(
            actor_user_id=target.id,
            action="registration.pending",
            target_type="user",
            target_id=target.id,
            detail={"email": target.email},
        )
        url = f"/admin/accounts/user/{target.pk}/permanent-delete/"
        resp = self.admin_client.get(url)
        assert resp.status_code == 200
        assert 'name="confirm_email"' in resp.content.decode()
        resp = self.admin_client.post(url, {"confirm_email": "wrong@example.com"})
        assert resp.status_code == 302
        assert User.objects.filter(pk=target.pk).exists()
        resp = self.admin_client.post(url, {"confirm_email": "TARGET@example.com"})
        assert resp.status_code == 302
        assert not User.objects.filter(pk=target.pk).exists()
        assert AdminAudit.objects.filter(action="user.delete", target_id=target.id).exists()
        assert not AdminAudit.objects.filter(detail_json__contains="target@example.com").exists()
        # self delete refused
        resp = self.admin_client.post(
            f"/admin/accounts/user/{self.admin.pk}/permanent-delete/",
            {"confirm_email": self.admin.email},
        )
        assert resp.status_code == 302
        assert User.objects.filter(pk=self.admin.pk).exists()

    def test_admin_default_delete_url_requires_confirmation(self):
        target = services.create_user("target2@example.com", "password12345", "Target2")
        url = f"/admin/accounts/user/{target.pk}/delete/"
        resp = self.admin_client.get(url)
        assert resp.status_code == 200
        assert 'name="confirm_email"' in resp.content.decode()
        resp = self.admin_client.post(url, {"confirm_email": "wrong@example.com"})
        assert resp.status_code == 302
        assert User.objects.filter(pk=target.pk).exists()
        resp = self.admin_client.post(url, {"confirm_email": target.email})
        assert resp.status_code == 302
        assert not User.objects.filter(pk=target.pk).exists()

    def test_admin_login_has_security_headers(self):
        client = Client()
        resp = client.get("/admin/login/")
        assert resp.status_code == 200
        assert resp["Content-Security-Policy"]
        assert resp["Cache-Control"] == "no-store"
        assert resp["X-Content-Type-Options"] == "nosniff"

    def test_admin_audit_read_only(self):
        record_admin_audit(actor_user_id=self.admin.id, action="user.create", target_type="user", target_id=self.user.id, detail={"role": "user"})
        resp = self.admin_client.get("/admin/accounts/adminaudit/")
        assert resp.status_code == 200
        assert "user.create" in resp.content.decode()
        # add/change/delete URLs are blocked
        resp = self.admin_client.get("/admin/accounts/adminaudit/add/")
        assert resp.status_code == 403
        audit_row = AdminAudit.objects.first()
        resp = self.admin_client.get(f"/admin/accounts/adminaudit/{audit_row.pk}/change/")
        assert resp.status_code == 200
        assert 'name="_save"' not in resp.content.decode()
        resp = self.admin_client.post(
            f"/admin/accounts/adminaudit/{audit_row.pk}/change/",
            {"action": "user.create", "target_type": "user", "target_id": "x"},
        )
        assert resp.status_code == 403
        resp = self.admin_client.post(f"/admin/accounts/adminaudit/{audit_row.pk}/delete/", {"post": "yes"})
        assert resp.status_code == 403
        assert AdminAudit.objects.filter(pk=audit_row.pk).exists()

    def test_workout_admin_integration_is_safe_without_models(self):
        # When the training models are not present, helpers return safe empty results.
        if admin_services.find_workout_model() is None:
            assert admin_services.admin_workout_rows({}) == []
            assert admin_services.workouts_counts() == {"workouts": 0, "deleted_workouts": 0}
        else:
            assert isinstance(admin_services.workouts_counts(), dict)

    def test_workout_admin_search_detail_soft_delete_restore(self):
        from django.contrib import admin
        from apps.training.models import Workout

        workout = Workout.objects.create(
            id="33333333-3333-4333-8333-333333333333",
            user_id=self.user.id,
            date="2026-12-02",
            note="panel note",
            created_at=1,
            updated_at=1,
            source="web",
        )
        model_admin = admin.site._registry[Workout]
        resp = self.admin_client.get(f"/admin/training/workout/?q={self.user.email}")
        assert resp.status_code == 200
        assert workout.id in resp.content.decode()
        resp = self.admin_client.get(f"/admin/training/workout/?email={self.user.email}&status=active")
        assert resp.status_code == 200
        assert workout.id in resp.content.decode()
        resp = self.admin_client.get("/admin/training/workout/?status=deleted")
        assert workout.id not in resp.content.decode()
        resp = self.admin_client.get(f"/admin/training/workout/{workout.id}/change/")
        assert resp.status_code == 200
        assert "panel note" in resp.content.decode()
        # soft delete via admin action
        resp = self.admin_client.post(
            "/admin/training/workout/",
            {
                "action": "soft_delete_selected",
                "_selected_action": [workout.id],
            },
        )
        assert resp.status_code == 302
        workout.refresh_from_db()
        assert workout.deleted_at is not None
        assert AdminAudit.objects.filter(action="workout.delete", target_id=workout.id).exists()
        # restore via admin action
        resp = self.admin_client.post(
            "/admin/training/workout/",
            {
                "action": "restore_selected",
                "_selected_action": [workout.id],
            },
        )
        assert resp.status_code == 302
        workout.refresh_from_db()
        assert workout.deleted_at is None
        assert AdminAudit.objects.filter(action="workout.restore", target_id=workout.id).exists()

    def test_admin_add_and_change_user(self):
        resp = self.admin_client.post(
            "/admin/accounts/user/add/",
            {
                "email": "created-admin@example.com",
                "name": "Created",
                "role": "user",
                "password1": "password12345",
                "password2": "password12345",
            },
        )
        assert resp.status_code == 302
        user = User.objects.get(email="created-admin@example.com")
        assert user.role == "user" and user.banned is False and user.check_password("password12345")
        assert AdminAudit.objects.filter(action="user.create", target_id=user.id).exists()
        # change role through the change form
        resp = self.admin_client.post(
            f"/admin/accounts/user/{user.pk}/change/",
            {
                "email": user.email,
                "name": user.name,
                "role": "admin",
                "banned": "",
                "ban_reason": "",
            },
        )
        assert resp.status_code == 302
        user.refresh_from_db()
        assert user.role == "admin"

    def test_delete_user_cleans_training_and_nutrition_and_oauth(self):
        from apps.nutrition.models import FoodItem
        from apps.oauth.models import OAuthAccessToken, OAuthConsent, OAuthRefreshToken
        from apps.training.models import UserProfile, Workout

        target = services.create_user("cleanup@example.com", "password12345", "Cleanup")
        Workout.objects.create(
            id="cleanup-workout",
            user_id=target.id,
            date="2026-12-05",
            created_at=1,
            updated_at=1,
            source="web",
        )
        UserProfile.objects.create(
            user_id=target.id,
            timezone="UTC",
            units="metric",
            experience="beginner",
            mode="maintain",
            days_per_week=3,
            focus_groups=[],
            created_at=1,
            updated_at=1,
        )
        FoodItem.objects.create(
            id="cleanup-food",
            owner=target,
            name="Apple",
            normalized_name="apple",
            default_unit="g",
            created_at=1,
            updated_at=1,
        )
        OAuthRefreshToken.objects.create(
            token="cleanup-refresh", client_id="gymlog-spa", user=target, scopes=[]
        )
        OAuthAccessToken.objects.create(
            id="cleanup-access", token="cleanup-access-token", client_id="gymlog-spa", user=target, scopes=[]
        )
        OAuthConsent.objects.create(client_id="gymlog-spa", user=target, scopes=[])
        services.delete_user_data(target.id, actor_user_id=target.id, action="account.delete")
        assert not User.objects.filter(pk=target.id).exists()
        assert not Workout.objects.filter(user_id=target.id).exists()
        assert not UserProfile.objects.filter(user_id=target.id).exists()
        assert not FoodItem.objects.filter(owner_id=target.id).exists()
        assert not OAuthRefreshToken.objects.filter(user_id=target.id).exists()
        assert not OAuthAccessToken.objects.filter(user_id=target.id).exists()
        assert not OAuthConsent.objects.filter(user_id=target.id).exists()


@pytest.mark.django_db
class TestAdminSecurityHardening:
    def setup_method(self):
        self.admin = services.create_user("sec-admin@example.com", "password12345", "Sec Admin", "admin", True, None)
        self.user = services.create_user("sec-user@example.com", "password12345", "Sec User")
        self.admin_client = Client()
        self.admin_client.force_login(self.admin)

    def test_custom_admin_views_and_actions_require_csrf(self):
        target = services.create_user("csrf-target@example.com", "password12345", "CSRF")
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        role_resp = client.post(
            f"/admin/accounts/user/{target.pk}/role/", {"role": "admin"}
        )
        assert role_resp.status_code == 403
        target.refresh_from_db()
        assert target.role == "user"
        delete_resp = client.post(
            f"/admin/accounts/user/{target.pk}/permanent-delete/",
            {"confirm_email": target.email},
        )
        assert delete_resp.status_code == 403
        assert User.objects.filter(pk=target.pk).exists()
        action_resp = client.post(
            "/admin/accounts/user/",
            {"action": "ban_selected", "_selected_action": [str(target.pk)]},
        )
        assert action_resp.status_code == 403
        target.refresh_from_db()
        assert target.banned is False

    def test_admin_login_rejects_external_next(self):
        client = Client()
        page = client.get("/admin/login/?next=https://evil.example/")
        assert page.status_code == 200
        csrf_token = client.cookies["csrftoken"].value
        resp = client.post(
            "/admin/login/?next=https://evil.example/",
            {
                "username": self.admin.email,
                "password": "password12345",
                "next": "https://evil.example/",
                "csrfmiddlewaretoken": csrf_token,
            },
        )
        assert resp.status_code == 302
        assert "evil.example" not in resp["Location"]

    def test_admin_errors_do_not_leak_exception_details(self, monkeypatch):
        target = services.create_user("leak-target@example.com", "password12345", "Leak")
        url = f"/admin/accounts/user/{target.pk}/permanent-delete/"

        def boom(*args, **kwargs):
            raise RuntimeError("SECRET-BACKEND-DETAIL")

        monkeypatch.setattr(services, "delete_user_data", boom)
        resp = self.admin_client.post(
            url, {"confirm_email": target.email}, follow=True
        )
        body = resp.content.decode()
        assert "SECRET-BACKEND-DETAIL" not in body
        assert "The action could not be completed." in body
        assert User.objects.filter(pk=target.pk).exists()

    def test_admin_can_update_ban_reason_for_banned_user(self):
        target = services.create_user("reason-target@example.com", "password12345", "Reason")
        services.ban_user(self.admin, target.id, "old reason")
        resp = self.admin_client.post(
            f"/admin/accounts/user/{target.pk}/change/",
            {
                "email": target.email,
                "name": target.name,
                "role": "user",
                "banned": "on",
                "ban_reason": "new reason",
            },
        )
        assert resp.status_code == 302
        target.refresh_from_db()
        assert target.banned is True
        assert target.ban_reason == "new reason"
        latest = AdminAudit.objects.filter(
            action="user.ban", target_id=target.id
        ).order_by("-created_at").first()
        assert latest is not None
        assert "new reason" in (latest.detail_json or "")
