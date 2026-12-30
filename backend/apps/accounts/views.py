"""Public SSR pages and JSON auth endpoints (non-OAuth protocol)."""

from __future__ import annotations

import json
import re

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt

from apps.common.http import payload_value

from . import i18n, services
from .audit import record_admin_audit
from .middleware import security_headers_view
from .ratelimit import check as rl_check
from .ratelimit import email_key, ip_key, record_hit as rl_record_hit, reset as rl_reset, user_key
from .security import (
    SESSION_COOKIE,
    clear_session_cookie,
    client_ip,
    constant_time_equal,
    csrf_token,
    csrf_valid,
    current_path,
    format_iso,
    hash_identifier,
    links_for,
    safe_next,
    same_origin,
    sanitize_oauth_query,
    set_locale_cookie,
    set_csrf_cookie,
    set_session_cookie,
    switch_locale_href,
)

PAGE_TITLES = {
    "accounts/home.html": "Gymlog API",
    "accounts/sign_in.html": "Sign in",
    "accounts/register.html": "Create account",
    "accounts/register_success.html": "Registration submitted",
    "accounts/account.html": "Account",
    "accounts/message.html": "Gymlog",
}

EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)




def json_response(data, status: int = 200, headers: dict[str, str] | None = None) -> JsonResponse:
    response = JsonResponse(
        data,
        status=status,
        safe=False,
        json_dumps_params={"ensure_ascii": False, "separators": (",", ":")},
    )
    for key, value in (headers or {}).items():
        response[key] = value
    return response


