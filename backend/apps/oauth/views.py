from __future__ import annotations

import base64
import re
from urllib.parse import quote_plus, unquote_plus, urlsplit

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.template.loader import render_to_string
from django.views.decorators.csrf import csrf_exempt

from apps.accounts.security import same_origin as accounts_same_origin
from apps.common.errors import AuthError, HTTPError, ToolError

import json as _json

from . import services
from .cimd import is_transient_cimd_error  # re-export for convenience
from .redirects import redirect_uri_allowed_for_client
from .utils import (
    coerce_string_list,
    constant_time_equal,
    encode_pairs,
    new_token,
    parse_query_pairs,
    query_without_sig_preserve,
    truthy_accept,
    verify_signed_oauth_query,
    with_signed_query,
)

CSRF_COOKIE = "gymlog_csrf"
LOCALE_COOKIE = "gymlog_locale"
CSRF_MAX_AGE = 60 * 10
LOCALE_MAX_AGE = 60 * 60 * 24 * 365

def json_response(data, status: int = 200, headers: dict[str, str] | None = None) -> JsonResponse:
    response = JsonResponse(
        data, status=status, safe=False, json_dumps_params={"ensure_ascii": False}
    )
    for key, value in (headers or {}).items():
        response[key] = value
    return response


def json_error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JsonResponse:
    return json_response(
        {"ok": False, "error": {"code": code, "message": message}},
        status=status,
        headers=headers,
    )


def oauth_error(error_code: str, description: str, status: int = 400) -> JsonResponse:
    return json_response(
        {"error": error_code, "error_description": description},
        status=status,
        headers={"Cache-Control": "no-store"},
    )


def payload_value(payload: dict, key: str, default: str = "") -> str:
    value = payload.get(key, default)
    if value is None:
        return default
    return value if isinstance(value, str) else str(value)


def parse_json_object(request) -> dict:
    raw = request.body
    try:
        value = _json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, _json.JSONDecodeError) as exc:
        raise HTTPError(400, "INVALID_INPUT", "Invalid JSON.") from exc
    if not isinstance(value, dict):
        raise HTTPError(400, "INVALID_INPUT", "Invalid JSON body.")
    return value


STRINGS = {
    "en": {
        "consent.title": "Consent",
        "consent.heading": "Allow access?",
        "consent.request": "{client} is requesting access to your workout diary.",
        "consent.user": "User: {email}",
        "consent.clientId": "Client ID: {id}",
        "consent.redirectHost": "Redirect host: {host}",
        "consent.allow": "Allow",
        "consent.deny": "Deny",
        "consent.language": "Language",
        "consent.invalidLinkTitle": "Invalid link",
        "consent.invalidLinkMessage": "The consent link expired. Start sign-in again.",
        "consent.expiredTitle": "Session expired",
        "consent.csrfFailed": "CSRF check failed. Open the consent page again.",
        "consent.failedTitle": "Could not process consent",
        "consent.failedMessage": "Try starting sign-in again.",
        "security.forbiddenTitle": "Request rejected",
        "security.forbiddenMessage": "The request did not come from this application.",
        "client.invalidTitle": "Invalid client",
        "client.invalidMessage": "The OAuth client is unknown or disabled.",
        "redirect.invalidTitle": "Invalid redirect URI",
        "redirect.invalidMessage": "The requested redirect URI is not registered for this client.",
        "scope.gymlog:read": "Read workouts and exercises",
        "scope.gymlog:write": "Write workouts and exercises",
        "scope.openid": "Basic profile (OpenID)",
        "scope.profile": "Profile",
        "scope.email": "Email",
        "scope.offline_access": "Access without signing in again (refresh token)",
    },
    "ru": {
        "consent.title": "Согласие",
        "consent.heading": "Разрешить доступ?",
        "consent.request": "{client} запрашивает доступ к вашему дневнику тренировок.",
        "consent.user": "Пользователь: {email}",
        "consent.clientId": "Client ID: {id}",
        "consent.redirectHost": "Домен возврата: {host}",
        "consent.allow": "Разрешить",
        "consent.deny": "Запретить",
        "consent.language": "Язык",
        "consent.invalidLinkTitle": "Ссылка недействительна",
        "consent.invalidLinkMessage": "Ссылка согласия истекла. Начните вход заново.",
        "consent.expiredTitle": "Сессия истекла",
        "consent.csrfFailed": "CSRF-проверка не пройдена. Откройте страницу согласия заново.",
        "consent.failedTitle": "Не удалось обработать согласие",
        "consent.failedMessage": "Попробуйте начать вход заново.",
        "security.forbiddenTitle": "Запрос отклонён",
        "security.forbiddenMessage": "Запрос пришёл не из этого приложения.",
        "client.invalidTitle": "Неверный клиент",
        "client.invalidMessage": "OAuth-клиент не найден или отключён.",
        "redirect.invalidTitle": "Неверный redirect URI",
        "redirect.invalidMessage": "Запрошенный redirect URI не зарегистрирован для этого клиента.",
        "scope.gymlog:read": "Чтение тренировок и упражнений",
        "scope.gymlog:write": "Запись тренировок и упражнений",
        "scope.openid": "Базовый профиль (OpenID)",
        "scope.profile": "Профиль",
        "scope.email": "Email",
        "scope.offline_access": "Доступ без повторного входа (refresh token)",
    },
}


