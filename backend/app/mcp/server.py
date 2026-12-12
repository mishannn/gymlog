from __future__ import annotations

import json
from typing import Any

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ..config import get_settings
from ..db import get_session_factory
from ..errors import ApiAuthError
from ..services.oauth import (
    SCOPES,
    issuer,
    required_scope_for_mcp_request,
    verify_access_token,
)
from .tools import register_tools


class GymlogTokenVerifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        settings = get_settings()
        factory = get_session_factory()
        async with factory() as session:
            try:
                identity = await verify_access_token(
                    session,
                    token,
                    audience=settings.mcp_resource,
                    settings=settings,
                )
            except ApiAuthError:
                return None
            claims = identity["claims"]
            return AccessToken(
                token=token,
                client_id=identity["clientId"],
                scopes=list(identity["scopes"]),
                expires_at=int(claims["exp"]) if claims.get("exp") else None,
                resource=settings.mcp_resource,
                subject=identity["userId"],
                claims={**claims, "userId": identity["userId"]},
            )


class MCPAccessMiddleware:
    """Adds the per-request write-scope check that the MCP SDK does not model."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        body = b""
        while True:
            message = await receive()
            if message["type"] == "http.request":
                body += message.get("body", b"")
                if not message.get("more_body", False):
                    break
            elif message["type"] == "http.disconnect":
                break

        required = None
        try:
            payload = json.loads(body) if body else None
            required = required_scope_for_mcp_request(payload)
        except ValueError:
            pass

        # Keep the public tool schema's `from` argument while the Python
        # function uses a non-keyword spelling internally.
        if body:
            try:
                payload = json.loads(body)
                messages = payload if isinstance(payload, list) else [payload]
                changed = False
                for message in messages:
                    if not isinstance(message, dict) or message.get("method") != "tools/call":
                        continue
                    params = message.get("params") or {}
                    if params.get("name") in ("list_workouts", "get_week_summary"):
                        arguments = params.get("arguments") or {}
                        if "from" in arguments and "from_date" not in arguments:
                            arguments["from_date"] = arguments.pop("from")
                            params["arguments"] = arguments
                            changed = True
                if changed:
                    body = json.dumps(payload).encode()
            except ValueError:
                pass

        if required == SCOPES["write"]:
            settings = get_settings()
            header = dict(scope.get("headers") or []).get(b"authorization", b"").decode()
            token = header[7:].strip() if header.lower().startswith("bearer ") else ""
            if token:
                factory = get_session_factory()
                async with factory() as session:
                    try:
                        await verify_access_token(
                            session,
                            token,
                            audience=settings.mcp_resource,
                            required_scopes=[SCOPES["write"]],
                            settings=settings,
                        )
                    except ApiAuthError as error:
                        if error.status == 403:
                            response = JSONResponse(
                                {
                                    "error": "insufficient_scope",
                                    "error_description": error.message,
                                },
                                status_code=403,
                                headers={
                                    "WWW-Authenticate": (
                                        'Bearer error="insufficient_scope", '
                                        'scope="gymlog:write", '
                                        f'resource_metadata="{settings.base_url}/.well-known/oauth-protected-resource/mcp"'
                                    )
                                },
                            )
                            await response(scope, receive, send)
                            return

        sent = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        await self.app(scope, replay_receive, send)


class MCPRootMount:
    """Mount the MCP app at the root without swallowing API 404 JSON."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (
            scope.get("path") == "/mcp" or scope.get("path", "").startswith("/mcp/")
        ):
            await self.app(scope, receive, send)
            return
        response = JSONResponse(
            {"ok": False, "error": {"code": "NOT_FOUND", "message": "Route not found."}},
            status_code=404,
        )
        await response(scope, receive, send)


def build_mcp() -> tuple[MCPServer, Any]:
    settings = get_settings()
    server = MCPServer(
        "gymlog",
        version="0.1.0",
        instructions=(
            "Gymlog workout diary. Start with get_exercise_facets or get_context, "
            "then search and write. All write tools require request_id."
        ),
        token_verifier=GymlogTokenVerifier(),
        auth=AuthSettings(
            issuer_url=issuer(settings),
            resource_server_url=settings.mcp_resource,
            required_scopes=None,
            validate_token_resource=True,
        ),
    )
    register_tools(server)
    for tool_name in ("list_workouts", "get_week_summary"):
        tool = server._tool_manager.get_tool(tool_name)
        if tool and "from_date" in tool.parameters.get("properties", {}):
            properties = tool.parameters["properties"]
            properties["from"] = properties.pop("from_date")
            if "required" in tool.parameters and "from_date" in tool.parameters["required"]:
                tool.parameters["required"] = [
                    "from" if item == "from_date" else item
                    for item in tool.parameters["required"]
                ]
    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        max_request_body_size=8 * 1024 * 1024,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return server, MCPRootMount(MCPAccessMiddleware(app))
