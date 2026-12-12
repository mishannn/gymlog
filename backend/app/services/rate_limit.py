from __future__ import annotations

from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import RateLimit

MINUTE = 60 * 1000
HOUR = 60 * MINUTE
DAY = 24 * HOUR

RATE_LIMIT_WINDOWS = {
    "short": {"ms": 15 * MINUTE, "max": 5, "lock_ms": 15 * MINUTE},
    "medium": {"ms": HOUR, "max": 10, "lock_ms": HOUR},
    "long": {"ms": DAY, "max": 20, "lock_ms": DAY},
}


def _lock_duration(attempts15: int, attempts60: int, attempts1440: int) -> int:
    if attempts1440 >= RATE_LIMIT_WINDOWS["long"]["max"]:
        return RATE_LIMIT_WINDOWS["long"]["lock_ms"]
    if attempts60 >= RATE_LIMIT_WINDOWS["medium"]["max"]:
        return RATE_LIMIT_WINDOWS["medium"]["lock_ms"]
    if attempts15 >= RATE_LIMIT_WINDOWS["short"]["max"]:
        return RATE_LIMIT_WINDOWS["short"]["lock_ms"]
    return 0


async def check_rate_limit(session: AsyncSession, keys: list[str], now: int | None = None) -> dict:
    if not keys:
        return {"blocked": False, "retry_after": 0, "blocked_until": 0}
    now = now or int(__import__("time").time() * 1000)
    rows = (
        await session.execute(select(RateLimit.blocked_until).where(RateLimit.key.in_(keys)))
    ).scalars().all()
    blocked_until = max((int(value or 0) for value in rows), default=0)
    return {
        "blocked": blocked_until > now,
        "retry_after": max(1, (blocked_until - now + 999) // 1000) if blocked_until > now else 0,
        "blocked_until": blocked_until,
    }


async def record_rate_limit_hit(session: AsyncSession, keys: list[str], now: int | None = None) -> None:
    if not keys:
        return
    now = now or int(__import__("time").time() * 1000)
    cutoff15 = now - RATE_LIMIT_WINDOWS["short"]["ms"]
    cutoff60 = now - RATE_LIMIT_WINDOWS["medium"]["ms"]
    cutoff1440 = now - RATE_LIMIT_WINDOWS["long"]["ms"]
    dialect = session.get_bind().dialect.name
    insert = pg_insert if dialect == "postgresql" else sqlite_insert

    for key in keys:
        statement = insert(RateLimit).values(
            key=key,
            attempts15=1,
            window15_start=now,
            attempts60=1,
            window60_start=now,
            attempts1440=1,
            window1440_start=now,
            blocked_until=0,
            updated_at=now,
        )
        update = {
            "attempts15": case(
                (RateLimit.window15_start <= cutoff15, 1), else_=RateLimit.attempts15 + 1
            ),
            "window15_start": case(
                (RateLimit.window15_start <= cutoff15, now), else_=RateLimit.window15_start
            ),
            "attempts60": case(
                (RateLimit.window60_start <= cutoff60, 1), else_=RateLimit.attempts60 + 1
            ),
            "window60_start": case(
                (RateLimit.window60_start <= cutoff60, now), else_=RateLimit.window60_start
            ),
            "attempts1440": case(
                (RateLimit.window1440_start <= cutoff1440, 1),
                else_=RateLimit.attempts1440 + 1,
            ),
            "window1440_start": case(
                (RateLimit.window1440_start <= cutoff1440, now),
                else_=RateLimit.window1440_start,
            ),
            "updated_at": now,
        }
        statement = statement.on_conflict_do_update(index_elements=[RateLimit.key], set_=update).returning(
            RateLimit.attempts15,
            RateLimit.attempts60,
            RateLimit.attempts1440,
            RateLimit.blocked_until,
        )
        row = (await session.execute(statement)).first()
        if not row:
            continue
        duration = _lock_duration(row.attempts15, row.attempts60, row.attempts1440)
        if not duration:
            continue
        blocked_until = max(int(row.blocked_until or 0), now + duration)
        await session.execute(
            RateLimit.__table__.update()
            .where(RateLimit.key == key, RateLimit.blocked_until < blocked_until)
            .values(blocked_until=blocked_until)
        )


async def reset_rate_limit(session: AsyncSession, keys: list[str]) -> None:
    if not keys:
        return
    await session.execute(delete(RateLimit).where(RateLimit.key.in_(keys)))


def ip_rate_limit_key(scope: str, ip: str) -> str:
    return f"{scope}:ip:{ip}"


def email_rate_limit_key(scope: str, digest: str) -> str:
    return f"{scope}:email:{digest}"


def user_rate_limit_key(scope: str, digest: str) -> str:
    return f"{scope}:user:{digest}"


def token_rate_limit_key(scope: str, digest: str) -> str:
    return f"{scope}:token:{digest}"
