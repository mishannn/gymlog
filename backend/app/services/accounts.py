from __future__ import annotations

import hashlib
import hmac
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Request
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..approval import PENDING_APPROVAL_REASON, REJECTED_APPROVAL_REASON
from ..config import Settings, get_settings
from ..models import (
    AuthAccount,
    AuthSession,
    OauthAccessToken,
    OauthAuthorizationCode,
    OauthConsent,
    OauthRefreshToken,
    User,
    UserApproval,
)
from ..security import client_ip, sha256_hex

# OWASP's minimal Argon2id configuration. FastAPI Cloud's Nano instances have
# 0.1 CPU, so the library defaults (64 MiB, t=3, p=4) make sign-in take seconds.
# Existing hashes with stronger parameters still verify and are rehashed.
_password_hash = PasswordHash(
    (Argon2Hasher(memory_cost=19456, time_cost=2, parallelism=1),)
)


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def _verify_legacy_scrypt(password: str, stored: str) -> bool:
    """Better Auth used ``salt:hex`` scrypt(N=16384, r=16, p=1, dkLen=64)."""
    try:
        salt, expected = stored.split(":", 1)
        key = hashlib.scrypt(
            unicodedata.normalize("NFKC", password).encode("utf-8"),
            salt=salt.encode("utf-8"),
            n=16384,
            r=16,
            p=1,
            dklen=64,
            maxmem=128 * 16384 * 16 * 2,
        )
        return hmac.compare_digest(key.hex(), expected)
    except (ValueError, TypeError):
        return False


def verify_password(password: str, stored: str | None) -> tuple[bool, bool]:
    """Return ``(valid, needs_rehash)`` and accept legacy Better Auth hashes."""
    if not stored:
        return False, False
    if stored.startswith("$argon2"):
        try:
            valid, updated = _password_hash.verify_and_update(password, stored)
            return valid, bool(valid and updated and updated != stored)
        except Exception:
            return False, False
    valid = _verify_legacy_scrypt(password, stored)
    return valid, valid


def now_utc() -> datetime:
    return datetime.now(UTC)


def now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    return (
        await session.execute(select(User).where(func.lower(User.email) == email.strip().lower()))
    ).scalar_one_or_none()


async def get_user(session: AsyncSession, user_id: str) -> User | None:
    return await session.get(User, user_id)


async def get_login_record(
    session: AsyncSession, email: str
) -> tuple[User | None, AuthAccount | None, str | None]:
    """Load everything sign-in needs in one round trip."""
    row = (
        await session.execute(
            select(User, AuthAccount, UserApproval.status)
            .outerjoin(
                AuthAccount,
                and_(
                    AuthAccount.user_id == User.id,
                    AuthAccount.provider_id == "credential",
                ),
            )
            .outerjoin(UserApproval, UserApproval.user_id == User.id)
            .where(func.lower(User.email) == email.strip().lower())
            .limit(1)
        )
    ).first()
    if row is None:
        return None, None, None
    return row[0], row[1], row[2]


async def get_auth_account(session: AsyncSession, user_id: str) -> AuthAccount | None:
    return (
        await session.execute(
            select(AuthAccount)
            .where(AuthAccount.user_id == user_id, AuthAccount.provider_id == "credential")
            .limit(1)
        )
    ).scalar_one_or_none()


async def set_password(session: AsyncSession, user_id: str, password: str) -> None:
    account = await get_auth_account(session, user_id)
    now = now_utc()
    if account:
        account.password = hash_password(password)
        account.updated_at = now
    else:
        session.add(
            AuthAccount(
                id=str(uuid.uuid4()),
                account_id=user_id,
                provider_id="credential",
                user_id=user_id,
                password=hash_password(password),
                created_at=now,
                updated_at=now,
            )
        )


async def approval_status(session: AsyncSession, user_id: str) -> str | None:
    row = await session.get(UserApproval, user_id)
    return row.status if row else None


async def user_may_sign_in(session: AsyncSession, user: User) -> bool:
    if user.banned:
        return False
    approval = await approval_status(session, user.id)
    return approval in (None, "approved")


async def create_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    name: str,
    role: str = "user",
    approved: bool = False,
    reviewer_id: str | None = None,
) -> User:
    normalized = email.strip().lower()
    existing = await get_user_by_email(session, normalized)
    if existing:
        # Equalize timing with the successful path and avoid account enumeration.
        hash_password(password)
        raise ValueError("USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL")

    now = now_utc()
    user_id = str(uuid.uuid4())
    user = User(
        id=user_id,
        name=name,
        email=normalized,
        email_verified=False,
        created_at=now,
        updated_at=now,
        role=role,
        banned=not approved,
        ban_reason=None if approved else PENDING_APPROVAL_REASON,
        ban_expires=None,
    )
    session.add(user)
    await session.flush()
    session.add(
        AuthAccount(
            id=str(uuid.uuid4()),
            account_id=user_id,
            provider_id="credential",
            user_id=user_id,
            password=hash_password(password),
            created_at=now,
            updated_at=now,
        )
    )
    if approved:
        session.add(
            UserApproval(
                user_id=user_id,
                status="approved",
                requested_at=now_ms(),
                reviewed_at=now_ms(),
                reviewed_by=reviewer_id,
            )
        )
    else:
        session.add(
            UserApproval(
                user_id=user_id,
                status="pending",
                requested_at=now_ms(),
            )
        )
    await session.flush()
    return user


