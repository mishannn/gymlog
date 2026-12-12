from __future__ import annotations

import uuid

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    AdminAudit,
    AuthAccount,
    AuthSession,
    Exercise,
    ExerciseAlias,
    ExerciseSecondaryMuscleGroup,
    IdempotencyKey,
    McpAudit,
    OauthAccessToken,
    OauthAuthorizationCode,
    OauthConsent,
    OauthRefreshToken,
    PendingAction,
    SetEntry,
    User,
    UserApproval,
    UserProfile,
    Workout,
    WorkoutExercise,
)

DELETE_AUDIT_ACTIONS = ("account.delete", "user.delete")


async def delete_user_data(
    session: AsyncSession,
    user_id: str,
    *,
    actor_user_id: str,
    action: str,
    ip_address: str | None = None,
) -> None:
    """Permanently remove an account and every row that belongs to it.

    Runs in the caller's transaction. Audit rows that mention the user are
    scrubbed first; the deletion entry itself contains no email or password.
    """
    workout_ids = select(Workout.id).where(Workout.user_id == user_id)
    exercise_ids = select(Exercise.id).where(Exercise.owner_id == user_id)

    await session.execute(delete(SetEntry).where(SetEntry.workout_id.in_(workout_ids)))
    await session.execute(
        delete(WorkoutExercise).where(WorkoutExercise.workout_id.in_(workout_ids))
    )
    await session.execute(delete(Workout).where(Workout.user_id == user_id))
    await session.execute(
        delete(ExerciseAlias).where(
            or_(
                ExerciseAlias.user_id == user_id,
                ExerciseAlias.exercise_id.in_(exercise_ids),
            )
        )
    )
    await session.execute(
        delete(ExerciseSecondaryMuscleGroup).where(
            ExerciseSecondaryMuscleGroup.exercise_id.in_(exercise_ids)
        )
    )
    await session.execute(delete(Exercise).where(Exercise.owner_id == user_id))
    await session.execute(delete(UserProfile).where(UserProfile.user_id == user_id))
    await session.execute(delete(IdempotencyKey).where(IdempotencyKey.user_id == user_id))
    await session.execute(delete(PendingAction).where(PendingAction.user_id == user_id))
    await session.execute(delete(McpAudit).where(McpAudit.user_id == user_id))
    await session.execute(delete(UserApproval).where(UserApproval.user_id == user_id))
    await session.execute(delete(OauthAccessToken).where(OauthAccessToken.user_id == user_id))
    await session.execute(delete(OauthRefreshToken).where(OauthRefreshToken.user_id == user_id))
    await session.execute(delete(OauthConsent).where(OauthConsent.user_id == user_id))
    await session.execute(
        delete(OauthAuthorizationCode).where(OauthAuthorizationCode.user_id == user_id)
    )
    await session.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
    await session.execute(delete(AuthAccount).where(AuthAccount.user_id == user_id))

    await session.execute(
        update(AdminAudit)
        .where(
            or_(
                AdminAudit.actor_user_id == user_id,
                (AdminAudit.target_type == "user") & (AdminAudit.target_id == user_id),
            )
        )
        .values(actor_user_id=None, target_id=None, detail_json=None, ip_address=None)
    )
    session.add(
        AdminAudit(
            id=str(uuid.uuid4()),
            actor_user_id=actor_user_id,
            action=action,
            target_type="user",
            target_id=user_id,
            detail_json=None,
            ip_address=ip_address,
            created_at=int(__import__("time").time() * 1000),
        )
    )
    await session.execute(delete(User).where(User.id == user_id))
