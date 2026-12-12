from __future__ import annotations

PENDING_APPROVAL_REASON = "Pending administrator approval."
REJECTED_APPROVAL_REASON = "Registration rejected."

APPROVAL_STATUSES = ("pending", "approved", "rejected")


def is_admin_role(role: str | None) -> bool:
    return "admin" in [item.strip() for item in (role or "").split(",")]


def user_state(
    *,
    role: str | None = None,
    banned: bool | None = None,
    ban_reason: str | None = None,
    approval_status: str | None = None,
) -> str:
    approval = approval_status or None
    is_banned = bool(banned)
    if approval == "pending":
        return "pending"
    if approval == "rejected":
        return "rejected"
    if not approval and is_banned and ban_reason == PENDING_APPROVAL_REASON:
        return "pending"
    if not approval and is_banned and ban_reason == REJECTED_APPROVAL_REASON:
        return "rejected"
    if is_banned:
        return "banned"
    if is_admin_role(role):
        return "admin"
    return "approved"
