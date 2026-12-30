"""Account domain services: users, approvals, sessions, roles, deletion."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.common.errors import HTTPError
from apps.common.timeutil import now_ms

from . import cleanup
from .audit import record_admin_audit, scrub_admin_audit_for_user
from .hashers import hash_password_value, verify_password_hash
from .models import AdminAudit, Approval, Session, User, public_uuid
from .security import new_token, sha256_hex

PENDING_APPROVAL_REASON = "Pending administrator approval."
REJECTED_APPROVAL_REASON = "Registration rejected."
DEFAULT_BAN_REASON = "Banned by administrator."


class UserAlreadyExists(Exception):
    def __init__(self, message: str = "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL"):
        super().__init__(message)
        self.code = "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL"


ErrUserExists = UserAlreadyExists


class UserNotFound(LookupError):
    pass


def normalize_email(email: str | None) -> str:
    return str(email or "").strip().lower()


def hash_password(password: str) -> str:
    return hash_password_value(password)


def verify_password(password: str | None, stored: str | None) -> tuple[bool, bool]:
    return verify_password_hash(password or "", stored)


def get_user_by_email(email: str | None) -> User | None:
    normalized = normalize_email(email)
    if not normalized:
        return None
    return User.objects.filter(email=normalized).first()


def get_user_by_id(user_id: str | None) -> User | None:
    if not user_id:
        return None
    return User.objects.filter(pk=str(user_id)).first()


def get_auth_account(user_id: str) -> User | None:
    """Credential accounts are embedded in the custom User row."""
    user = get_user_by_id(user_id)
    if user is None or not user.password:
        return None
    return user


def get_auth_password(user_id: str) -> str | None:
    user = get_user_by_id(user_id)
    if user is None:
        return None
    return user.password or None


def approval_status(user_id: str) -> str:
    value = (
        Approval.objects.filter(user_id=str(user_id))
        .values_list("status", flat=True)
        .first()
    )
    return value or ""


def get_login_record(email: str | None):
    user = get_user_by_email(email)
    if user is None:
        return None, None, ""
    return user, (user.password or None), approval_status(user.id)


def user_may_sign_in(user) -> bool:
    if isinstance(user, str):
        user = get_user_by_id(user)
    if user is None:
        return False
    if user.banned:
        return False
    status = approval_status(user.id)
    return status in ("", "approved")


def set_password(user_or_id, password: str) -> User:
    user = user_or_id if isinstance(user_or_id, User) else get_user_by_id(str(user_or_id))
    if user is None:
        raise UserNotFound("User not found")
    user.password = hash_password(password)
    user.save(update_fields=["password", "updated_at"])
    return user


def update_password_hash(user_or_id, password: str) -> User:
    return set_password(user_or_id, password)


def create_user(
    email: str,
    password: str,
    name: str,
    role: str = "user",
    approved: bool = True,
    reviewer_id: str | None = None,
) -> User:
    normalized = normalize_email(email)
    if not normalized:
        raise HTTPError(400, "INVALID_INPUT", "Email is required.")
    if get_user_by_email(normalized) is not None:
        # Mirror Go's timing equalisation for existing accounts.
        hash_password(password)
        raise UserAlreadyExists()
    nowms = now_ms()
    hashed = hash_password(password)
    role = role or "user"
    banned = not approved
    ban_reason = "" if approved else PENDING_APPROVAL_REASON
    with transaction.atomic():
        try:
            user = User.objects.create(
                id=public_uuid(),
                email=normalized,
                name=name,
                password=hashed,
                role=role,
                banned=banned,
                ban_reason=ban_reason,
                email_verified=False,
            )
        except IntegrityError as exc:
            # A concurrent registration won the unique-email race.
            raise UserAlreadyExists() from exc
        if approved:
            Approval.objects.create(
                user=user,
                status=Approval.Status.APPROVED,
                requested_at=nowms,
                reviewed_at=nowms,
                reviewed_by=str(reviewer_id) if reviewer_id else "",
                note="",
            )
        else:
            Approval.objects.create(
                user=user,
                status=Approval.Status.PENDING,
                requested_at=nowms,
                reviewed_at=None,
                reviewed_by="",
                note="",
            )
    return user


def approve_user(user_id: str, reviewer_id: str | None) -> User:
    user = get_user_by_id(user_id)
    if user is None:
        raise UserNotFound("User not found")
    nowms = now_ms()
    reviewer = str(reviewer_id or "")
    with transaction.atomic():
        approval = Approval.objects.filter(user_id=user.id).first()
        if approval is None:
            Approval.objects.create(
                user=user,
                status=Approval.Status.APPROVED,
                requested_at=nowms,
                reviewed_at=nowms,
                reviewed_by=reviewer,
                note="",
            )
        else:
            approval.status = Approval.Status.APPROVED
            approval.reviewed_at = nowms
            approval.reviewed_by = reviewer
            approval.save(update_fields=["status", "reviewed_at", "reviewed_by"])
        user.banned = False
        user.ban_reason = ""
        user.ban_expires = None
        user.save(update_fields=["banned", "ban_reason", "ban_expires", "updated_at"])
    return user


def reject_user(user_id: str, reviewer_id: str | None, note: str | None = None) -> User:
    user = get_user_by_id(user_id)
    if user is None:
        raise UserNotFound("User not found")
    nowms = now_ms()
    reviewer = str(reviewer_id or "")
    with transaction.atomic():
        approval = Approval.objects.filter(user_id=user.id).first()
        if approval is None:
            Approval.objects.create(
                user=user,
                status=Approval.Status.REJECTED,
                requested_at=nowms,
                reviewed_at=nowms,
                reviewed_by=reviewer,
                note=note or "",
            )
        else:
            approval.status = Approval.Status.REJECTED
            approval.reviewed_at = nowms
            approval.reviewed_by = reviewer
            if note:
                approval.note = note
            approval.save(update_fields=["status", "reviewed_at", "reviewed_by", "note"])
        user.banned = True
        user.ban_reason = REJECTED_APPROVAL_REASON
        user.ban_expires = None
        user.save(update_fields=["banned", "ban_reason", "ban_expires", "updated_at"])
        revoke_user_access(user.id)
    return user


def is_admin_role(role: str | None) -> bool:
    if not role:
        return False
    return any(part.strip() == "admin" for part in str(role).split(","))


def _is_active_admin_row(user: User, approval: str | None) -> bool:
    return (
        is_admin_role(user.role)
        and not user.banned
        and (approval or "") in ("", "approved")
    )


def count_active_admins() -> int:
    candidates = list(
        User.objects.filter(role__contains="admin", banned=False).only("id", "role")
    )
    if not candidates:
        return 0
    statuses = {
        row.user_id: row.status or ""
        for row in Approval.objects.filter(
            user_id__in=[user.id for user in candidates]
        ).only("user_id", "status")
    }
    return sum(
        1 for user in candidates if _is_active_admin_row(user, statuses.get(user.id, ""))
    )


def _locked_active_admin_ids() -> set[str]:
    """Lock admin rows and return ids of currently active administrators."""
    rows = list(
        User.objects.select_for_update()
        .filter(role__contains="admin")
        .order_by("pk")
    )
    active_candidates = [row for row in rows if is_admin_role(row.role) and not row.banned]
    if not active_candidates:
        return set()
    statuses = {
        value.user_id: value.status or ""
        for value in Approval.objects.filter(
            user_id__in=[row.id for row in active_candidates]
        ).only("user_id", "status")
    }
    return {
        row.id
        for row in active_candidates
        if _is_active_admin_row(row, statuses.get(row.id, ""))
    }


def user_state(
    role: str | None,
    banned: bool = False,
    ban_reason: str | None = "",
    approval: str = "",
    *,
    approval_status_value: str | None = None,
) -> str:
    if approval_status_value is not None:
        approval = approval_status_value
    if approval == "pending":
        return "pending"
    if approval == "rejected":
        return "rejected"
    if approval == "" and banned and ban_reason == PENDING_APPROVAL_REASON:
        return "pending"
    if approval == "" and banned and ban_reason == REJECTED_APPROVAL_REASON:
        return "rejected"
    if banned:
        return "banned"
    if is_admin_role(role):
        return "admin"
    return "approved"


def state_for_user(user: User, approval: str | None = None) -> str:
    if approval is None:
        approval = approval_status(user.id)
    return user_state(user.role, user.banned, user.ban_reason, approval or "")


def _created_ms(user: User):
    if not user.created_at:
        return None
    return int(user.created_at.timestamp() * 1000)


def public_user(user: User, approval: str | None = None, *, approval_status_value: str | None = None) -> dict:
    if approval is None:
        approval = approval_status_value if approval_status_value is not None else approval_status(user.id)
    appr = approval or ""
    if not appr:
        if not user.banned:
            appr = "approved"
        elif user.ban_reason == REJECTED_APPROVAL_REASON:
            appr = "rejected"
        else:
            appr = "pending"
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role or "user",
        "banned": bool(user.banned),
        "banReason": user.ban_reason if user.ban_reason else None,
        "approvalStatus": appr,
        "createdAt": _created_ms(user),
    }


def initials(name: str, email: str) -> str:
    words = (name or "").split()
    out = ""
    for word in words[:2]:
        if word:
            out += word[0].upper()
    if not out:
        if email:
            return email[0].upper()
        return "?"
    return out


def _approvals_map(user_ids) -> dict[str, Approval]:
    return {row.user_id: row for row in Approval.objects.filter(user_id__in=list(user_ids))}


def admin_user_view(user: User, approval: Approval | str | None = None) -> dict:
    approval_row: Approval | None = None
    if isinstance(approval, Approval):
        approval_row = approval
    elif approval is None:
        approval_row = Approval.objects.filter(user_id=user.id).first()
    approval_text = ""
    if approval_row is not None:
        approval_text = approval_row.status or ""
    elif isinstance(approval, str):
        approval_text = approval
    state = user_state(user.role, user.banned, user.ban_reason, approval_text)
    requested_at = None
    reviewed_at = None
    approval_status_value = None
    if approval_row is not None:
        if approval_row.requested_at:
            requested_at = approval_row.requested_at
        if approval_row.reviewed_at is not None:
            reviewed_at = approval_row.reviewed_at
        if approval_row.status:
            approval_status_value = approval_row.status
    elif approval_text:
        approval_status_value = approval_text
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role or "user",
        "banned": bool(user.banned),
        "ban_reason": user.ban_reason if user.ban_reason else None,
        "created_at": _created_ms(user),
        "state": state,
        "approval_status": approval_status_value,
        "requested_at": requested_at,
        "reviewed_at": reviewed_at,
        "initials": initials(user.name, user.email),
    }


def admin_user_rows(q: str = "", limit: int = 0) -> list[dict]:
    queryset = User.objects.all().order_by("-created_at")
    q = (q or "").strip()
    if q:
        queryset = queryset.filter(Q(email__icontains=q) | Q(name__icontains=q))
    if limit and limit > 0:
        queryset = queryset[:limit]
    users = list(queryset)
    approvals = _approvals_map(user.id for user in users)
    return [admin_user_view(user, approvals.get(user.id)) for user in users]


def list_users() -> list[dict]:
    return admin_user_rows("", 0)


def pending_users(limit: int = 10) -> list[dict]:
    queryset = (
        User.objects.filter(
            Q(approval__status=Approval.Status.PENDING)
            | Q(approval__isnull=True, banned=True, ban_reason=PENDING_APPROVAL_REASON)
        )
        .order_by("-created_at")
    )
    if limit and limit > 0:
        queryset = queryset[:limit]
    users = list(queryset)
    approvals = _approvals_map(user.id for user in users)
    return [admin_user_view(user, approvals.get(user.id)) for user in users]


def user_by_id_view(user_id: str) -> dict | None:
    user = get_user_by_id(user_id)
    if user is None:
        return None
    return admin_user_view(user)


def dashboard_counts() -> dict:
    users = User.objects.count()
    pending = User.objects.filter(
        Q(approval__status=Approval.Status.PENDING)
        | Q(approval__isnull=True, banned=True, ban_reason=PENDING_APPROVAL_REASON)
    ).count()
    active = User.objects.filter(banned=False).count()
    admins = count_active_admins()
    banned = (
        User.objects.filter(banned=True)
        .exclude(ban_reason=PENDING_APPROVAL_REASON)
        .filter(Q(approval__isnull=True) | Q(approval__status=Approval.Status.APPROVED))
        .count()
    )
    return {
        "users": users,
        "pending": pending,
        "active": active,
        "admins": admins,
        "banned": banned,
    }


def _resolve_actor(actor) -> User:
    if actor is None:
        raise HTTPError(403, "FORBIDDEN", "The admin role is required.")
    if isinstance(actor, User):
        resolved = actor
    else:
        resolved = get_user_by_id(str(getattr(actor, "id", actor)))
        if resolved is None:
            raise UserNotFound("User not found")
    if not is_admin_role(resolved.role) or not user_may_sign_in(resolved):
        raise HTTPError(403, "FORBIDDEN", "The admin role is required.")
    return resolved


def _lock_target(target_id: str) -> User:
    target = (
        User.objects.select_for_update()
        .filter(pk=str(target_id))
        .first()
    )
    if target is None:
        raise HTTPError(404, "NOT_FOUND", "User not found.")
    return target


def _require_locked_actor(actor_user: User, active_ids: set[str]) -> None:
    if actor_user.id not in active_ids:
        raise HTTPError(403, "FORBIDDEN", "The admin role is required.")


def set_role(actor, target_id: str, role: str, ip_address: str | None = None) -> dict:
    if role not in ("admin", "user"):
        raise HTTPError(400, "INVALID_INPUT", "role must be admin or user.")
    actor_user = _resolve_actor(actor)
    with transaction.atomic():
        active_ids = _locked_active_admin_ids()
        _require_locked_actor(actor_user, active_ids)
        target = _lock_target(target_id)
        if role == "user" and is_admin_role(target.role):
            if target.id == actor_user.id:
                raise HTTPError(400, "FORBIDDEN", "You cannot remove your own admin role.")
            if len(active_ids) <= 1:
                raise HTTPError(400, "FORBIDDEN", "The last active administrator is protected.")
        target.role = role
        target.save(update_fields=["role", "updated_at"])
        record_admin_audit(
            actor_user_id=actor_user.id,
            action="user.role",
            target_type="user",
            target_id=target.id,
            detail={"role": role},
            ip_address=ip_address,
        )
    refreshed = get_user_by_id(target.id)
    return admin_user_view(refreshed)


def ban_user(
    actor,
    target_id: str,
    reason: str | None = None,
    ip_address: str | None = None,
    *,
    default_reason: str = DEFAULT_BAN_REASON,
) -> dict:
    actor_user = _resolve_actor(actor)
    trimmed = (reason or "").strip()
    new_reason = trimmed[:200] if trimmed else default_reason
    with transaction.atomic():
        active_ids = _locked_active_admin_ids()
        _require_locked_actor(actor_user, active_ids)
        target = _lock_target(target_id)
        if target.id == actor_user.id:
            raise HTTPError(400, "FORBIDDEN", "You cannot ban your own account.")
        if is_admin_role(target.role) and len(active_ids) <= 1:
            raise HTTPError(400, "FORBIDDEN", "The last active administrator is protected.")
        target.banned = True
        target.ban_reason = new_reason
        target.ban_expires = None
        target.save(update_fields=["banned", "ban_reason", "ban_expires", "updated_at"])
        revoke_user_access(target.id)
        detail = {"reason": trimmed[:200]} if trimmed else None
        record_admin_audit(
            actor_user_id=actor_user.id,
            action="user.ban",
            target_type="user",
            target_id=target.id,
            detail=detail,
            ip_address=ip_address,
        )
    refreshed = get_user_by_id(target.id)
    return admin_user_view(refreshed)


def unban_user(actor, target_id: str, ip_address: str | None = None) -> dict:
    actor_user = _resolve_actor(actor)
    with transaction.atomic():
        active_ids = _locked_active_admin_ids()
        _require_locked_actor(actor_user, active_ids)
        target = _lock_target(target_id)
        approval = approval_status(target.id)
        if approval in ("pending", "rejected"):
            raise HTTPError(409, "INVALID_INPUT", "A pending registration must be approved through the admin panel.")
        target.banned = False
        target.ban_reason = ""
        target.ban_expires = None
        target.save(update_fields=["banned", "ban_reason", "ban_expires", "updated_at"])
        record_admin_audit(
            actor_user_id=actor_user.id,
            action="user.unban",
            target_type="user",
            target_id=target.id,
            detail=None,
            ip_address=ip_address,
        )
    refreshed = get_user_by_id(target.id)
    return admin_user_view(refreshed)


_UNSET = object()


def admin_update_user(
    actor,
    target_id: str,
    *,
    role=_UNSET,
    banned=_UNSET,
    ban_reason=None,
    banReason=_UNSET,
    ip_address: str | None = None,
) -> dict:
    """JSON-admin style PATCH implementation with validation and audit."""
    if ban_reason is None and banReason is not _UNSET:
        ban_reason = banReason
    role_provided = role is not _UNSET and role is not None
    role_value = None
    if role_provided:
        if not isinstance(role, str):
            raise HTTPError(400, "INVALID_INPUT", "role must be admin or user.")
        role_value = role
        if role_value not in ("admin", "user"):
            raise HTTPError(400, "INVALID_INPUT", "role must be admin or user.")
    banned_provided = banned is not _UNSET and banned is not None
    banned_value = False
    if banned_provided:
        if not isinstance(banned, bool):
            raise HTTPError(400, "INVALID_INPUT", "banned must be a boolean.")
        banned_value = banned
    actor_user = _resolve_actor(actor)
    with transaction.atomic():
        active_ids = _locked_active_admin_ids()
        _require_locked_actor(actor_user, active_ids)
        target = _lock_target(target_id)
        approval = approval_status(target.id)
        if role_provided and role_value == "user" and is_admin_role(target.role):
            if target.id == actor_user.id:
                raise HTTPError(400, "FORBIDDEN", "You cannot remove your own admin role.")
            if len(active_ids) <= 1:
                raise HTTPError(400, "FORBIDDEN", "The last active administrator is protected.")
        if banned_provided and banned_value:
            if target.id == actor_user.id:
                raise HTTPError(400, "FORBIDDEN", "You cannot ban your own account.")
            if is_admin_role(target.role) and len(active_ids) <= 1:
                raise HTTPError(400, "FORBIDDEN", "The last active administrator is protected.")
        if banned_provided and not banned_value and approval in ("pending", "rejected"):
            raise HTTPError(409, "INVALID_INPUT", "A pending registration must be approved through the admin panel.")
        if role_provided:
            target.role = role_value
            target.save(update_fields=["role", "updated_at"])
        if banned_provided and banned_value:
            reason = DEFAULT_BAN_REASON
            if isinstance(ban_reason, str) and ban_reason.strip():
                reason = ban_reason.strip()[:500]
            target.banned = True
            target.ban_reason = reason
            target.ban_expires = None
            target.save(update_fields=["banned", "ban_reason", "ban_expires", "updated_at"])
            revoke_user_access(target.id)
        elif banned_provided and not banned_value:
            target.banned = False
            target.ban_reason = ""
            target.ban_expires = None
            target.save(update_fields=["banned", "ban_reason", "ban_expires", "updated_at"])
        if role_provided:
            action = "user.role"
        elif banned_provided:
            action = "user.ban" if banned_value else "user.unban"
        else:
            action = "user.update"
        detail = {}
        if role_provided:
            detail["role"] = role_value
        if banned_provided:
            detail["banned"] = banned_value
        record_admin_audit(
            actor_user_id=actor_user.id,
            action=action,
            target_type="user",
            target_id=target.id,
            detail=detail or None,
            ip_address=ip_address,
        )
    refreshed = get_user_by_id(target.id)
    return admin_user_view(refreshed)


# ----- Sessions -----

def _session_ttl() -> int:
    try:
        ttl = int(getattr(settings, "SESSION_TTL_SECONDS", 7 * 24 * 60 * 60))
    except (TypeError, ValueError):
        ttl = 7 * 24 * 60 * 60
    return ttl if ttl > 0 else 7 * 24 * 60 * 60


def create_session(user: User, ip_address: str = "", user_agent: str = "") -> str:
    raw_token = new_token(32)
    now = timezone.now()
    Session.objects.create(
        id=public_uuid(),
        user=user,
        token_hash=sha256_hex(raw_token),
        expires_at=now + timedelta(seconds=_session_ttl()),
        ip_address=str(ip_address or "")[:100],
        user_agent=str(user_agent or ""),
    )
    return raw_token


def get_session(raw_token: str | None) -> Session | None:
    if not raw_token:
        return None
    session = Session.objects.filter(token_hash=sha256_hex(raw_token)).first()
    if session is None:
        return None
    if session.expires_at <= timezone.now():
        Session.objects.filter(pk=session.pk).delete()
        return None
    return session


def get_session_user(raw_token: str | None):
    if not raw_token:
        return None, None
    session = get_session(raw_token)
    if session is None:
        return None, None
    user = User.objects.filter(pk=session.user_id).first()
    if user is None:
        Session.objects.filter(pk=session.pk).delete()
        return None, None
    return session, user


def delete_session(raw_token: str | None) -> None:
    if not raw_token:
        return
    Session.objects.filter(token_hash=sha256_hex(raw_token)).delete()


def delete_session_by_id(session_id: str | None) -> None:
    if session_id:
        Session.objects.filter(pk=session_id).delete()


def delete_user_sessions(user_id: str) -> None:
    Session.objects.filter(user_id=str(user_id)).delete()


def delete_user_sessions_except(user_id: str, session_id: str | None) -> None:
    queryset = Session.objects.filter(user_id=str(user_id))
    if session_id:
        queryset = queryset.exclude(pk=session_id)
    queryset.delete()


def revoke_user_oauth_grants(user_id: str) -> None:
    cleanup.revoke_user_oauth_grants(str(user_id))


def revoke_user_access(user_id: str) -> None:
    delete_user_sessions(user_id)
    revoke_user_oauth_grants(user_id)


def rotate_session_after_password_change(
    user_id: str,
    current_session_id: str | None,
    new_password: str,
    ip_address: str = "",
    user_agent: str = "",
) -> str:
    user = get_user_by_id(user_id)
    if user is None:
        raise UserNotFound("User not found")
    with transaction.atomic():
        update_password_hash(user, new_password)
        delete_user_sessions_except(user.id, current_session_id)
        revoke_user_oauth_grants(user.id)
        delete_session_by_id(current_session_id)
        return create_session(user, ip_address, user_agent)


# ----- Deletion -----

def delete_user_data(
    user_id: str,
    actor_user_id: str | None = None,
    action: str = "account.delete",
    ip_address: str | None = None,
) -> bool:
    uid = str(user_id)
    with transaction.atomic():
        cleanup.cleanup_user_domain_data(uid)
        Approval.objects.filter(user_id=uid).delete()
        Session.objects.filter(user_id=uid).delete()
        scrub_admin_audit_for_user(uid)
        record_admin_audit(
            actor_user_id=actor_user_id,
            action=action,
            target_type="user",
            target_id=uid,
            detail=None,
            ip_address=ip_address,
        )
        User.objects.filter(pk=uid).delete()
    return True


def register_cleanup_hook(hook) -> None:
    cleanup.register_cleanup_hook(hook)


def unregister_cleanup_hook(hook) -> None:
    cleanup.unregister_cleanup_hook(hook)


__all__ = [
    "AdminAudit",
    "Approval",
    "DEFAULT_BAN_REASON",
    "ErrUserExists",
    "PENDING_APPROVAL_REASON",
    "REJECTED_APPROVAL_REASON",
    "Session",
    "UserAlreadyExists",
    "UserNotFound",
    "admin_update_user",
    "admin_user_rows",
    "admin_user_view",
    "approval_status",
    "approve_user",
    "ban_user",
    "count_active_admins",
    "create_session",
    "create_user",
    "dashboard_counts",
    "delete_session",
    "delete_user_data",
    "delete_user_sessions",
    "delete_user_sessions_except",
    "get_auth_account",
    "get_auth_password",
    "get_login_record",
    "get_session",
    "get_session_user",
    "get_user_by_email",
    "get_user_by_id",
    "hash_password",
    "is_admin_role",
    "normalize_email",
    "pending_users",
    "public_user",
    "register_cleanup_hook",
    "reject_user",
    "revoke_user_access",
    "revoke_user_oauth_grants",
    "rotate_session_after_password_change",
    "set_password",
    "set_role",
    "state_for_user",
    "unban_user",
    "update_password_hash",
    "user_by_id_view",
    "user_may_sign_in",
    "user_state",
    "verify_password",
]
