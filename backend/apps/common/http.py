import json
from typing import Any

from django.http import HttpResponse, JsonResponse

from .errors import AuthError, HTTPError, ToolError, error_payload, http_error_parts


def json_response(data: Any, status: int = 200, headers: dict[str, str] | None = None) -> JsonResponse:
    response = JsonResponse(data, status=status, safe=False, json_dumps_params={"ensure_ascii": False})
    if headers:
        for key, value in headers.items():
            response.headers[key] = value
    return response


def json_error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JsonResponse:
    return json_response({"ok": False, "error": {"code": code, "message": message}}, status=status, headers=headers)


def oauth_error(error_code: str, description: str, status: int = 400) -> JsonResponse:
    return json_response(
        {"error": error_code, "error_description": description},
        status=status,
        headers={"Cache-Control": "no-store"},
    )


def parse_json_body(request, *, max_bytes: int = 16 * 1024 * 1024) -> Any:
    try:
        length = int(request.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length > max_bytes:
        raise HTTPError(413, "PAYLOAD_TOO_LARGE", f"Maximum {max_bytes} bytes.")
    raw = request.body
    if len(raw) > max_bytes:
        raise HTTPError(413, "PAYLOAD_TOO_LARGE", f"Maximum {max_bytes} bytes.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPError(400, "INVALID_INPUT", "Invalid JSON.") from exc


def parse_json_object(request, *, max_bytes: int = 16 * 1024 * 1024) -> dict:
    value = parse_json_body(request, max_bytes=max_bytes)
    if not isinstance(value, dict):
        raise HTTPError(400, "INVALID_INPUT", "Invalid JSON body.")
    return value


def payload_value(payload: dict, key: str, default: str = "") -> str:
    value = payload.get(key, default)
    if value is None:
        return default
    return value if isinstance(value, str) else str(value)


def exception_response(exc: Exception) -> HttpResponse:
    if isinstance(exc, AuthError):
        headers = {"WWW-Authenticate": exc.challenge} if exc.challenge else None
        status = exc.status
        code = "FORBIDDEN" if status == 403 else "UNAUTHORIZED"
        return json_error(status, code, exc.message, headers=headers)
    if isinstance(exc, (HTTPError, ToolError)):
        status, code, message = http_error_parts(exc)
        return json_error(status, code, message)
    raise exc


def view_error_response(exc: Exception) -> HttpResponse:
    status, code, message = http_error_parts(exc)
    payload = error_payload(exc) if isinstance(exc, ToolError) else {"ok": False, "error": {"code": code, "message": message}}
    return json_response(payload, status=status)