def _t(locale: str, key: str, **params) -> str:
    table = STRINGS.get(locale) or STRINGS["en"]
    value = table.get(key) or STRINGS["en"].get(key, key)
    for name, replacement in params.items():
        value = value.replace("{" + name + "}", str(replacement))
    return value


def _normalize_locale(value: str) -> str:
    if not value:
        return ""
    base = value.strip().lower()
    base = re.split(r"[-_]", base, maxsplit=1)[0]
    if base in ("en", "ru"):
        return base
    return ""


def _detect_locale(header: str) -> str:
    if not header:
        return "en"
    entries = []
    for index, part in enumerate(header.split(",")):
        pieces = part.strip().split(";")
        tag = pieces[0].strip() if pieces else ""
        quality = 1.0
        for param in pieces[1:]:
            name, _, raw = param.strip().partition("=")
            if name.strip().lower() == "q":
                try:
                    quality = float(raw.strip())
                except ValueError:
                    quality = 0.0
        if tag and quality > 0:
            entries.append((quality, index, tag))
    entries.sort(key=lambda item: (-item[0], item[1]))
    for _, _, tag in entries:
        loc = _normalize_locale(tag)
        if loc:
            return loc
    return "en"


def request_locale(request, explicit: str = "") -> str:
    explicit = explicit or request.GET.get("lang", "")
    loc = _normalize_locale(explicit)
    if loc:
        return loc
    loc = _normalize_locale(request.COOKIES.get(LOCALE_COOKIE, ""))
    if loc:
        return loc
    return _detect_locale(request.headers.get("Accept-Language", ""))


def _secure_cookies() -> bool:
    return services.base_url().startswith("https://")


def _locale_cookie(response: HttpResponse, locale: str) -> None:
    response.set_cookie(
        LOCALE_COOKIE,
        locale,
        max_age=LOCALE_MAX_AGE,
        path="/",
        httponly=True,
        samesite="Lax",
        secure=_secure_cookies(),
    )


def _current_user(request):
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return user
    # Compatibility with the accounts app's opaque session cookie when its
    # SessionAuthMiddleware has not populated request.user yet.
    raw = request.COOKIES.get("session_token", "")
    if raw:
        try:
            from apps.accounts import services as account_services

            _session, account_user = account_services.get_session_user(raw)
            if account_user is not None:
                return account_user
        except Exception:
            pass
    return None


def _csrf_cookie(response: HttpResponse, token: str) -> None:
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=CSRF_MAX_AGE,
        path="/",
        httponly=True,
        samesite="Lax",
        secure=_secure_cookies(),
    )


def _csrf_valid(request, form_token: str) -> bool:
    cookie = request.COOKIES.get(CSRF_COOKIE, "")
    if not cookie or not form_token:
        return False
    return constant_time_equal(cookie, form_token)