async def approve_user(session: AsyncSession, user_id: str, reviewer_id: str) -> None:
    now_ms_value = now_ms()
    approval = await session.get(UserApproval, user_id)
    if approval is None:
        approval = UserApproval(
            user_id=user_id,
            status="approved",
            requested_at=now_ms_value,
            reviewed_at=now_ms_value,
            reviewed_by=reviewer_id,
        )
        session.add(approval)
    else:
        approval.status = "approved"
        approval.reviewed_at = now_ms_value
        approval.reviewed_by = reviewer_id
    user = await session.get(User, user_id)
    if user:
        user.banned = False
        user.ban_reason = None
        user.ban_expires = None
        user.updated_at = now_utc()


async def reject_user(
    session: AsyncSession, user_id: str, reviewer_id: str, note: str | None = None
) -> None:
    now_ms_value = now_ms()
    approval = await session.get(UserApproval, user_id)
    if approval is None:
        approval = UserApproval(
            user_id=user_id,
            status="rejected",
            requested_at=now_ms_value,
            reviewed_at=now_ms_value,
            reviewed_by=reviewer_id,
            note=note,
        )
        session.add(approval)
    else:
        approval.status = "rejected"
        approval.reviewed_at = now_ms_value
        approval.reviewed_by = reviewer_id
        if note:
            approval.note = note
    user = await session.get(User, user_id)
    if user:
        user.banned = True
        user.ban_reason = REJECTED_APPROVAL_REASON
        user.ban_expires = None
        user.updated_at = now_utc()
    await revoke_user_access(session, user_id)


async def count_active_admins(session: AsyncSession) -> int:
    return int(
        (
            await session.execute(
                select(func.count()).select_from(User).where(
                    User.role.like("%admin%"), User.banned.is_(False)
                )
            )
        ).scalar_one()
        or 0
    )


async def revoke_user_oauth_grants(session: AsyncSession, user_id: str) -> None:
    await session.execute(delete(OauthAccessToken).where(OauthAccessToken.user_id == user_id))
    await session.execute(delete(OauthRefreshToken).where(OauthRefreshToken.user_id == user_id))
    await session.execute(delete(OauthConsent).where(OauthConsent.user_id == user_id))
    await session.execute(
        delete(OauthAuthorizationCode).where(OauthAuthorizationCode.user_id == user_id)
    )


async def revoke_user_access(session: AsyncSession, user_id: str) -> None:
    await session.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
    await revoke_user_oauth_grants(session, user_id)


async def create_session(
    session: AsyncSession, user: User, request: Request | None = None, settings: Settings | None = None
) -> str:
    settings = settings or get_settings()
    raw_token = __import__("secrets").token_urlsafe(32)
    now = now_utc()
    session.add(
        AuthSession(
            id=str(uuid.uuid4()),
            expires_at=now + timedelta(seconds=settings.session_ttl_seconds),
            token=sha256_hex(raw_token),
            created_at=now,
            updated_at=now,
            ip_address=client_ip(request) if request else None,
            user_agent=(request.headers.get("user-agent") if request else None),
            user_id=user.id,
        )
    )
    return raw_token


async def get_session(session: AsyncSession, raw_token: str | None) -> AuthSession | None:
    if not raw_token:
        return None
    row = (
        await session.execute(
            select(AuthSession).where(AuthSession.token == sha256_hex(raw_token)).limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if expires <= now_utc():
        await session.delete(row)
        return None
    return row


async def delete_session(session: AsyncSession, raw_token: str | None) -> None:
    if not raw_token:
        return
    await session.execute(delete(AuthSession).where(AuthSession.token == sha256_hex(raw_token)))


async def get_session_user(session: AsyncSession, raw_token: str | None) -> tuple[AuthSession, User] | None:
    if not raw_token:
        return None
    row = (
        await session.execute(
            select(AuthSession, User)
            .join(User, User.id == AuthSession.user_id)
            .where(AuthSession.token == sha256_hex(raw_token))
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    auth_session, user = row
    expires = auth_session.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if expires <= now_utc():
        await session.delete(auth_session)
        return None
    return auth_session, user


def public_user(user: User, approval: str | None = None) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role or "user",
        "banned": bool(user.banned),
        "banReason": user.ban_reason,
        "approvalStatus": approval
        or ("approved" if not user.banned else ("rejected" if user.ban_reason == REJECTED_APPROVAL_REASON else "pending")),
        "createdAt": int(user.created_at.timestamp() * 1000) if user.created_at else None,
    }
