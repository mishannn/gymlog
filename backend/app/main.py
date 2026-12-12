from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import get_settings
from .db import dispose_engine
from .errors import ApiAuthError, ToolError
from .http import json_error
from .mcp.server import build_mcp
from .routes.account import router as account_router
from .routes.admin import router as admin_router
from .routes.oauth_routes import router as oauth_router
from .routes.pages import router as pages_router
from .routes.spa_auth import router as spa_router
from .routes.sync import router as sync_router
from .security import client_ip

logger = logging.getLogger("gymlog-api")

mcp_server, mcp_app = build_mcp()


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with mcp_server.session_manager.run():
        yield
    await dispose_engine()


app = FastAPI(
    title="Gymlog API",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def security_and_cors(request: Request, call_next):
    settings = get_settings()
    origin = request.headers.get("origin")
    allowed_origin = origin if origin and origin.rstrip("/") == settings.app_origin.rstrip("/") else None
    if request.url.path.startswith(("/api/sync", "/api/auth/spa/")):
        if request.method == "OPTIONS":
            response = Response(status_code=204)
            response.headers["Vary"] = "Origin"
            if allowed_origin:
                response.headers["Access-Control-Allow-Origin"] = allowed_origin
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, OPTIONS"
                response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
                response.headers["Access-Control-Max-Age"] = "86400"
            return response

    response = await call_next(request)
    if request.url.path.startswith(("/api/sync", "/api/auth/spa/")):
        response.headers["Vary"] = "Origin"
        if allowed_origin:
            response.headers["Access-Control-Allow-Origin"] = allowed_origin
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response.headers["Access-Control-Max-Age"] = "86400"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        "style-src 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'"
    )
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = (
        "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), "
        "microphone=(), payment=(), usb=()"
    )
    response.headers["Cache-Control"] = "no-store"
    if settings.base_url.startswith("https://"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(ApiAuthError)
async def api_auth_exception(request: Request, error: ApiAuthError):
    response = json_error(
        error.status,
        "FORBIDDEN" if error.status == 403 else "UNAUTHORIZED",
        error.message,
    )
    if error.challenge:
        response.headers["WWW-Authenticate"] = error.challenge
    return response


@app.exception_handler(ToolError)
async def tool_exception(request: Request, error: ToolError):
    status = 409 if error.code in ("WORKOUT_ID_CONFLICT", "SET_ID_CONFLICT") else 400
    return json_error(status, error.code, error.message)


@app.exception_handler(RequestValidationError)
async def validation_exception(request: Request, error: RequestValidationError):
    message = "; ".join(
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
        for item in error.errors()
    )
    return json_error(400, "INVALID_INPUT", message or "Invalid input.")


@app.exception_handler(StarletteHTTPException)
async def http_exception(request: Request, error: StarletteHTTPException):
    if error.status_code in (301, 302, 303, 307, 308):
        return Response(status_code=error.status_code, headers={"location": error.headers.get("location", "/")} if error.headers else None)
    return json_error(error.status_code, "NOT_FOUND", str(error.detail or "Not found."))


@app.exception_handler(Exception)
async def internal_exception(request: Request, error: Exception):
    logger.exception("gymlog-api error on %s %s from %s", request.method, request.url.path, client_ip(request))
    return json_error(500, "INTERNAL", "Internal server error.")


app.include_router(pages_router)
app.include_router(oauth_router)
app.include_router(sync_router)
app.include_router(spa_router)
app.include_router(account_router)
app.include_router(admin_router)

app.mount("/", mcp_app)


@app.api_route(
    "/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    include_in_schema=False,
)
async def not_found(path: str):
    return json_error(404, "NOT_FOUND", "Route not found.")