def _same_origin(request) -> bool:
    return accounts_same_origin(request)


def _html_response(html: str, status: int = 200, headers: dict[str, str] | None = None) -> HttpResponse:
    response = HttpResponse(html, status=status, content_type="text/html; charset=utf-8")
    response["Cache-Control"] = "no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    if headers:
        for key, value in headers.items():
            response[key] = value
    return response


def _render_message(request, locale: str, title: str, message: str, status: int) -> HttpResponse:
    html = render_to_string(
        "oauth/message.html",
        {"locale": locale, "title": title, "message": message},
        request=request,
    )
    response = _html_response(html, status=status)
    _locale_cookie(response, locale)
    return response


def _sign_in_location(query: str) -> str:
    if not query:
        return "/sign-in"
    # Go's sign-in page accepts the OAuth parameters directly in the query or
    # via oauth_query. Keep the raw query first and add oauth_query as a
    # compatibility bridge for pages that only read that field.
    keys = [key for key, _ in parse_query_pairs(query)]
    if "client_id" in keys and "oauth_query" not in keys:
        return "/sign-in?" + query + "&oauth_query=" + quote_plus(query, safe="")
    return "/sign-in?" + query


def _redirect(location: str, status: int = 302) -> HttpResponse:
    response = HttpResponse(status=status)
    response["Location"] = location
    response["Cache-Control"] = "no-store"
    return response


def _split_scope(raw: str) -> list[str]:
    seen: set[str] = set()
    scopes: list[str] = []
    for part in (raw or "").split(" "):
        if part and part not in seen:
            seen.add(part)
            scopes.append(part)
    return scopes


def _session_id(request) -> str | None:
    account_session = getattr(request, "account_session", None)
    if account_session is not None:
        session_id = getattr(account_session, "id", None)
        if session_id:
            return str(session_id)
    session = getattr(request, "session", None)
    if session is not None:
        return session.session_key
    return None


def _client_credentials(request, form) -> tuple[str, str | None]:
    header = request.headers.get("Authorization", "")
    basic_id: str | None = None
    basic_secret: str | None = None
    if header:
        scheme, _, encoded = header.partition(" ")
        if scheme.lower() != "basic" or not encoded.strip():
            raise ToolError("INVALID_CLIENT", "Invalid client authentication.")
        try:
            decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
        except Exception as exc:
            raise ToolError("INVALID_CLIENT", "Invalid client authentication.") from exc
        raw_id, sep, raw_secret = decoded.partition(":")
        if not sep:
            raise ToolError("INVALID_CLIENT", "Invalid client authentication.")
        basic_id = unquote_plus(raw_id)
        basic_secret = unquote_plus(raw_secret)
    form_id = form.get("client_id", "")
    form_secret = form.get("client_secret") or None
    if basic_id is not None:
        if form_id and form_id != basic_id:
            raise ToolError("INVALID_CLIENT", "Conflicting client credentials.")
        if form_secret is not None and not constant_time_equal(form_secret, basic_secret or ""):
            raise ToolError("INVALID_CLIENT", "Conflicting client credentials.")
        return basic_id, basic_secret
    return form_id, form_secret


def _validate_authorization_params(params, client) -> tuple[list[str], list[str], str]:
    if params.get("response_type") != "code":
        raise ToolError("INVALID_INPUT", "response_type must be code.")
    if not services.client_supports_response_type(client, "code"):
        raise ToolError("INVALID_INPUT", "The client is not allowed to use this response type.")
    response_mode = params.get("response_mode", "")
    if response_mode and response_mode != "query":
        raise ToolError("INVALID_INPUT", "response_mode must be query.")
    challenge = params.get("code_challenge", "")
    method = params.get("code_challenge_method", "")
    services.validate_pkce_challenge(challenge, method)
    scopes = _split_scope(params.get("scope", ""))
    if len(scopes) == 0:
        scopes = coerce_string_list(client.scopes)
        if len(scopes) == 0:
            scopes = list(services.OAuthScopes)
    scopes = services.validate_scopes(client, scopes)
    resources = services.requested_resources(params.get("resource", ""))
    if len(resources) == 0 or resources[0] not in (
        services.mcp_resource(),
        services.api_resource(),
    ):
        raise ToolError("INVALID_INPUT", "Unknown resource.")
    return scopes, resources, challenge