def json_error(
    status: int,
    code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JsonResponse:
    return json_response(
        {"ok": False, "error": {"code": code, "message": message}},
        status=status,
        headers=headers,
    )


APPROVAL_KEYS = {
    "pending": "account.approval.pending",
    "approved": "account.approval.approved",
    "rejected": "account.approval.rejected",
    "banned": "account.approval.banned",
    "admin": "account.approval.approved",
}
STATUS_KEYS = {
    "pending": "admin.users.status.pending",
    "approved": "admin.users.status.approved",
    "rejected": "admin.users.status.rejected",
    "banned": "admin.users.status.banned",
    "admin": "admin.users.status.admin",
}


def truncate_runes(value: str | None, limit: int) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[:limit]


def base_url() -> str:
    return str(getattr(settings, "PUBLIC_BASE_URL", "http://localhost:8000") or "http://localhost:8000").rstrip("/")


def app_home() -> str:
    value = str(getattr(settings, "APP_HOME_URL", "") or "").strip()
    if value:
        return value
    return str(getattr(settings, "APP_ORIGIN", "") or "").strip()


def _secret() -> str:
    return str(
        getattr(settings, "BETTER_AUTH_SECRET", "")
        or getattr(settings, "SECRET_KEY", "")
    )


def _redirect(location: str) -> HttpResponse:
    response = HttpResponse(status=302)
    response["Location"] = location
    return response


def _method_not_allowed() -> HttpResponse:
    return json_error(405, "NOT_FOUND", "Method Not Allowed")


def _console_nav(locale: str, current: str, is_admin: bool) -> list[dict]:
    path = (current or "").split("?", 1)[0]
    if is_admin:
        items = [
            ("/admin/", "admin.nav.dashboard", True),
            ("/admin/accounts/user/", "admin.nav.users", False),
            ("/admin/accounts/adminaudit/", "admin.nav.audit", False),
            ("/account", "admin.nav.account", True),
        ]
        out = []
        for href, key, exact in items:
            if exact:
                cur = path == href or (href == "/admin/" and path == "/admin")
            else:
                cur = path == href or path.startswith(href)
            out.append({"href": href, "label": i18n.T(locale, key), "current": cur})
        try:
            from .admin_services import find_workout_model

            workout_model = find_workout_model()
        except Exception:
            workout_model = None
        if workout_model is not None:
            href = f"/admin/{workout_model._meta.app_label}/{workout_model._meta.model_name}/"
            out.insert(2, {"href": href, "label": i18n.T(locale, "admin.nav.workouts"), "current": path.startswith(href)})
        return out
    out = [{"href": "/account", "label": i18n.T(locale, "account.nav.account"), "current": path == "/account"}]
    home = app_home()
    if home:
        out.append({"href": home, "label": i18n.T(locale, "common.openApp"), "current": False})
    return out


def render_page(
    request,
    template: str,
    context: dict | None = None,
    *,
    status: int = 200,
    locale: str | None = None,
    noindex: bool = False,
    headers: dict[str, str] | None = None,
) -> HttpResponse:
    if locale is None:
        locale = i18n.request_locale(request, "")
    if context is None:
        context = {}
    token = csrf_token()
    values = {
        "locale": locale,
        "csrf": token,
        "current_path": current_path(request),
        "home_url": app_home(),
        "noindex": noindex,
        "title": PAGE_TITLES.get(template, "Gymlog"),
        "locale_hrefs": {},
    }
    values.update(context)
    if template == "accounts/message.html":
        values["title"] = values.get("page_title") or "Gymlog"
    response = render(request, template, values, status=status)
    set_csrf_cookie(response, token)
    set_locale_cookie(response, locale)
    if noindex:
        response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    if headers:
        for key, value in headers.items():
            response[key] = value
    return response


def render_message(request, locale: str, title: str, message: str, status: int, noindex: bool = False) -> HttpResponse:
    return render_page(
        request,
        "accounts/message.html",
        {"page_title": title, "message": message},
        status=status,
        locale=locale,
        noindex=noindex,
    )


def _render_sign_in(
    request,
    locale: str,
    *,
    oauth_query: str = "",
    next_path: str = "",
    error: str = "",
    deleted: bool = False,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> HttpResponse:
    register_href, sign_in_href = links_for(locale, oauth_query, next_path)
    return render_page(
        request,
        "accounts/sign_in.html",
        {
            "oauth_query": oauth_query,
            "next_path": next_path,
            "deleted": deleted,
            "error": error,
            "register_href": register_href,
            "sign_in_href": sign_in_href,
        },
        status=status,
        locale=locale,
        noindex=False,
        headers=headers,
    )


def _render_register(
    request,
    locale: str,
    *,
    oauth_query: str = "",
    next_path: str = "",
    email: str = "",
    name: str = "",
    error: str = "",
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> HttpResponse:
    register_href, sign_in_href = links_for(locale, oauth_query, next_path)
    return render_page(
        request,
        "accounts/register.html",
        {
            "oauth_query": oauth_query,
            "next_path": next_path,
            "form_email": email,
            "form_name": name,
            "error": error,
            "register_href": register_href,
            "sign_in_href": sign_in_href,
        },
        status=status,
        locale=locale,
        noindex=False,
        headers=headers,
    )


def _render_register_success(
    request,
    locale: str,
    oauth_query: str,
    next_path: str,
) -> HttpResponse:
    _register_href, sign_in_href = links_for(locale, oauth_query, next_path)
    return render_page(
        request,
        "accounts/register_success.html",
        {"oauth_query": oauth_query, "next_path": next_path, "sign_in_href": sign_in_href},
        status=200,
        locale=locale,
        noindex=False,
    )


def _rate_page(
    request,
    locale: str,
    mode: str,
    retry_after: int,
    oauth_query: str,
    next_path: str,
) -> HttpResponse:
    message = i18n.T(locale, "security.rateLimited", {"seconds": retry_after})
    headers = {"Retry-After": str(int(retry_after))}
    if mode == "register":
        return _render_register(
            request,
            locale,
            oauth_query=oauth_query,
            next_path=next_path,
            error=message,
            status=429,
            headers=headers,
        )
    return _render_sign_in(
        request,
        locale,
        oauth_query=oauth_query,
        next_path=next_path,
        error=message,
        status=429,
        headers=headers,
    )


def _account_profile(user) -> dict:
    approval = services.approval_status(user.id)
    state = services.user_state(user.role, user.banned, user.ban_reason, approval)
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role or "user",
        "banned": bool(user.banned),
        "created_at": user.created_at,
        "state": state,
    }


def _render_account(
    request,
    user,
    locale: str,
    *,
    error: str = "",
    page_notice: str = "",
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> HttpResponse:
    profile = _account_profile(user)
    state = profile["state"]
    active_admins = services.count_active_admins()
    last_admin = services.is_admin_role(user.role) and not user.banned and active_admins <= 1
    tone = "approved" if state == "admin" else state
    status_key = STATUS_KEYS.get(state) or "admin.users.status.approved"
    approval_key = APPROVAL_KEYS.get(state) or "account.approval.approved"
    context = {
        "email": profile["email"],
        "nav": _console_nav(locale, request.path, services.is_admin_role(user.role)),
        "nav_label": i18n.T(locale, "account.title"),
        "footer": "Gymlog · " + i18n.T(locale, "account.title"),
        "profile": profile,
        "last_admin": last_admin,
        "status_label": i18n.T(locale, status_key),
        "status_tone": tone,
        "approval_label": i18n.T(locale, approval_key),
        "approval_tone": tone,
        "error": error,
        "page_notice": page_notice,
    }
    return render_page(
        request,
        "accounts/account.html",
        context,
        status=status,
        locale=locale,
        noindex=True,
        headers=headers,
    )


def _maybe_django_login(request, user) -> None:
    if not getattr(user, "is_staff", False):
        return
    try:
        from django.contrib.auth import login

        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    except Exception:
        pass


def _maybe_django_logout(request) -> None:
    try:
        from django.contrib.auth import logout

        if request.session.get("_auth_user_id"):
            logout(request)
    except Exception:
        pass


def _maybe_django_relogin(request, user) -> None:
    if not getattr(user, "is_staff", False):
        return
    try:
        from django.contrib.auth import login, logout

        logout(request)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    except Exception:
        pass


def _optional_user(request):
    raw = request.COOKIES.get(SESSION_COOKIE, "")
    session, user = services.get_session_user(raw)
    if session is None or user is None:
        return None, None
    if not services.user_may_sign_in(user):
        return None, None
    return session, user


# ----- Public SSR pages -----

@csrf_exempt
@security_headers_view
def home_page(request):
    if request.method != "GET":
        return _method_not_allowed()
    locale = i18n.request_locale(request, "")
    return render_page(request, "accounts/home.html", {}, locale=locale, noindex=False)


@csrf_exempt
@security_headers_view
def sign_in_page(request):
    if request.method not in ("GET", "POST"):
        return _method_not_allowed()
    if request.method == "POST":
        return _sign_in_submit(request)
    locale = i18n.request_locale(request, "")
    raw_oauth_query = request.GET.get("oauth_query") or request.META.get("QUERY_STRING", "")
    oauth_query = truncate_runes(sanitize_oauth_query(raw_oauth_query), 10000)
    next_path = safe_next(request.GET.get("next"), "")
    if oauth_query == "" and next_path == "":
        _session, user = _optional_user(request)
        if user is not None and services.user_may_sign_in(user):
            return _redirect("/account")
    return _render_sign_in(
        request,
        locale,
        oauth_query=oauth_query,
        next_path=next_path,
        deleted=request.GET.get("deleted") == "1",
    )


def _sign_in_submit(request):
    form = request.POST
    locale = i18n.request_locale(request, form.get("lang", ""))
    oauth_query = truncate_runes(sanitize_oauth_query(form.get("oauth_query", "")), 10000)
    next_path = safe_next(form.get("next"), "")
    if not same_origin(request):
        return render_message(
            request,
            locale,
            i18n.T(locale, "security.forbiddenTitle"),
            i18n.T(locale, "security.forbiddenMessage"),
            403,
            noindex=False,
        )
    if not csrf_valid(request, form.get("csrf")):
        return _render_sign_in(
            request,
            locale,
            oauth_query=oauth_query,
            next_path=next_path,
            error=i18n.T(locale, "signIn.formExpired"),
            status=400,
        )
    email = services.normalize_email(form.get("email", ""))
    password = form.get("password", "")
    keys = [ip_key("login", client_ip(request))]
    if email:
        keys.append(email_key("login", hash_identifier(_secret(), email)))
    limited = rl_check(keys, 0)
    if limited.blocked:
        return _rate_page(request, locale, "signIn", limited.retry_after, oauth_query, next_path)
    user, stored, _approval = services.get_login_record(email)
    valid, needs_rehash = services.verify_password(password, stored)
    available = False
    if user is not None and valid:
        available = services.user_may_sign_in(user)
    if user is None or not valid or not available:
        rl_record_hit(keys, 0)
        blocked = rl_check(keys, 0)
        if blocked.blocked:
            return _rate_page(request, locale, "signIn", blocked.retry_after, oauth_query, next_path)
        return _render_sign_in(
            request,
            locale,
            oauth_query=oauth_query,
            next_path=next_path,
            error=i18n.T(locale, "signIn.invalidCredentials"),
            status=401,
        )
    if needs_rehash:
        services.update_password_hash(user, password)
    services.delete_session(request.COOKIES.get(SESSION_COOKIE))
    token = services.create_session(user, client_ip(request), request.headers.get("User-Agent", ""))
    rl_reset(keys)
    if oauth_query:
        location = base_url() + "/api/auth/oauth2/authorize?" + oauth_query
    elif next_path:
        location = next_path
    else:
        location = "/account"
    _maybe_django_login(request, user)
    response = _redirect(location)
    set_session_cookie(response, token)
    return response


@csrf_exempt
@security_headers_view
def register_page(request):
    if request.method not in ("GET", "POST"):
        return _method_not_allowed()
    if request.method == "POST":
        return _register_submit(request)
    locale = i18n.request_locale(request, "")
    oauth_query = truncate_runes(
        sanitize_oauth_query(request.GET.get("oauth_query", "")), 10000
    )
    next_path = safe_next(request.GET.get("next"), "")
    return _render_register(request, locale, oauth_query=oauth_query, next_path=next_path)


def _valid_email(email: str) -> bool:
    if not email or len(email.encode("utf-8")) > 254:
        return False
    if any(ch in email for ch in " \t\r\n"):
        return False
    if ".." in email:
        return False
    return bool(EMAIL_RE.match(email))


def _register_submit(request):
    form = request.POST
    locale = i18n.request_locale(request, form.get("lang", ""))
    oauth_query = truncate_runes(sanitize_oauth_query(form.get("oauth_query", "")), 10000)
    next_path = safe_next(form.get("next"), "")
    if not same_origin(request):
        return render_message(
            request,
            locale,
            i18n.T(locale, "security.forbiddenTitle"),
            i18n.T(locale, "security.forbiddenMessage"),
            403,
            noindex=False,
        )
    if not csrf_valid(request, form.get("csrf")):
        return _render_register(
            request,
            locale,
            oauth_query=oauth_query,
            next_path=next_path,
            error=i18n.T(locale, "register.formExpired"),
            status=400,
        )
    keys = [ip_key("register", client_ip(request))]
    limited = rl_check(keys, 0)
    if limited.blocked:
        return _rate_page(request, locale, "register", limited.retry_after, oauth_query, next_path)
    rl_record_hit(keys, 0)
    name = form.get("name", "").strip()
    email = services.normalize_email(form.get("email", ""))
    password = form.get("password", "")
    confirmation = form.get("password_confirm", "")
    website = form.get("website", "")
    error_msg = ""
    if website:
        error_msg = ""
    elif not name or len(name) > 100:
        error_msg = i18n.T(locale, "register.nameRequired")
    elif not _valid_email(email):
        error_msg = i18n.T(locale, "register.invalidEmail")
    if error_msg == "" and website == "":
        if len(password) < 8:
            error_msg = i18n.T(locale, "register.passwordTooShort")
        elif len(password) > 200:
            error_msg = i18n.T(locale, "register.passwordTooLong")
        elif password != confirmation:
            error_msg = i18n.T(locale, "register.passwordMismatch")
    if error_msg:
        return _render_register(
            request,
            locale,
            oauth_query=oauth_query,
            next_path=next_path,
            email=email,
            name=name,
            error=error_msg,
            status=400,
        )
    if website:
        return _render_register_success(request, locale, oauth_query, next_path)
    try:
        with transaction.atomic():
            user = services.create_user(email, password, name, "user", False, None)
            record_admin_audit(
                actor_user_id=None,
                action="registration.pending",
                target_type="user",
                target_id=user.id,
                detail={"email": email},
                ip_address=client_ip(request),
            )
    except services.UserAlreadyExists:
        return _render_register_success(request, locale, oauth_query, next_path)
    except Exception:
        return _render_register(
            request,
            locale,
            oauth_query=oauth_query,
            next_path=next_path,
            email=email,
            name=name,
            error=i18n.T(locale, "register.unavailable"),
            status=500,
        )
    return _render_register_success(request, locale, oauth_query, next_path)


@csrf_exempt
@security_headers_view
def sign_out_page(request):
    if request.method != "POST":
        return _method_not_allowed()
    form = request.POST
    locale = i18n.request_locale(request, form.get("lang", ""))
    if not same_origin(request):
        return render_message(
            request,
            locale,
            i18n.T(locale, "security.forbiddenTitle"),
            i18n.T(locale, "security.forbiddenMessage"),
            403,
            noindex=False,
        )
    if not csrf_valid(request, form.get("csrf")):
        return render_message(
            request,
            locale,
            i18n.T(locale, "security.forbiddenTitle"),
            i18n.T(locale, "consent.csrfFailed"),
            400,
            noindex=False,
        )
    raw = request.COOKIES.get(SESSION_COOKIE, "")
    services.delete_session(raw)
    _maybe_django_logout(request)
    response = _redirect("/sign-in?lang=" + locale)
    clear_session_cookie(response)
    return response


@csrf_exempt
@security_headers_view
def account_page(request):
    if request.method != "GET":
        return _method_not_allowed()
    locale = i18n.request_locale(request, "")
    _session, user = _optional_user(request)
    if user is None:
        return _redirect("/sign-in?next=%2Faccount&lang=" + locale)
    page_notice = ""
    if request.GET.get("notice") == "passwordChanged":
        page_notice = i18n.T(locale, "account.passwordChanged")
    return _render_account(request, user, locale, page_notice=page_notice)


@csrf_exempt
@security_headers_view
def account_password_page(request):
    if request.method != "POST":
        return _method_not_allowed()
    form = request.POST
    locale = i18n.request_locale(request, form.get("lang", ""))
    session, user = _optional_user(request)
    if session is None or user is None:
        return _redirect("/sign-in?next=%2Faccount&lang=" + locale)
    if not same_origin(request):
        return render_message(
            request,
            locale,
            i18n.T(locale, "security.forbiddenTitle"),
            i18n.T(locale, "security.forbiddenMessage"),
            403,
            noindex=True,
        )
    if not csrf_valid(request, form.get("csrf")):
        return render_message(
            request,
            locale,
            i18n.T(locale, "security.forbiddenTitle"),
            i18n.T(locale, "consent.csrfFailed"),
            400,
            noindex=True,
        )
    current = form.get("current_password") or form.get("password") or ""
    new_password = form.get("new_password") or ""
    confirmation = form.get("new_password_confirm") or form.get("confirm_password") or ""
    if not current or not new_password:
        return _render_account(
            request, user, locale, error=i18n.T(locale, "account.passwordError"), status=400
        )
    if len(new_password) < 8:
        return _render_account(
            request, user, locale, error=i18n.T(locale, "register.passwordTooShort"), status=400
        )
    if len(new_password) > 200:
        return _render_account(
            request, user, locale, error=i18n.T(locale, "register.passwordTooLong"), status=400
        )
    if new_password != confirmation:
        return _render_account(
            request, user, locale, error=i18n.T(locale, "register.passwordMismatch"), status=400
        )
    keys = [
        ip_key("password", client_ip(request)),
        user_key("password", hash_identifier(_secret(), user.id)),
    ]
    limited = rl_check(keys, 0)
    if limited.blocked:
        return _render_account(
            request,
            user,
            locale,
            error=i18n.T(locale, "security.rateLimited", {"seconds": limited.retry_after}),
            status=429,
            headers={"Retry-After": str(limited.retry_after)},
        )
    valid, _needs = services.verify_password(current, user.password or None)
    if not valid:
        rl_record_hit(keys, 0)
        blocked = rl_check(keys, 0)
        if blocked.blocked:
            return _render_account(
                request,
                user,
                locale,
                error=i18n.T(locale, "security.rateLimited", {"seconds": blocked.retry_after}),
                status=429,
                headers={"Retry-After": str(blocked.retry_after)},
            )
        return _render_account(
            request, user, locale, error=i18n.T(locale, "account.passwordError"), status=400
        )
    ip = client_ip(request)
    user_agent = request.headers.get("User-Agent", "")
    with transaction.atomic():
        services.update_password_hash(user, new_password)
        services.delete_user_sessions_except(user.id, session.id)
        services.revoke_user_oauth_grants(user.id)
        services.delete_session_by_id(session.id)
        token = services.create_session(user, ip, user_agent)
        record_admin_audit(
            actor_user_id=user.id,
            action="account.password_change",
            target_type="user",
            target_id=user.id,
            detail=None,
            ip_address=ip,
        )
        rl_reset(keys)
    _maybe_django_relogin(request, user)
    response = _redirect("/account?lang=" + locale + "&notice=passwordChanged")
    set_session_cookie(response, token)
    return response


@csrf_exempt
@security_headers_view
def account_delete_page(request):
    if request.method != "POST":
        return _method_not_allowed()
    form = request.POST
    locale = i18n.request_locale(request, form.get("lang", ""))
    session, user = _optional_user(request)
    if session is None or user is None:
        return _redirect("/sign-in?next=%2Faccount&lang=" + locale)
    if not same_origin(request):
        return render_message(
            request,
            locale,
            i18n.T(locale, "security.forbiddenTitle"),
            i18n.T(locale, "security.forbiddenMessage"),
            403,
            noindex=True,
        )
    if not csrf_valid(request, form.get("csrf")):
        return render_message(
            request,
            locale,
            i18n.T(locale, "security.forbiddenTitle"),
            i18n.T(locale, "consent.csrfFailed"),
            400,
            noindex=True,
        )
    keys = [
        ip_key("account-delete", client_ip(request)),
        user_key("account-delete", hash_identifier(_secret(), user.id)),
    ]
    limited = rl_check(keys, 0)
    if limited.blocked:
        return _render_account(
            request,
            user,
            locale,
            error=i18n.T(locale, "security.rateLimited", {"seconds": limited.retry_after}),
            status=429,
            headers={"Retry-After": str(limited.retry_after)},
        )
    password = form.get("current_password") or form.get("password") or ""
    email = services.normalize_email(form.get("confirm_email") or form.get("email") or "")
    valid, _needs = services.verify_password(password, user.password or None)
    email_valid = bool(email) and constant_time_equal(services.normalize_email(user.email), email)
    if not valid or not email_valid:
        rl_record_hit(keys, 0)
        blocked = rl_check(keys, 0)
        if blocked.blocked:
            return _render_account(
                request,
                user,
                locale,
                error=i18n.T(locale, "security.rateLimited", {"seconds": blocked.retry_after}),
                status=429,
                headers={"Retry-After": str(blocked.retry_after)},
            )
        return _render_account(
            request, user, locale, error=i18n.T(locale, "account.delete.error"), status=400
        )
    active_admins = services.count_active_admins()
    last_admin = services.is_admin_role(user.role) and not user.banned and active_admins <= 1
    if last_admin and not form.get("confirm_last_admin"):
        return _render_account(
            request,
            user,
            locale,
            error=i18n.T(locale, "account.delete.lastAdminRequired"),
            status=400,
        )
    try:
        with transaction.atomic():
            services.delete_user_data(
                user.id,
                actor_user_id=user.id,
                action="account.delete",
                ip_address=client_ip(request),
            )
            rl_reset(keys)
    except Exception:
        return _render_account(
            request, user, locale, error=i18n.T(locale, "account.delete.error"), status=500
        )
    _maybe_django_logout(request)
    response = _redirect("/sign-in?deleted=1&lang=" + locale)
    clear_session_cookie(response)
    return response


# ----- JSON auth endpoints (non-OAuth protocol) -----

def _parse_json_object(request):
    try:
        length = int(request.headers.get("Content-Length") or 0)
    except (TypeError, ValueError):
        length = 0
    if length > 16 * 1024 * 1024:
        return None, json_error(400, "INVALID_INPUT", "Invalid JSON.")
    try:
        raw = request.body
        if len(raw) > 16 * 1024 * 1024:
            return None, json_error(400, "INVALID_INPUT", "Invalid JSON.")
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, json_error(400, "INVALID_INPUT", "Invalid JSON.")
    if not isinstance(value, dict):
        return None, json_error(400, "INVALID_INPUT", "Invalid JSON.")
    return value, None


@csrf_exempt
@security_headers_view
def api_get_session(request):
    if request.method != "GET":
        return _method_not_allowed()
    session, user = _optional_user(request)
    if session is None or user is None:
        return HttpResponse("null", content_type="application/json", status=200)
    return json_response(
        {
            "session": {
                "id": session.id,
                "expiresAt": format_iso(session.expires_at),
                "userId": user.id,
            },
            "user": {
                "id": user.id,
                "email": user.email,
                "name": user.name,
                "role": user.role or "user",
            },
        },
        status=200,
    )


@csrf_exempt
@security_headers_view
def api_sign_up_email(request):
    if request.method != "POST":
        return _method_not_allowed()
    return json_error(403, "SIGN_UP_DISABLED", "Public sign-up is disabled.")


@csrf_exempt
@security_headers_view
def api_oauth2_register(request):
    if request.method != "POST":
        return _method_not_allowed()
    return json_error(403, "REGISTRATION_DISABLED", "Dynamic client registration is disabled.")


@csrf_exempt
@security_headers_view
def api_sign_in_email(request):
    if request.method != "POST":
        return _method_not_allowed()
    if not same_origin(request):
        return json_error(403, "FORBIDDEN", "The request did not come from this application.")
    content_type = (request.headers.get("Content-Type") or "").lower()
    if "application/json" in content_type:
        payload, error = _parse_json_object(request)
        if error is not None:
            return error
    else:
        form = request.POST
        payload = {}
        for key in form.keys():
            values = form.getlist(key)
            if values:
                payload[key] = values[0]
    email = services.normalize_email(payload_value(payload, "email"))
    password = payload_value(payload, "password")
    keys = [ip_key("login", client_ip(request))]
    if email:
        keys.append(email_key("login", hash_identifier(_secret(), email)))
    limited = rl_check(keys, 0)
    if limited.blocked:
        response = json_error(
            429,
            "RATE_LIMITED",
            "Too many attempts. Please try again later.",
        )
        response["Retry-After"] = str(limited.retry_after)
        return response
    user, stored, approval = services.get_login_record(email)
    valid, needs_rehash = services.verify_password(password, stored)
    available = False
    if user is not None and not user.banned and approval in ("", "approved"):
        available = True
    if user is None or not valid or not available:
        rl_record_hit(keys, 0)
        return json_error(401, "INVALID_CREDENTIALS", "Invalid email or password.")
    if needs_rehash:
        services.update_password_hash(user, password)
    services.delete_session(request.COOKIES.get(SESSION_COOKIE))
    token = services.create_session(user, client_ip(request), request.headers.get("User-Agent", ""))
    rl_reset(keys)
    _maybe_django_login(request, user)
    response = json_response(
        {
            "token": token,
            "user": {
                "id": user.id,
                "email": user.email,
                "name": user.name,
                "role": user.role or "user",
            },
        },
        status=200,
    )
    set_session_cookie(response, token)
    return response


@csrf_exempt
@security_headers_view
def api_sign_out(request):
    if request.method != "POST":
        return _method_not_allowed()
    if not same_origin(request):
        return json_error(403, "FORBIDDEN", "The request did not come from this application.")
    raw = request.COOKIES.get(SESSION_COOKIE, "")
    services.delete_session(raw)
    _maybe_django_logout(request)
    response = json_response({"ok": True}, status=200)
    clear_session_cookie(response)
    return response


@csrf_exempt
@security_headers_view
def api_change_password(request):
    if request.method != "POST":
        return _method_not_allowed()
    if not same_origin(request):
        return json_error(403, "FORBIDDEN", "The request did not come from this application.")
    session, user = _optional_user(request)
    if session is None or user is None:
        return json_error(401, "UNAUTHORIZED", "A session is required.")
    payload, error = _parse_json_object(request)
    if error is not None:
        return error
    ip = client_ip(request)
    keys = [
        ip_key("password", ip),
        user_key("password", hash_identifier(_secret(), user.id)),
    ]
    limited = rl_check(keys, 0)
    if limited.blocked:
        response = json_error(429, "RATE_LIMITED", "Too many attempts. Please try again later.")
        response["Retry-After"] = str(limited.retry_after)
        return response
    current = payload_value(payload, "currentPassword") or payload_value(payload, "current_password")
    new_password = payload_value(payload, "newPassword") or payload_value(payload, "new_password")
    valid, _needs = services.verify_password(current, user.password or None)
    if not valid:
        rl_record_hit(keys, 0)
        blocked = rl_check(keys, 0)
        if blocked.blocked:
            response = json_error(429, "RATE_LIMITED", "Too many attempts. Please try again later.")
            response["Retry-After"] = str(blocked.retry_after)
            return response
        return json_error(400, "INVALID_INPUT", "Could not change the password.")
    if len(new_password) < 8 or len(new_password) > 200:
        return json_error(
            400, "INVALID_INPUT", "The password must be between 8 and 200 characters."
        )
    user_agent = request.headers.get("User-Agent", "")
    with transaction.atomic():
        services.update_password_hash(user, new_password)
        services.delete_user_sessions_except(user.id, session.id)
        services.revoke_user_oauth_grants(user.id)
        services.delete_session_by_id(session.id)
        token = services.create_session(user, ip, user_agent)
        record_admin_audit(
            actor_user_id=user.id,
            action="account.password_change",
            target_type="user",
            target_id=user.id,
            detail=None,
            ip_address=ip,
        )
        rl_reset(keys)
    _maybe_django_relogin(request, user)
    response = json_response({"ok": True}, status=200)
    set_session_cookie(response, token)
    return response


@csrf_exempt
@security_headers_view
def legacy_admin_not_found(request):
    return json_error(404, "NOT_FOUND", "Route not found.")
