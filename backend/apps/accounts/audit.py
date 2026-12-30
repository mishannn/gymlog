"""Admin audit trail (no passwords or tokens are ever stored)."""

from __future__ import annotations

import json

from django.db import transaction

from apps.common.timeutil import now_ms

from .models import AdminAudit, User


def record_admin_audit(
    *,
    actor_user_id: str | None,
    action: str,
    target_type: str,
    target_id: str | None = None,
    detail: dict | None = None,
    ip_address: str | None = None,
) -> AdminAudit:
    detail_json = None
    if detail is not None:
        detail_json = json.dumps(detail, ensure_ascii=False, separators=(",", ":"))
    return AdminAudit.objects.create(
        actor_user_id=str(actor_user_id or ""),
        action=action,
        target_type=target_type,
        target_id=str(target_id or ""),
        detail_json=detail_json,
        ip_address=str(ip_address or "")[:100],
        created_at=now_ms(),
    )


def scrub_admin_audit_for_user(user_id: str) -> int:
    """Remove personal data tied to a deleted user from existing audit rows."""
    from django.db.models import Q

    return AdminAudit.objects.filter(
        Q(actor_user_id=user_id) | Q(target_type="user", target_id=user_id)
    ).update(actor_user_id="", target_id="", detail_json=None, ip_address="")


def format_detail(detail_json: str | None) -> str | None:
    if not detail_json:
        return None
    try:
        parsed = json.loads(detail_json)
    except (TypeError, ValueError):
        return str(detail_json)[:180]
    if not isinstance(parsed, dict):
        return str(detail_json)[:180]
    parts = []
    for key, value in parsed.items():
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        elif value is None:
            rendered = "null"
        elif isinstance(value, (dict, list)):
            rendered = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        else:
            rendered = str(value)
        parts.append(f"{key}={rendered}")
    return " · ".join(parts)[:180]


def admin_audit_rows(limit: int = 200) -> list[dict]:
    rows = list(AdminAudit.objects.order_by("-created_at")[:limit])
    actor_ids = {row.actor_user_id for row in rows if row.actor_user_id}
    actors = {}
    if actor_ids:
        actors = {
            user.id: user.email
            for user in User.objects.filter(id__in=actor_ids).only("id", "email")
        }
    result = []
    for row in rows:
        result.append(
            {
                "id": row.id,
                "actor_email": actors.get(row.actor_user_id) if row.actor_user_id else None,
                "actor_user_id": row.actor_user_id or None,
                "action": row.action,
                "target_type": row.target_type,
                "target_id": row.target_id or None,
                "detail": format_detail(row.detail_json),
                "ip_address": row.ip_address or None,
                "created_at": row.created_at,
            }
        )
    return result


def admin_audit_rows_for_target(target_type: str, target_id: str, limit: int = 200) -> list[dict]:
    rows = list(
        AdminAudit.objects.filter(target_type=target_type, target_id=target_id).order_by("-created_at")[:limit]
    )
    actor_ids = {row.actor_user_id for row in rows if row.actor_user_id}
    actors = {}
    if actor_ids:
        actors = {
            user.id: user.email
            for user in User.objects.filter(id__in=actor_ids).only("id", "email")
        }
    return [
        {
            "id": row.id,
            "actor_email": actors.get(row.actor_user_id) if row.actor_user_id else None,
            "actor_user_id": row.actor_user_id or None,
            "action": row.action,
            "target_type": row.target_type,
            "target_id": row.target_id or None,
            "detail": format_detail(row.detail_json),
            "ip_address": row.ip_address or None,
            "created_at": row.created_at,
        }
        for row in rows
    ]
