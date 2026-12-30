"""MCP Streamable HTTP endpoint (JSON-RPC 2.0 over POST /mcp)."""

from __future__ import annotations

import json
import math
from typing import Any

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt

from apps.common.errors import AuthError, ToolError
from apps.oauth.services import (
    ScopeWrite,
    required_scope_for_mcp_request,
    verify_access_token,
)

from .tools import TOOL_SPECS, dispatch_tool, make_result

MAX_BODY_BYTES = 8 * 1024 * 1024


def _base_url() -> str:
    value = getattr(settings, "PUBLIC_BASE_URL", "") or "http://localhost:8000"
    return value.rstrip("/")


def _mcp_resource() -> str:
    return _base_url() + "/mcp"


def _metadata_url() -> str:
    return _base_url() + "/.well-known/oauth-protected-resource/mcp"


def _json_response(data: Any, status: int = 200, headers: dict[str, str] | None = None) -> HttpResponse:
    body = json.dumps(
        data,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    response = HttpResponse(body, status=status, content_type="application/json")
    for key, value in (headers or {}).items():
        response[key] = value
    return response


def _parse_error() -> HttpResponse:
    return _json_response(
        {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "Parse error"},
        },
        status=400,
    )


def _invalid_request(status: int = 200) -> HttpResponse:
    return _json_response(
        {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request"},
        },
        status=status,
    )


def _write_auth_error(exc: AuthError) -> HttpResponse:
    status = exc.status or 401
    code = "insufficient_scope" if status == 403 else "invalid_token"
    headers = {}
    if exc.challenge:
        headers["WWW-Authenticate"] = exc.challenge
    return _json_response(
        {"error": code, "error_description": exc.message},
        status=status,
        headers=headers,
    )


def _authenticate(request) -> Any:
    header = request.headers.get("Authorization") or ""
    challenge_base = 'Bearer resource_metadata="' + _metadata_url() + '"'
    if not header.lower().startswith("bearer "):
        raise AuthError(401, "Authentication required.", challenge=challenge_base)
    token = header[7:].strip()
    if token == "":
        raise AuthError(401, "Empty access token.", challenge=challenge_base)
    try:
        return verify_access_token(token, _mcp_resource(), None)
    except AuthError as exc:
        if exc.status == 401:
            raise AuthError(
                401,
                exc.message,
                challenge='Bearer error="invalid_token", resource_metadata="'
                + _metadata_url()
                + '"',
            ) from exc
        raise
    except Exception as exc:  # pragma: no cover - defensive parity
        raise AuthError(401, "Invalid access token.", challenge=challenge_base) from exc


def _as_string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isfinite(value) and value == int(value):
            return str(int(value))
        return str(value)
    return ""


def handle_message(identity: Any, raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request"},
        }
    method = _as_string(raw.get("method"))
    has_id = "id" in raw
    message_id = raw.get("id")
    if method == "":
        if has_id:
            return {
                "jsonrpc": "2.0",
                "id": message_id,
                "error": {"code": -32600, "message": "Invalid Request"},
            }
        return None
    if method.startswith("notifications/"):
        return None
    params_raw = raw.get("params")
    params = params_raw if isinstance(params_raw, dict) else None
    result: Any = None
    rpc_error: dict | None = None
    if method == "initialize":
        protocol = "2025-03-26"
        if params is not None:
            candidate = params.get("protocolVersion")
            if isinstance(candidate, str) and candidate != "":
                protocol = candidate
        result = {
            "protocolVersion": protocol,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "gymlog", "version": "0.1.0"},
            "instructions": "Gymlog workout and nutrition diary. Start with get_context, get_exercise_facets "
            "or search_food_items, then search and write. All write tools require request_id.",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {
            "tools": [
                {
                    "name": spec["name"],
                    "title": spec["title"],
                    "description": spec["description"],
                    "inputSchema": spec["inputSchema"],
                }
                for spec in TOOL_SPECS
            ]
        }
    elif method == "tools/call":
        name = ""
        args: dict = {}
        if params is not None:
            name = _as_string(params.get("name"))
            raw_args = params.get("arguments")
            if isinstance(raw_args, dict) and raw_args is not None:
                args = raw_args
        if name == "":
            rpc_error = {"code": -32602, "message": "Unknown tool"}
        else:
            try:
                payload = dispatch_tool(identity, name, args)
            except ToolError as exc:
                result = make_result(exc.as_dict(), True)
            except Exception as exc:
                message = str(exc) or "Unknown error"
                result = make_result(
                    {
                        "ok": False,
                        "error": {"code": "INTERNAL", "message": message},
                    },
                    True,
                )
            else:
                result = make_result(payload, False)
    elif method == "resources/list":
        result = {"resources": []}
    elif method == "prompts/list":
        result = {"prompts": []}
    else:
        rpc_error = {"code": -32601, "message": "Method not found"}
    if not has_id:
        return None
    response: dict[str, Any] = {"jsonrpc": "2.0", "id": message_id}
    if rpc_error is not None:
        response["error"] = rpc_error
    else:
        response["result"] = result
    return response


def _reject_json_constant(value: str):
    raise ValueError(value)


@csrf_exempt
def mcp_endpoint(request):
    if request.method != "POST":
        return _json_response(
            {
                "ok": False,
                "error": {"code": "METHOD_NOT_ALLOWED", "message": "Method not allowed."},
            },
            status=405,
            headers={"Allow": "POST"},
        )
    try:
        identity = _authenticate(request)
    except AuthError as exc:
        return _write_auth_error(exc)

    try:
        content_length = int(request.headers.get("Content-Length") or 0)
    except ValueError:
        content_length = 0
    if content_length > MAX_BODY_BYTES:
        return _json_response(
            {
                "ok": False,
                "error": {"code": "PAYLOAD_TOO_LARGE", "message": "Maximum 8 MB."},
            },
            status=413,
        )
    try:
        raw_body = request.read(MAX_BODY_BYTES + 1)
    except Exception:
        raw_body = b""
    if len(raw_body) > MAX_BODY_BYTES:
        return _json_response(
            {
                "ok": False,
                "error": {"code": "PAYLOAD_TOO_LARGE", "message": "Maximum 8 MB."},
            },
            status=413,
        )
    if raw_body.strip() == b"":
        return _parse_error()
    try:
        payload = json.loads(
            raw_body.decode("utf-8"),
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return _parse_error()

    required = required_scope_for_mcp_request(payload)
    if required != "" and required not in (identity.scopes or []):
        challenge = (
            'Bearer error="insufficient_scope", scope="'
            + required
            + '", resource_metadata="'
            + _metadata_url()
            + '"'
        )
        return _json_response(
            {
                "error": "insufficient_scope",
                "error_description": "Missing required scope " + required,
            },
            status=403,
            headers={"WWW-Authenticate": challenge},
        )

    if isinstance(payload, list):
        if len(payload) == 0:
            return _invalid_request(400)
        responses = []
        for item in payload:
            response = handle_message(identity, item)
            if response is not None:
                responses.append(response)
        if not responses:
            return HttpResponse(status=202)
        return _json_response(responses, status=200)

    response = handle_message(identity, payload)
    if response is None:
        return HttpResponse(status=202)
    return _json_response(response, status=200)
