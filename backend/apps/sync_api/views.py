"""HTTP endpoints for GET/POST ``/api/sync``.

Bearer authentication only (never cookies), JSON camelCase responses, exact
Go-compatible error statuses/codes, and payload limits checked from both the
``Content-Length`` header and the actual body bytes.
"""

from __future__ import annotations

import json
import logging
import math

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from apps.common.errors import (
    AuthError,
    HTTPError,
    ToolError,
    error_payload,
    http_error_parts,
)

from . import services

logger = logging.getLogger(__name__)

PAYLOAD_TOO_LARGE_MESSAGE = "Maximum 8 MB."
MAX_JSON_DEPTH = 64


def _json_response(data, status: int = 200, headers: dict[str, str] | None = None) -> JsonResponse:
    response = JsonResponse(
        data, status=status, safe=False, json_dumps_params={"ensure_ascii": False}
    )
    for key, value in (headers or {}).items():
        response[key] = value
    return response


def _json_error(
    status: int,
    code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JsonResponse:
    return _json_response(
        {"ok": False, "error": {"code": code, "message": message}},
        status=status,
        headers=headers,
    )


def _max_payload_bytes() -> int:
    try:
        value = int(getattr(settings, "MAX_SYNC_PAYLOAD_BYTES", 8 * 1024 * 1024))
    except (TypeError, ValueError):
        return 8 * 1024 * 1024
    if value <= 0:
        return 8 * 1024 * 1024
    return value


def _content_length(request) -> int | None:
    raw = request.headers.get("Content-Length")
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _error_response(exc: Exception) -> HttpResponse:
    if isinstance(exc, AuthError):
        status = exc.status
        code = "FORBIDDEN" if status == 403 else "UNAUTHORIZED"
        headers = {"WWW-Authenticate": exc.challenge} if exc.challenge else None
        return _json_error(status, code, exc.message, headers=headers)
    if isinstance(exc, HTTPError):
        return _json_error(exc.status, exc.code, exc.message)
    if isinstance(exc, ToolError):
        status, code, _message = http_error_parts(exc)
        return _json_response(error_payload(exc), status=status)
    logger.exception("Unhandled sync API error")
    return _json_error(500, "INTERNAL", "Internal server error.")


def _method_not_allowed() -> HttpResponse:
    # Matches the Go router's MethodNotAllowed handler (and the rest of the
    # Django API's method-not-allowed responses).
    return _json_error(405, "NOT_FOUND", "Method Not Allowed")


def _reject_constant(value: str):
    raise ValueError(f"Invalid JSON constant: {value}")


def _parse_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def _too_deep(value, max_depth: int = MAX_JSON_DEPTH) -> bool:
    stack = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if isinstance(current, dict):
            if depth >= max_depth:
                return True
            stack.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            if depth >= max_depth:
                return True
            stack.extend((child, depth + 1) for child in current)
    return False


def _parse_json_object(raw: bytes) -> dict:
    try:
        text = raw.decode("utf-8")
        value = json.loads(
            text,
            parse_constant=_reject_constant,
            parse_float=_parse_float,
        )
    except (UnicodeDecodeError, RecursionError, ValueError):
        raise HTTPError(400, "INVALID_INPUT", "Invalid JSON.") from None
    if not isinstance(value, dict):
        raise ToolError("INVALID_INPUT", "Invalid JSON body.")
    if _too_deep(value):
        raise HTTPError(400, "INVALID_INPUT", "Invalid JSON.")
    return value


def _read_limited_body(request, max_bytes: int) -> bytes:
    raw = request.read(max_bytes + 1)
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if len(raw) > max_bytes:
        raise HTTPError(413, "PAYLOAD_TOO_LARGE", PAYLOAD_TOO_LARGE_MESSAGE)
    return raw


def _handle_get(request):
    identity = services.authenticate_bearer(request, [services.SCOPE_READ])
    state = services.get_full_sync_state(identity.user_id)
    return _json_response(state, status=200)


def _handle_post(request):
    max_bytes = _max_payload_bytes()
    # The Go handler rejects an oversized Content-Length before authentication.
    length = _content_length(request)
    if length is not None and length > max_bytes:
        raise HTTPError(413, "PAYLOAD_TOO_LARGE", PAYLOAD_TOO_LARGE_MESSAGE)

    identity = services.authenticate_bearer(request, [services.SCOPE_WRITE])
    raw = _read_limited_body(request, max_bytes)
    payload = _parse_json_object(raw)
    state = services.sync_all(identity.user_id, payload)
    return _json_response(state, status=200)


@csrf_exempt
def sync_get(request):
    try:
        return _handle_get(request)
    except (AuthError, HTTPError, ToolError) as exc:
        return _error_response(exc)
    except Exception as exc:  # pragma: no cover - defensive HTTP boundary
        return _error_response(exc)


@csrf_exempt
def sync_post(request):
    try:
        return _handle_post(request)
    except (AuthError, HTTPError, ToolError) as exc:
        return _error_response(exc)
    except Exception as exc:  # pragma: no cover - defensive HTTP boundary
        return _error_response(exc)


@csrf_exempt
def sync_view(request):
    if request.method == "GET":
        return sync_get(request)
    if request.method == "POST":
        return sync_post(request)
    return _method_not_allowed()


# Short alias for URL/configuration convenience.
sync = sync_view