# ---------------------------------------------------------------------------
# Discovery and JWKS
# ---------------------------------------------------------------------------


@csrf_exempt
def jwks(_request):
    return json_response(services.jwks_document())


@csrf_exempt
def protected_resource_mcp(_request):
    return json_response(services.protected_resource_metadata(services.mcp_resource()))


@csrf_exempt
def protected_resource_api(_request):
    return json_response(services.protected_resource_metadata(services.api_resource()))


@csrf_exempt
def authorization_server_metadata(_request):
    return json_response(services.authorization_metadata())


@csrf_exempt
def dynamic_registration_disabled(_request):
    return json_error(403, "REGISTRATION_DISABLED", "Dynamic client registration is disabled.")


# ---------------------------------------------------------------------------
# Authorization endpoint
# ---------------------------------------------------------------------------


@csrf_exempt
def authorize(request):
    q = request.GET
    client_id = q.get("client_id", "")
    redirect_uri = q.get("redirect_uri", "")
    state = q.get("state", "")
    locale = request_locale(request)
    raw_query = request.META.get("QUERY_STRING", "")
    query_no_sig = query_without_sig_preserve(
        raw_query, "sig", "consent_exp", "consent_nonce"
    )

    client = services.resolve_client(client_id)
    if client is None or bool(client.disabled):
        return _render_message(
            request,
            locale,
            _t(locale, "client.invalidTitle"),
            _t(locale, "client.invalidMessage"),
            400,
        )
    if not redirect_uri_allowed_for_client(client, redirect_uri):
        return _render_message(
            request,
            locale,
            _t(locale, "redirect.invalidTitle"),
            _t(locale, "redirect.invalidMessage"),
            400,
        )
    if not services.client_supports_grant(client, "authorization_code"):
        return _redirect(
            services.oauth_error_redirect(
                redirect_uri,
                "unauthorized_client",
                "The client is not allowed to use this grant type.",
                state,
            )
        )
    try:
        scopes, resources, challenge = _validate_authorization_params(q, client)
    except ToolError as exc:
        return _redirect(
            services.oauth_error_redirect(redirect_uri, "invalid_request", exc.message, state)
        )

    user = _current_user(request)
    signable = services.user_may_sign_in(user) if user is not None else False
    if user is None or not signable:
        if q.get("prompt") == "none":
            return _redirect(
                services.oauth_error_redirect(
                    redirect_uri, "login_required", "Sign-in is required.", state
                )
            )
        return _redirect(_sign_in_location(query_no_sig))

    consent = True
    if not bool(client.skip_consent):
        if q.get("prompt") == "consent":
            consent = False
        else:
            consent = services.has_consent(user.id, client.client_id, scopes, resources)
    if not consent and q.get("prompt") == "none":
        return _redirect(
            services.oauth_error_redirect(
                redirect_uri, "consent_required", "Consent is required.", state
            )
        )
    if not consent:
        secret = getattr(settings, "BETTER_AUTH_SECRET", settings.SECRET_KEY)
        nonce = new_token(18)
        signed = with_signed_query(
            query_no_sig,
            secret,
            ttl_seconds=services.ConsentTTL,
            nonce=nonce,
        )
        return _redirect("/consent?" + signed)

    code, _ = services.issue_authorization_code(
        client.client_id,
        user.id,
        _session_id(request),
        redirect_uri,
        scopes,
        resources,
        challenge,
        "S256",
    )
    return _redirect(services.oauth_success_redirect(redirect_uri, code, state))


# ---------------------------------------------------------------------------
# Consent HTML page
# ---------------------------------------------------------------------------


def _consent_query_from_raw(raw: str) -> tuple[str, list[tuple[str, str]]]:
    pairs = [(key, value) for key, value in parse_query_pairs(raw) if key != "lang_override"]
    return encode_pairs(pairs), pairs


@csrf_exempt
def consent_page(request):
    if request.method == "POST":
        return consent_submit(request)
    override = request.GET.get("lang_override", "")
    if override not in ("en", "ru"):
        override = ""
    locale = request_locale(request, override)
    raw = request.META.get("QUERY_STRING", "")
    query, pairs = _consent_query_from_raw(raw)
    secret = getattr(settings, "BETTER_AUTH_SECRET", settings.SECRET_KEY)
    if not verify_signed_oauth_query(query, secret):
        return _render_message(
            request,
            locale,
            _t(locale, "consent.invalidLinkTitle"),
            _t(locale, "consent.invalidLinkMessage"),
            400,
        )
    params: dict[str, str] = {}
    for key, value in pairs:
        params[key] = value
    try:
        client, redirect_uri, scopes, _resources, _challenge = _validate_consent_query(params)
    except ToolError as exc:
        return _render_message(
            request,
            locale,
            _t(locale, "consent.invalidLinkTitle"),
            exc.message or _t(locale, "consent.invalidLinkMessage"),
            400,
        )
    user = _current_user(request)
    without_sig = encode_pairs([(key, value) for key, value in pairs if key != "sig"])
    if user is None or not services.user_may_sign_in(user):
        return _redirect(_sign_in_location(without_sig))
    client_id = client.client_id
    client_name = client.name or client_id
    redirect_host = ""
    if redirect_uri:
        try:
            redirect_host = urlsplit(redirect_uri).netloc
        except Exception:
            redirect_host = ""
    scope_items = [(scope, _t(locale, "scope." + scope)) for scope in scopes]
    locale_hrefs = {}
    for target in ("en", "ru"):
        switched = list(pairs) + [("lang_override", target)]
        locale_hrefs[target] = encode_pairs(switched)
    csrf = new_token(32)
    html = render_to_string(
        "oauth/consent.html",
        {
            "locale": locale,
            "csrf": csrf,
            "oauth_query": query,
            "client_name": client_name,
            "client_id": client_id,
            "redirect_host": redirect_host,
            "email": user.email,
            "scope_items": scope_items,
            "locale_hrefs": locale_hrefs,
            "texts": {
                "title": _t(locale, "consent.title"),
                "heading": _t(locale, "consent.heading"),
                "request": _t(locale, "consent.request", client=client_name),
                "user": _t(locale, "consent.user", email=user.email),
                "clientId": _t(locale, "consent.clientId", id=client_id),
                "redirectHost": _t(locale, "consent.redirectHost", host=redirect_host),
                "allow": _t(locale, "consent.allow"),
                "deny": _t(locale, "consent.deny"),
                "language": _t(locale, "consent.language"),
            },
        },
        request=request,
    )
    response = _html_response(html, status=200)
    _csrf_cookie(response, csrf)
    _locale_cookie(response, locale)
    return response


def _validate_consent_query(params):
    client_id = params.get("client_id", "")
    redirect_uri = params.get("redirect_uri", "")
    client = services.get_client(client_id)
    if (
        client is None
        or bool(client.disabled)
        or not services.client_supports_grant(client, "authorization_code")
        or not redirect_uri_allowed_for_client(client, redirect_uri)
    ):
        raise ToolError("INVALID_INPUT", "Invalid OAuth client.")
    scopes, resources, challenge = _validate_authorization_params(params, client)
    return client, redirect_uri, scopes, resources, challenge


