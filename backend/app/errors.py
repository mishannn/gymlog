from __future__ import annotations

from typing import Any


class ToolError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        hint: str | None = None,
        candidates: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.candidates = candidates

    def to_json(self) -> dict:
        payload: dict[str, Any] = {
            "ok": False,
            "error": {"code": self.code, "message": self.message},
        }
        if self.hint:
            payload["error"]["hint"] = self.hint
        if self.candidates:
            payload["candidates"] = self.candidates
        return payload


class ApiAuthError(Exception):
    def __init__(self, status: int, message: str, challenge: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.challenge = challenge


def error_result(error: Exception) -> dict:
    if isinstance(error, ToolError):
        return error.to_json()
    return {
        "ok": False,
        "error": {"code": "INTERNAL", "message": str(error) or "Unknown error"},
    }
