from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import AdminAudit


async def record_admin_audit(
    session: AsyncSession,
    *,
    actor_user_id: str | None = None,
    action: str,
    target_type: str,
    target_id: str | None = None,
    detail: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    """Never pass passwords, cookies, bootstrap tokens or OAuth tokens here."""
    session.add(
        AdminAudit(
            id=str(uuid.uuid4()),
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail_json=json.dumps(detail, ensure_ascii=False) if detail else None,
            ip_address=ip_address,
            created_at=int(__import__("time").time() * 1000),
        )
    )