def consent_decision(
    oauth_query: str,
    accept: bool,
    user_id: str,
    session_id: str | None = None,
) -> dict[str, str]:
    secret = getattr(settings, "BETTER_AUTH_SECRET", settings.SECRET_KEY)
    if not verify_signed_oauth_query(oauth_query, secret):
        raise ToolError("INVALID_INPUT", "The consent link expired. Start sign-in again.")
    params: dict[str, str] = {}
    for key, value in parse_query_pairs(oauth_query):
        params[key] = value
    client, redirect_uri, scopes, resources, challenge = _validate_consent_query(params)
    user = services._get_user_by_id(user_id)
    if not services.user_may_sign_in(user):
        raise ToolError("INVALID_INPUT", "The account is not available.")
    nonce = params.get("consent_nonce", "")
    state = params.get("state", "")
    with transaction.atomic():
        if nonce and not services.consume_consent_nonce(nonce):
            raise ToolError("INVALID_INPUT", "This consent request has already been used.")
        if not accept:
            return {
                "url": services.oauth_error_redirect(
                    redirect_uri,
                    "access_denied",
                    "The user denied the request.",
                    state,
                )
            }
        code, _ = services.issue_authorization_code(
            client.client_id,
            user_id,
            session_id,
            redirect_uri,
            scopes,
            resources,
            challenge,
            "S256",
        )
        services.save_consent(user_id, client.client_id, scopes, resources)
    return {"url": services.oauth_success_redirect(redirect_uri, code, state)}


@csrf_exempt
def consent_submit(request):
    locale = request_locale(request, request.POST.get("lang", ""))
    if not _same_origin(request):
        return _render_message(
            request,
            locale,
            _t(locale, "security.forbiddenTitle"),
            _t(locale, "security.forbiddenMessage"),
            403,
        )
    if not _csrf_valid(request, request.POST.get("csrf", "")):
        return _render_message(
            request,
            locale,
            _t(locale, "consent.expiredTitle"),
            _t(locale, "consent.csrfFailed"),
            400,
        )
    user = _current_user(request)
    if user is None or not services.user_may_sign_in(user):
        return _render_message(
            request,
            locale,
            _t(locale, "consent.expiredTitle"),
            _t(locale, "consent.csrfFailed"),
            400,
        )
    accept = request.POST.get("decision") == "allow"
    try:
        result = consent_decision(
            request.POST.get("oauth_query", ""),
            accept,
            user.id,
            session_id=_session_id(request),
        )
    except ToolError as exc:
        return _render_message(
            request,
            locale,
            _t(locale, "consent.failedTitle"),
            exc.message or _t(locale, "consent.failedMessage"),
            400,
        )
    location = result.get("url") or "/"
    return _redirect(location)


@csrf_exempt
def consent_json(request):
    if request.method != "POST":
        return json_error(405, "METHOD_NOT_ALLOWED", "Method not allowed.")
    if not _same_origin(request):
        return json_error(403, "FORBIDDEN", "The request did not come from this application.")
    user = _current_user(request)
    if user is None:
        return json_error(401, "UNAUTHORIZED", "A session is required.")
    if not services.user_may_sign_in(user):
        return json_error(403, "FORBIDDEN", "The account is not available.")
    content_type = request.headers.get("Content-Type", "").lower()
    if "application/json" in content_type:
        try:
            payload = parse_json_object(request)
        except HTTPError:
            return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    else:
        payload = {}
        for key, value in request.POST.items():
            payload[key] = value
    oauth_query = payload_value(payload, "oauth_query")
    if not oauth_query:
        oauth_query = payload_value(payload, "oauthQuery")
    accept = truthy_accept(payload.get("accept"))
    try:
        with transaction.atomic():
            result = consent_decision(
                oauth_query,
                accept,
                user.id,
                session_id=_session_id(request),
            )
    except ToolError as exc:
        return json_error(400, "INVALID_INPUT", exc.message)
    return json_response(result)


# ---------------------------------------------------------------------------
# Token endpoint
# ---------------------------------------------------------------------------


def _token_failure(exc: ToolError) -> HttpResponse:
    if exc.code == "INVALID_CLIENT":
        return oauth_error("invalid_client", exc.message, 401)
    if exc.code in ("invalid_request", "unsupported_grant_type"):
        return oauth_error(exc.code, exc.message, 400)
    return oauth_error("invalid_grant", exc.message, 400)


@csrf_exempt
def token(request):
    if request.method != "POST":
        return oauth_error("invalid_request", "POST is required.", 405)
    form = request.POST
    grant_type = form.get("grant_type", "")
    try:
        client_id, client_secret = _client_credentials(request, form)
        if grant_type == "authorization_code":
            code = form.get("code", "")
            redirect_uri = form.get("redirect_uri", "")
            verifier = form.get("code_verifier", "")
            if not code or not client_id or not redirect_uri or not verifier:
                return oauth_error(
                    "invalid_request",
                    "code, client_id, redirect_uri and code_verifier are required.",
                    400,
                )
            result = services.grant_authorization_code(
                code,
                client_id,
                redirect_uri,
                verifier,
                client_secret=client_secret,
            )
        elif grant_type == "refresh_token":
            raw = form.get("refresh_token", "")
            if not raw or not client_id:
                return oauth_error(
                    "invalid_request",
                    "refresh_token and client_id are required.",
                    400,
                )
            result = services.grant_refresh_token(
                raw, client_id, client_secret=client_secret
            )
        else:
            raise ToolError("unsupported_grant_type", "Unsupported grant_type.")
    except ToolError as exc:
        return _token_failure(exc)
    response = json_response(
        result,
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )
    return response


# ---------------------------------------------------------------------------
# SPA endpoints
# ---------------------------------------------------------------------------


@csrf_exempt
def spa_exchange(request):
    if request.method != "POST":
        return json_error(405, "METHOD_NOT_ALLOWED", "Method not allowed.")
    try:
        payload = parse_json_object(request)
    except HTTPError:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    code = payload_value(payload, "code")
    verifier = payload_value(payload, "code_verifier")
    client_id = payload_value(payload, "client_id")
    redirect_uri = payload_value(payload, "redirect_uri")
    client_secret = payload_value(payload, "client_secret") or None
    if (
        not code
        or not services.PKCE_VERIFIER_RE.fullmatch(verifier)
        or not client_id
        or not redirect_uri
    ):
        return json_error(400, "INVALID_INPUT", "Invalid token request.")
    try:
        result = services.grant_authorization_code(
            code,
            client_id,
            redirect_uri,
            verifier,
            client_secret=client_secret,
        )
    except ToolError as exc:
        if exc.code == "INVALID_CLIENT":
            return oauth_error("invalid_client", exc.message, 401)
        return oauth_error("invalid_grant", exc.message, 400)
    return json_response(result, headers={"Cache-Control": "no-store"})


@csrf_exempt
def spa_refresh(request):
    if request.method != "POST":
        return json_error(405, "METHOD_NOT_ALLOWED", "Method not allowed.")
    try:
        payload = parse_json_object(request)
    except HTTPError:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    raw = payload_value(payload, "refresh_token")
    client_id = payload_value(payload, "client_id")
    client_secret = payload_value(payload, "client_secret") or None
    if not raw or not client_id:
        return json_error(
            400, "INVALID_INPUT", "refresh_token and client_id are required."
        )
    try:
        result = services.grant_refresh_token(
            raw, client_id, client_secret=client_secret
        )
    except ToolError as exc:
        if exc.code == "INVALID_CLIENT":
            return oauth_error("invalid_client", exc.message, 401)
        return oauth_error("invalid_grant", exc.message, 400)
    return json_response(result, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Revoke and userinfo
# ---------------------------------------------------------------------------


@csrf_exempt
def revoke(request):
    if request.method != "POST":
        return HttpResponse(status=405)
    raw = request.POST.get("token", "")
    if not raw:
        content_type = request.headers.get("Content-Type", "").lower()
        if "application/json" in content_type:
            try:
                payload = parse_json_object(request)
                raw = payload_value(payload, "token")
            except HTTPError:
                raw = ""
    services.revoke_token(raw)
    return HttpResponse(status=200)


@csrf_exempt
def userinfo(request):
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        return json_error(
            401,
            "UNAUTHORIZED",
            "Bearer access token required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token_value = header[7:].strip()
    try:
        info = services.verify_userinfo_token(token_value)
    except AuthError as exc:
        return json_error(
            401,
            "UNAUTHORIZED",
            exc.message,
            headers={"WWW-Authenticate": exc.challenge or 'Bearer error="invalid_token"'},
        )
    return json_response(info)
