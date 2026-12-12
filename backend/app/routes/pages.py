from __future__ import annotations

from urllib.parse import urlencode

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import get_session
from ..deps import optional_user
from ..i18n import t
from ..security import (
    clear_session_cookie,
    client_ip,
    csrf_valid,
    hash_identifier,
    request_locale,
    safe_next,
    same_origin,
    set_session_cookie,
    verify_signed_oauth_query,
)
from ..services.accounts import (
    create_session,
    get_auth_account,
    get_user_by_email,
    hash_password,
    user_may_sign_in,
    verify_password,
)
from ..services.admin_audit import record_admin_audit
from ..services.oauth import get_client
from ..services.rate_limit import (
    check_rate_limit,
    email_rate_limit_key,
    ip_rate_limit_key,
    record_rate_limit_hit,
    reset_rate_limit,
)
from ..templating import redirect, render_page

router = APIRouter()


def _form_value(form, key: str) -> str:
    value = form.get(key)
    return str(value) if value is not None else ""


def _links(locale: str, oauth_query: str, next_path: str) -> tuple[str, str]:
    register_params = {"lang": locale}
    sign_params = {"lang": locale}
    if oauth_query:
        register_params["oauth_query"] = oauth_query
        sign_params["oauth_query"] = oauth_query
    if next_path:
        register_params["next"] = next_path
        sign_params["next"] = next_path
    return (
        f"/register?{urlencode(register_params)}",
        f"/sign-in?{urlencode(sign_params)}",
    )


def _message(request: Request, locale: str, title: str, message: str, status: int = 400):
    return render_page(
        request,
        "message.html",
        {"page_title": title, "message": message},
        status_code=status,
        locale=locale,
    )


def _rate_page(
    request: Request,
    locale: str,
    mode: str,
    retry_after: int,
    oauth_query: str,
    next_path: str,
):
    register_href, sign_in_href = _links(locale, oauth_query, next_path)
    template = "register.html" if mode == "register" else "sign_in.html"
    context = {
        "error": t(locale, "security.rateLimited", {"seconds": retry_after}),
        "oauth_query": oauth_query,
        "next_path": next_path,
        "register_href": register_href,
        "sign_in_href": sign_in_href,
    }
    response = render_page(request, template, context, status_code=429, locale=locale)
    response.headers["Retry-After"] = str(retry_after)
    return response


@router.get("/health")
async def health():
    return {"ok": True, "service": "gymlog-api"}


@router.get("/")
async def home(request: Request):
    locale = request_locale(request)
    return render_page(request, "home.html", {}, locale=locale)


@router.get("/sign-in")
async def sign_in_page(request: Request, session: AsyncSession = Depends(get_session)):
    locale = request_locale(request)
    oauth_query = request.query_params.get("oauth_query")
    if not oauth_query:
        params = [
            (key, value)
            for key, value in request.query_params.multi_items()
            if key in ("client_id", "redirect_uri", "response_type", "scope", "state", "code_challenge", "code_challenge_method", "resource", "prompt", "lang")
        ]
        oauth_query = urlencode(params) if any(key == "client_id" for key, _ in params) else ""
    oauth_query = oauth_query[:10000]
    next_path = safe_next(request.query_params.get("next"), "")
    if not oauth_query and not next_path:
        found = await optional_user(session, request)
        if found and await user_may_sign_in(session, found.user):
            await session.commit()
            return redirect("/account")
    register_href, sign_in_href = _links(locale, oauth_query, next_path)
    return render_page(
        request,
        "sign_in.html",
        {
            "oauth_query": oauth_query,
            "next_path": next_path,
            "deleted": request.query_params.get("deleted") == "1",
            "register_href": register_href,
            "sign_in_href": sign_in_href,
        },
        locale=locale,
    )


@router.post("/sign-in")
async def sign_in_submit(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    locale = request_locale(request, _form_value(form, "lang"))
    if not same_origin(request):
        return _message(
            request,
            locale,
            t(locale, "security.forbiddenTitle"),
            t(locale, "security.forbiddenMessage"),
            403,
        )
    oauth_query = _form_value(form, "oauth_query")[:10000]
    next_path = safe_next(_form_value(form, "next"), "")
    register_href, sign_in_href = _links(locale, oauth_query, next_path)
    if not csrf_valid(request, _form_value(form, "csrf")):
        return render_page(
            request,
            "sign_in.html",
            {
                "oauth_query": oauth_query,
                "next_path": next_path,
                "error": t(locale, "signIn.formExpired"),
                "register_href": register_href,
                "sign_in_href": sign_in_href,
            },
            status_code=400,
            locale=locale,
        )

    email = _form_value(form, "email").strip().lower()
    password = _form_value(form, "password")
    settings = get_settings()
    keys = [ip_rate_limit_key("login", client_ip(request))]
    if email:
        keys.append(
            email_rate_limit_key("login", hash_identifier(settings.better_auth_secret, email))
        )
    limited = await check_rate_limit(session, keys)
    if limited["blocked"]:
        await session.commit()
        return _rate_page(
            request, locale, "signIn", limited["retry_after"], oauth_query, next_path
        )

    user = await get_user_by_email(session, email)
    account = await get_auth_account(session, user.id) if user else None
    valid, needs_rehash = verify_password(password, account.password if account else None)
    if user is None or not valid or not await user_may_sign_in(session, user):
        await record_rate_limit_hit(session, keys)
        blocked = await check_rate_limit(session, keys)
        await session.commit()
        if blocked["blocked"]:
            return _rate_page(
                request, locale, "signIn", blocked["retry_after"], oauth_query, next_path
            )
        return render_page(
            request,
            "sign_in.html",
            {
                "oauth_query": oauth_query,
                "next_path": next_path,
                "error": t(locale, "signIn.invalidCredentials"),
                "register_href": register_href,
                "sign_in_href": sign_in_href,
            },
            status_code=401,
            locale=locale,
        )

    if needs_rehash:
        account.password = hash_password(password)
    token = await create_session(session, user, request, settings)
    await reset_rate_limit(session, keys)
    await session.commit()
    if oauth_query:
        response = redirect(f"{settings.base_url}/api/auth/oauth2/authorize?{oauth_query}")
    elif next_path:
        response = redirect(next_path)
    else:
        response = redirect("/account")
    set_session_cookie(response, token, settings)
    return response


@router.get("/register")
async def register_page(request: Request):
    locale = request_locale(request)
    oauth_query = request.query_params.get("oauth_query", "")[:10000]
    next_path = safe_next(request.query_params.get("next"), "")
    register_href, sign_in_href = _links(locale, oauth_query, next_path)
    return render_page(
        request,
        "register.html",
        {
            "oauth_query": oauth_query,
            "next_path": next_path,
            "form_email": "",
            "form_name": "",
            "register_href": register_href,
            "sign_in_href": sign_in_href,
        },
        locale=locale,
    )


@router.post("/register")
async def register_submit(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    locale = request_locale(request, _form_value(form, "lang"))
    if not same_origin(request):
        return _message(
            request,
            locale,
            t(locale, "security.forbiddenTitle"),
            t(locale, "security.forbiddenMessage"),
            403,
        )
    oauth_query = _form_value(form, "oauth_query")[:10000]
    next_path = safe_next(_form_value(form, "next"), "")
    register_href, sign_in_href = _links(locale, oauth_query, next_path)
    if not csrf_valid(request, _form_value(form, "csrf")):
        return render_page(
            request,
            "register.html",
            {
                "oauth_query": oauth_query,
                "next_path": next_path,
                "error": t(locale, "register.formExpired"),
                "register_href": register_href,
                "sign_in_href": sign_in_href,
            },
            status_code=400,
            locale=locale,
        )

    keys = [ip_rate_limit_key("register", client_ip(request))]
    limited = await check_rate_limit(session, keys)
    if limited["blocked"]:
        await session.commit()
        return _rate_page(
            request, locale, "register", limited["retry_after"], oauth_query, next_path
        )
    await record_rate_limit_hit(session, keys)

    name = _form_value(form, "name").strip()
    email = _form_value(form, "email").strip().lower()
    password = _form_value(form, "password")
    confirmation = _form_value(form, "password_confirm")
    error = None
    if _form_value(form, "website"):
        error = None
    elif not name or len(name) > 100:
        error = t(locale, "register.nameRequired")
    else:
        try:
            validate_email(email, check_deliverability=False)
        except EmailNotValidError:
            error = t(locale, "register.invalidEmail")
    if error is None and not _form_value(form, "website"):
        if len(password) < 8:
            error = t(locale, "register.passwordTooShort")
        elif len(password) > 200:
            error = t(locale, "register.passwordTooLong")
        elif password != confirmation:
            error = t(locale, "register.passwordMismatch")
    if error:
        await session.commit()
        return render_page(
            request,
            "register.html",
            {
                "oauth_query": oauth_query,
                "next_path": next_path,
                "form_email": email,
                "form_name": name,
                "error": error,
                "register_href": register_href,
                "sign_in_href": sign_in_href,
            },
            status_code=400,
            locale=locale,
        )

    if _form_value(form, "website"):
        await session.commit()
        return render_page(
            request,
            "register_success.html",
            {"oauth_query": oauth_query, "next_path": next_path, "sign_in_href": sign_in_href},
            locale=locale,
        )

    from ..services.accounts import create_user

    user_id = None
    try:
        user = await create_user(
            session, email=email, password=password, name=name, role="user", approved=False
        )
        user_id = user.id
    except ValueError:
        hash_password(password)
    except Exception:
        await session.rollback()
        return render_page(
            request,
            "register.html",
            {
                "oauth_query": oauth_query,
                "next_path": next_path,
                "form_email": email,
                "form_name": name,
                "error": t(locale, "register.unavailable"),
                "register_href": register_href,
                "sign_in_href": sign_in_href,
            },
            status_code=500,
            locale=locale,
        )

    if user_id:
        try:
            await record_admin_audit(
                session,
                action="registration.pending",
                target_type="user",
                target_id=user_id,
                detail={"email": email},
                ip_address=client_ip(request),
            )
        except Exception:
            pass
    await session.commit()
    return render_page(
        request,
        "register_success.html",
        {"oauth_query": oauth_query, "next_path": next_path, "sign_in_href": sign_in_href},
        locale=locale,
    )


@router.post("/sign-out")
async def sign_out(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    locale = request_locale(request, _form_value(form, "lang"))
    if not same_origin(request):
        return _message(
            request,
            locale,
            t(locale, "security.forbiddenTitle"),
            t(locale, "security.forbiddenMessage"),
            403,
        )
    if not csrf_valid(request, _form_value(form, "csrf")):
        return _message(
            request,
            locale,
            t(locale, "security.forbiddenTitle"),
            t(locale, "consent.csrfFailed"),
            400,
        )
    from ..services.accounts import delete_session

    await delete_session(session, request.cookies.get("session_token"))
    await session.commit()
    response = redirect(f"/sign-in?lang={locale}")
    clear_session_cookie(response)
    return response


@router.get("/consent")
async def consent_page(request: Request, session: AsyncSession = Depends(get_session)):
    url_query = request.query_params.get("lang_override")
    override = url_query if url_query in ("en", "ru") else None
    locale = request_locale(request, override)
    pairs = [
        (key, value)
        for key, value in request.query_params.multi_items()
        if key != "lang_override"
    ]
    query = urlencode(pairs)
    if not verify_signed_oauth_query(query):
        await session.commit()
        return _message(
            request,
            locale,
            t(locale, "consent.invalidLinkTitle"),
            t(locale, "consent.invalidLinkMessage"),
            400,
        )
    found = await optional_user(session, request)
    if found is None:
        await session.commit()
        return redirect(f"/sign-in?{urlencode([(k, v) for k, v in pairs if k != 'sig'])}")
    if not await user_may_sign_in(session, found.user):
        await session.commit()
        return redirect(f"/sign-in?{urlencode([(k, v) for k, v in pairs if k != 'sig'])}")
    client_id = dict(pairs).get("client_id") or ""
    client = await get_client(session, client_id)
    scopes = [scope for scope in (dict(pairs).get("scope") or "").split(" ") if scope]
    locale_hrefs = {}
    for target in ("en", "ru"):
        switched = [(k, v) for k, v in pairs if k not in ("lang_override",)]
        switched.append(("lang_override", target))
        locale_hrefs[target] = f"/consent?{urlencode(switched)}"
    await session.commit()
    return render_page(
        request,
        "consent.html",
        {
            "client_name": client.name if client and client.name else client_id,
            "client_id": client_id,
            "email": found.user.email,
            "scopes": scopes,
            "oauth_query": query,
            "locale_hrefs": locale_hrefs,
        },
        locale=locale,
    )


@router.post("/consent")
async def consent_submit(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    locale = request_locale(request, _form_value(form, "lang"))
    if not same_origin(request):
        return _message(
            request,
            locale,
            t(locale, "security.forbiddenTitle"),
            t(locale, "security.forbiddenMessage"),
            403,
        )
    if not csrf_valid(request, _form_value(form, "csrf")):
        return _message(
            request,
            locale,
            t(locale, "consent.expiredTitle"),
            t(locale, "consent.csrfFailed"),
            400,
        )
    found = await optional_user(session, request)
    if found is None:
        await session.commit()
        return _message(
            request,
            locale,
            t(locale, "consent.expiredTitle"),
            t(locale, "consent.csrfFailed"),
            400,
        )
    from .oauth_routes import consent_decision

    try:
        result = await consent_decision(
            session,
            request=request,
            oauth_query=_form_value(form, "oauth_query"),
            accept=_form_value(form, "decision") == "allow",
            user_id=found.user.id,
        )
        await session.commit()
    except Exception as error:
        await session.commit()
        message = getattr(error, "message", None) or t(locale, "consent.failedMessage")
        return _message(
            request,
            locale,
            t(locale, "consent.failedTitle"),
            message,
            400,
        )
    return redirect(result.get("url") or "/")
