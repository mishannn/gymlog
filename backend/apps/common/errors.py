"""Stable domain errors shared by HTTP, sync and MCP adapters."""


class ToolError(Exception):
    def __init__(self, code: str, message: str, *, hint: str = "", candidates=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.candidates = candidates

    def as_dict(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.hint:
            error["hint"] = self.hint
        result = {"ok": False, "error": error}
        if self.candidates is not None and (not isinstance(self.candidates, list) or self.candidates):
            result["candidates"] = self.candidates
        return result


class AuthError(Exception):
    def __init__(self, status: int, message: str, *, challenge: str = ""):
        super().__init__(message)
        self.status = status
        self.message = message
        self.challenge = challenge


class HTTPError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def tool_error(code: str, message: str, *, hint: str = "", candidates=None) -> ToolError:
    return ToolError(code, message, hint=hint, candidates=candidates)


def error_payload(exc: Exception) -> dict:
    if isinstance(exc, ToolError):
        return exc.as_dict()
    return {"ok": False, "error": {"code": "INTERNAL", "message": "Internal server error."}}


def http_error_parts(exc: Exception) -> tuple[int, str, str]:
    if isinstance(exc, HTTPError):
        return exc.status, exc.code, exc.message
    if isinstance(exc, AuthError):
        code = "FORBIDDEN" if exc.status == 403 else "UNAUTHORIZED"
        return exc.status, code, exc.message
    if isinstance(exc, ToolError):
        conflict_codes = {
            "WORKOUT_ID_CONFLICT",
            "SET_ID_CONFLICT",
            "MEAL_ID_CONFLICT",
            "MEAL_ITEM_ID_CONFLICT",
            "FOOD_ITEM_ID_CONFLICT",
        }
        return (409 if exc.code in conflict_codes else 400), exc.code, exc.message
    return 500, "INTERNAL", "Internal server error."
