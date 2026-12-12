from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


def json_error(status_code: int, code: str, message: str, headers: dict[str, str] | None = None):
    return JSONResponse(
        {"ok": False, "error": {"code": code, "message": message}},
        status_code=status_code,
        headers=headers,
    )


def request_is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "")
    return request.url.scheme == "https" or forwarded.split(",")[0].strip() == "https"


def oauth_error(error: str, description: str, status_code: int = 400):
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )
