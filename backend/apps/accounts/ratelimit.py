"""Durable database-backed rate limiting, ported from the Go backend."""

from __future__ import annotations

from dataclasses import dataclass

from django.db import IntegrityError, transaction

from apps.common.timeutil import now_ms as _now_ms

from .models import RateLimit

RL_MINUTE = 60 * 1000
RL_HOUR = 60 * RL_MINUTE
RL_DAY = 24 * RL_HOUR


class _Window:
    __slots__ = ("ms", "max_attempts", "lock_ms")

    def __init__(self, ms: int, max_attempts: int, lock_ms: int):
        self.ms = ms
        self.max_attempts = max_attempts
        self.lock_ms = lock_ms


def short_window() -> _Window:
    return _Window(15 * RL_MINUTE, 5, 15 * RL_MINUTE)


def medium_window() -> _Window:
    return _Window(RL_HOUR, 10, RL_HOUR)


def long_window() -> _Window:
    return _Window(RL_DAY, 20, RL_DAY)


def lock_duration(attempts15: int, attempts60: int, attempts1440: int) -> int:
    if attempts1440 >= long_window().max_attempts:
        return long_window().lock_ms
    if attempts60 >= medium_window().max_attempts:
        return medium_window().lock_ms
    if attempts15 >= short_window().max_attempts:
        return short_window().lock_ms
    return 0


@dataclass
class Check:
    blocked: bool = False
    retry_after: int = 0
    blocked_until: int = 0


def ip_key(scope: str, ip: str) -> str:
    return f"{scope}:ip:{ip}"


def email_key(scope: str, digest: str) -> str:
    return f"{scope}:email:{digest}"


def user_key(scope: str, digest: str) -> str:
    return f"{scope}:user:{digest}"


def token_key(scope: str, digest: str) -> str:
    return f"{scope}:token:{digest}"


def check(keys: list[str], now: int = 0) -> Check:
    if not keys:
        return Check()
    if not now:
        now = _now_ms()
    blocked_until = 0
    for key in keys:
        row = RateLimit.objects.filter(key=key).only("blocked_until").first()
        if row is None:
            continue
        if row.blocked_until > blocked_until:
            blocked_until = row.blocked_until
    if blocked_until > now:
        retry = (blocked_until - now + 999) // 1000
        if retry < 1:
            retry = 1
        return Check(blocked=True, retry_after=retry, blocked_until=blocked_until)
    return Check(blocked=False, blocked_until=blocked_until)


def record_hit(keys: list[str], now: int = 0) -> None:
    if not keys:
        return
    if not now:
        now = _now_ms()
    cutoff15 = now - short_window().ms
    cutoff60 = now - medium_window().ms
    cutoff1440 = now - long_window().ms
    for key in keys:
        with transaction.atomic():
            row = RateLimit.objects.select_for_update().filter(key=key).first()
            if row is None:
                try:
                    RateLimit.objects.create(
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
                except IntegrityError:
                    row = RateLimit.objects.select_for_update().filter(key=key).first()
                else:
                    # First hit never locks (1/5, 1/10, 1/20).
                    continue
            if row is None:
                continue
            if row.window15_start <= cutoff15:
                row.attempts15 = 1
                row.window15_start = now
            else:
                row.attempts15 += 1
            if row.window60_start <= cutoff60:
                row.attempts60 = 1
                row.window60_start = now
            else:
                row.attempts60 += 1
            if row.window1440_start <= cutoff1440:
                row.attempts1440 = 1
                row.window1440_start = now
            else:
                row.attempts1440 += 1
            row.updated_at = now
            duration = lock_duration(row.attempts15, row.attempts60, row.attempts1440)
            previous_blocked = row.blocked_until
            if duration > 0:
                blocked = max(previous_blocked, now + duration)
                if blocked > previous_blocked:
                    row.blocked_until = blocked
            RateLimit.objects.filter(pk=row.pk).update(
                attempts15=row.attempts15,
                window15_start=row.window15_start,
                attempts60=row.attempts60,
                window60_start=row.window60_start,
                attempts1440=row.attempts1440,
                window1440_start=row.window1440_start,
                blocked_until=row.blocked_until,
                updated_at=row.updated_at,
            )


def reset(keys: list[str]) -> None:
    if not keys:
        return
    RateLimit.objects.filter(key__in=list(keys)).delete()


class RateLimitService:
    """Thin service wrapper for dependency injection and tests."""

    def check(self, keys, now=0):
        return check(list(keys), now)

    def record_hit(self, keys, now=0):
        return record_hit(list(keys), now)

    def reset(self, keys):
        return reset(list(keys))

    @staticmethod
    def ip_key(scope, ip):
        return ip_key(scope, ip)

    @staticmethod
    def email_key(scope, digest):
        return email_key(scope, digest)

    @staticmethod
    def user_key(scope, digest):
        return user_key(scope, digest)

    @staticmethod
    def token_key(scope, digest):
        return token_key(scope, digest)


Service = RateLimitService


IPKey = ip_key
EmailKey = email_key
UserKey = user_key
TokenKey = token_key
