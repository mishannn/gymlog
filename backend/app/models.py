"""SQLAlchemy models.

Table and column names intentionally follow the previous backend so a database
created by it can be reused after pointing ``DATABASE_URL`` at it. Password
hashes in ``account.password`` use Better Auth's scrypt format and are verified
for compatibility; new hashes are Argon2id and are rehashed on sign-in.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _ms() -> Mapped[int]:
    return mapped_column(BigInteger, nullable=False)


# --------------------------------------------------------------------- auth


class User(Base):
    __tablename__ = "user"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    email_verified: Mapped[bool] = mapped_column("emailVerified", Boolean, nullable=False, default=False)
    image: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column("createdAt", DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column("updatedAt", DateTime(timezone=True), nullable=False)
    role: Mapped[str | None] = mapped_column(Text)
    banned: Mapped[bool | None] = mapped_column(Boolean, default=False)
    ban_reason: Mapped[str | None] = mapped_column("banReason", Text)
    ban_expires: Mapped[datetime | None] = mapped_column("banExpires", DateTime(timezone=True))


class AuthSession(Base):
    __tablename__ = "session"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    expires_at: Mapped[datetime] = mapped_column("expiresAt", DateTime(timezone=True), nullable=False)
    token: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column("createdAt", DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column("updatedAt", DateTime(timezone=True), nullable=False)
    ip_address: Mapped[str | None] = mapped_column("ipAddress", Text)
    user_agent: Mapped[str | None] = mapped_column("userAgent", Text)
    user_id: Mapped[str] = mapped_column(
        "userId", Text, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    impersonated_by: Mapped[str | None] = mapped_column("impersonatedBy", Text)

    __table_args__ = (Index("session_userId_idx", "userId"),)


class AuthAccount(Base):
    __tablename__ = "account"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    account_id: Mapped[str] = mapped_column("accountId", Text, nullable=False)
    provider_id: Mapped[str] = mapped_column("providerId", Text, nullable=False)
    user_id: Mapped[str] = mapped_column(
        "userId", Text, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    access_token: Mapped[str | None] = mapped_column("accessToken", Text)
    refresh_token: Mapped[str | None] = mapped_column("refreshToken", Text)
    id_token: Mapped[str | None] = mapped_column("idToken", Text)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(
        "accessTokenExpiresAt", DateTime(timezone=True)
    )
    refresh_token_expires_at: Mapped[datetime | None] = mapped_column(
        "refreshTokenExpiresAt", DateTime(timezone=True)
    )
    scope: Mapped[str | None] = mapped_column(Text)
    password: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column("createdAt", DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column("updatedAt", DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("account_userId_idx", "userId"),)


class Verification(Base):
    __tablename__ = "verification"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    identifier: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column("expiresAt", DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column("createdAt", DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column("updatedAt", DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("verification_identifier_idx", "identifier"),)


class Jwk(Base):
    __tablename__ = "jwks"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    public_key: Mapped[str] = mapped_column("publicKey", Text, nullable=False)
    private_key: Mapped[str] = mapped_column("privateKey", Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column("createdAt", DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column("expiresAt", DateTime(timezone=True))
    alg: Mapped[str | None] = mapped_column(Text)
    crv: Mapped[str | None] = mapped_column(Text)


class OauthClient(Base):
    __tablename__ = "oauthClient"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    client_id: Mapped[str] = mapped_column("clientId", Text, nullable=False, unique=True)
    client_secret: Mapped[str | None] = mapped_column("clientSecret", Text)
    client_discovery_id: Mapped[str | None] = mapped_column("clientDiscoveryId", Text)
    disabled: Mapped[bool | None] = mapped_column(Boolean, default=False)
    skip_consent: Mapped[bool | None] = mapped_column("skipConsent", Boolean)
    enable_end_session: Mapped[bool | None] = mapped_column("enableEndSession", Boolean)
    subject_type: Mapped[str | None] = mapped_column("subjectType", Text)
    scopes: Mapped[list[str] | None] = mapped_column(JSON)
    client_credentials_scopes: Mapped[list[str] | None] = mapped_column("clientCredentialsScopes", JSON)
    user_id: Mapped[str | None] = mapped_column(
        "userId", Text, ForeignKey("user.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime | None] = mapped_column("createdAt", DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column("updatedAt", DateTime(timezone=True))
    name: Mapped[str | None] = mapped_column(Text)
    uri: Mapped[str | None] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(Text)
    contacts: Mapped[list[str] | None] = mapped_column(JSON)
    tos: Mapped[str | None] = mapped_column(Text)
    policy: Mapped[str | None] = mapped_column(Text)
    software_id: Mapped[str | None] = mapped_column("softwareId", Text)
    software_version: Mapped[str | None] = mapped_column("softwareVersion", Text)
    software_statement: Mapped[str | None] = mapped_column("softwareStatement", Text)
    redirect_uris: Mapped[list[str]] = mapped_column("redirectUris", JSON, nullable=False)
    post_logout_redirect_uris: Mapped[list[str] | None] = mapped_column("postLogoutRedirectUris", JSON)
    backchannel_logout_uri: Mapped[str | None] = mapped_column("backchannelLogoutUri", Text)
    backchannel_logout_session_required: Mapped[bool | None] = mapped_column(
        "backchannelLogoutSessionRequired", Boolean
    )
    token_endpoint_auth_method: Mapped[str | None] = mapped_column("tokenEndpointAuthMethod", Text)
    application_type: Mapped[str | None] = mapped_column("applicationType", Text)
    jwks: Mapped[dict | None] = mapped_column(JSON)
    jwks_uri: Mapped[str | None] = mapped_column("jwksUri", Text)
    grant_types: Mapped[list[str] | None] = mapped_column("grantTypes", JSON)
    response_types: Mapped[list[str] | None] = mapped_column("responseTypes", JSON)
    require_pkce: Mapped[bool | None] = mapped_column("requirePKCE", Boolean)
    dpop_bound_access_tokens: Mapped[bool | None] = mapped_column("dpopBoundAccessTokens", Boolean)
    reference_id: Mapped[str | None] = mapped_column("referenceId", Text)
    meta: Mapped[dict | None] = mapped_column("metadata", JSON)

    __table_args__ = (Index("oauthClient_userId_idx", "userId"),)


class OauthResource(Base):
    __tablename__ = "oauthResource"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    identifier: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    access_token_ttl: Mapped[int | None] = mapped_column("accessTokenTtl", Integer)
    refresh_token_ttl: Mapped[int | None] = mapped_column("refreshTokenTtl", Integer)
    signing_algorithm: Mapped[str | None] = mapped_column("signingAlgorithm", Text)
    signing_key_id: Mapped[str | None] = mapped_column("signingKeyId", Text)
    allowed_scopes: Mapped[list[str] | None] = mapped_column("allowedScopes", JSON)
    custom_claims: Mapped[dict | None] = mapped_column("customClaims", JSON)
    dpop_bound_access_tokens_required: Mapped[bool | None] = mapped_column(
        "dpopBoundAccessTokensRequired", Boolean
    )
    disabled: Mapped[bool | None] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime | None] = mapped_column("createdAt", DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column("updatedAt", DateTime(timezone=True))
    policy_version: Mapped[int | None] = mapped_column("policyVersion", Integer)
    meta: Mapped[dict | None] = mapped_column("metadata", JSON)


class OauthClientResource(Base):
    __tablename__ = "oauthClientResource"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    client_id: Mapped[str] = mapped_column(
        "clientId", Text, ForeignKey("oauthClient.clientId", ondelete="CASCADE"), nullable=False
    )
    resource_id: Mapped[str] = mapped_column(
        "resourceId", Text, ForeignKey("oauthResource.identifier", ondelete="CASCADE"), nullable=False
    )
    meta: Mapped[dict | None] = mapped_column("metadata", JSON)
    created_at: Mapped[datetime | None] = mapped_column("createdAt", DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("clientId", "resourceId", name="oauthClientResource_clientId_resourceId_uidx"),
    )


class OauthRefreshToken(Base):
    __tablename__ = "oauthRefreshToken"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    token: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    client_id: Mapped[str] = mapped_column(
        "clientId", Text, ForeignKey("oauthClient.clientId", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str | None] = mapped_column(
        "sessionId", Text, ForeignKey("session.id", ondelete="SET NULL")
    )
    user_id: Mapped[str] = mapped_column(
        "userId", Text, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    reference_id: Mapped[str | None] = mapped_column("referenceId", Text)
    authorization_code_id: Mapped[str | None] = mapped_column("authorizationCodeId", Text)
    resources: Mapped[list[str] | None] = mapped_column(JSON)
    requested_user_info_claims: Mapped[list[str] | None] = mapped_column("requestedUserInfoClaims", JSON)
    expires_at: Mapped[datetime | None] = mapped_column("expiresAt", DateTime(timezone=True))
    created_at: Mapped[datetime | None] = mapped_column("createdAt", DateTime(timezone=True))
    revoked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rotated_at: Mapped[datetime | None] = mapped_column("rotatedAt", DateTime(timezone=True))
    rotation_replay_response: Mapped[str | None] = mapped_column("rotationReplayResponse", Text)
    rotation_replay_expires_at: Mapped[datetime | None] = mapped_column(
        "rotationReplayExpiresAt", DateTime(timezone=True)
    )
    auth_time: Mapped[datetime | None] = mapped_column("authTime", DateTime(timezone=True))
    confirmation: Mapped[dict | None] = mapped_column(JSON)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)


class OauthAccessToken(Base):
    __tablename__ = "oauthAccessToken"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    token: Mapped[str | None] = mapped_column(Text, unique=True)
    client_id: Mapped[str] = mapped_column(
        "clientId", Text, ForeignKey("oauthClient.clientId", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str | None] = mapped_column(
        "sessionId", Text, ForeignKey("session.id", ondelete="SET NULL")
    )
    user_id: Mapped[str | None] = mapped_column(
        "userId", Text, ForeignKey("user.id", ondelete="CASCADE")
    )
    reference_id: Mapped[str | None] = mapped_column("referenceId", Text)
    authorization_code_id: Mapped[str | None] = mapped_column("authorizationCodeId", Text)
    resources: Mapped[list[str] | None] = mapped_column(JSON)
    requested_user_info_claims: Mapped[list[str] | None] = mapped_column("requestedUserInfoClaims", JSON)
    refresh_id: Mapped[str | None] = mapped_column(
        "refreshId", Text, ForeignKey("oauthRefreshToken.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime | None] = mapped_column("expiresAt", DateTime(timezone=True))
    created_at: Mapped[datetime | None] = mapped_column("createdAt", DateTime(timezone=True))
    revoked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmation: Mapped[dict | None] = mapped_column(JSON)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)


class OauthConsent(Base):
    __tablename__ = "oauthConsent"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    client_id: Mapped[str] = mapped_column(
        "clientId", Text, ForeignKey("oauthClient.clientId", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str | None] = mapped_column(
        "userId", Text, ForeignKey("user.id", ondelete="CASCADE")
    )
    reference_id: Mapped[str | None] = mapped_column("referenceId", Text)
    resources: Mapped[list[str] | None] = mapped_column(JSON)
    requested_user_info_claims: Mapped[list[str] | None] = mapped_column("requestedUserInfoClaims", JSON)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime | None] = mapped_column("createdAt", DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column("updatedAt", DateTime(timezone=True))

    __table_args__ = (
        Index("oauthConsent_clientId_idx", "clientId"),
        Index("oauthConsent_userId_idx", "userId"),
    )


class OauthClientAssertion(Base):
    __tablename__ = "oauthClientAssertion"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    expires_at: Mapped[datetime] = mapped_column("expiresAt", DateTime(timezone=True), nullable=False)


class OauthAuthorizationCode(Base):
    """Short-lived, single-use PKCE authorization code."""

    __tablename__ = "oauth_authorization_codes"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # SHA-256 of the code
    client_id: Mapped[str] = mapped_column(
        "clientId", Text, ForeignKey("oauthClient.clientId", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        "userId", Text, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str | None] = mapped_column(
        "sessionId", Text, ForeignKey("session.id", ondelete="SET NULL")
    )
    redirect_uri: Mapped[str] = mapped_column("redirectUri", Text, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    resources: Mapped[list[str] | None] = mapped_column(JSON)
    code_challenge: Mapped[str] = mapped_column("codeChallenge", Text, nullable=False)
    code_challenge_method: Mapped[str] = mapped_column("codeChallengeMethod", Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column("expiresAt", DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column("createdAt", DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column("consumedAt", DateTime(timezone=True))


# ------------------------------------------------------------------- domain


class MuscleGroup(Base):
    __tablename__ = "muscle_groups"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    label_ru: Mapped[str] = mapped_column("label_ru", Text, nullable=False)
    label_en: Mapped[str] = mapped_column("label_en", Text, nullable=False)
    hint_ru: Mapped[str | None] = mapped_column("hint_ru", Text)
    sort_order: Mapped[int] = mapped_column("sort_order", Integer, nullable=False, default=0)
    growth_base: Mapped[int | None] = mapped_column("growth_base", Integer)
    size_weight: Mapped[float | None] = mapped_column("size_weight", Float)


class Equipment(Base):
    __tablename__ = "equipment"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    label_ru: Mapped[str] = mapped_column("label_ru", Text, nullable=False)
    label_en: Mapped[str] = mapped_column("label_en", Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column("sort_order", Integer, nullable=False, default=0)


class ExerciseCategory(Base):
    __tablename__ = "exercise_categories"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    label_ru: Mapped[str] = mapped_column("label_ru", Text, nullable=False)
    label_en: Mapped[str] = mapped_column("label_en", Text, nullable=False)
    sort_order: Mapped[int] = mapped_column("sort_order", Integer, nullable=False, default=0)


class ExerciseTarget(Base):
    __tablename__ = "exercise_targets"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    label_ru: Mapped[str] = mapped_column("label_ru", Text, nullable=False)
    label_en: Mapped[str] = mapped_column("label_en", Text, nullable=False)


class Exercise(Base):
    __tablename__ = "exercises"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str | None] = mapped_column("dataset_id", Text)
    owner_id: Mapped[str | None] = mapped_column("owner_id", Text)
    name_en: Mapped[str] = mapped_column("name_en", Text, nullable=False)
    name_ru: Mapped[str] = mapped_column("name_ru", Text, nullable=False)
    search_text: Mapped[str] = mapped_column("search_text", Text, nullable=False)
    primary_muscle_group_id: Mapped[str] = mapped_column(
        "primary_muscle_group_id", Text, ForeignKey("muscle_groups.id"), nullable=False
    )
    equipment_id: Mapped[str] = mapped_column(
        "equipment_id", Text, ForeignKey("equipment.id"), nullable=False
    )
    category_id: Mapped[str] = mapped_column(
        "category_id", Text, ForeignKey("exercise_categories.id"), nullable=False
    )
    target_id: Mapped[str | None] = mapped_column(
        "target_id", Text, ForeignKey("exercise_targets.id")
    )
    instructions_ru: Mapped[str | None] = mapped_column("instructions_ru", Text)
    media_url: Mapped[str | None] = mapped_column("media_url", Text)
    attribution: Mapped[str | None] = mapped_column(Text)
    is_custom: Mapped[bool] = mapped_column("is_custom", Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column("is_active", Boolean, nullable=False, default=True)
    created_at: Mapped[int] = mapped_column("created_at", BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column("updated_at", BigInteger, nullable=False)

    __table_args__ = (
        Index("exercises_primary_group_idx", "primary_muscle_group_id"),
        Index("exercises_equipment_idx", "equipment_id"),
        Index("exercises_category_idx", "category_id"),
        Index("exercises_owner_idx", "owner_id"),
        Index("exercises_dataset_id_uidx", "dataset_id", unique=True),
    )


class ExerciseSecondaryMuscleGroup(Base):
    __tablename__ = "exercise_secondary_muscle_groups"

    exercise_id: Mapped[str] = mapped_column(
        "exercise_id", Text, ForeignKey("exercises.id", ondelete="CASCADE"), primary_key=True
    )
    muscle_group_id: Mapped[str] = mapped_column(
        "muscle_group_id", Text, ForeignKey("muscle_groups.id"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ExerciseAlias(Base):
    __tablename__ = "exercise_aliases"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    exercise_id: Mapped[str] = mapped_column(
        "exercise_id", Text, ForeignKey("exercises.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_alias: Mapped[str] = mapped_column("normalized_alias", Text, nullable=False)
    locale: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[str | None] = mapped_column("user_id", Text)
    source: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index("exercise_aliases_exercise_idx", "exercise_id"),
        Index("exercise_aliases_normalized_idx", "normalized_alias"),
        Index(
            "exercise_aliases_unique_idx",
            "exercise_id",
            "normalized_alias",
            "user_id",
            unique=True,
        ),
    )


class Workout(Base):
    __tablename__ = "workouts"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column("user_id", Text, nullable=False)
    date: Mapped[str] = mapped_column(Text, nullable=False)
    start_time: Mapped[str | None] = mapped_column("start_time", Text)
    end_time: Mapped[str | None] = mapped_column("end_time", Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column("created_at", BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column("updated_at", BigInteger, nullable=False)
    deleted_at: Mapped[int | None] = mapped_column("deleted_at", BigInteger)
    source: Mapped[str] = mapped_column(Text, nullable=False, default="web")

    __table_args__ = (
        Index("workouts_user_date_idx", "user_id", "date"),
        Index("workouts_user_updated_idx", "user_id", "updated_at"),
    )


class WorkoutExercise(Base):
    __tablename__ = "workout_exercises"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    workout_id: Mapped[str] = mapped_column(
        "workout_id", Text, ForeignKey("workouts.id", ondelete="CASCADE"), nullable=False
    )
    exercise_id: Mapped[str] = mapped_column(
        "exercise_id", Text, ForeignKey("exercises.id"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[int] = mapped_column("created_at", BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column("updated_at", BigInteger, nullable=False)

    __table_args__ = (
        Index("workout_exercises_workout_idx", "workout_id"),
        Index("workout_exercises_exercise_idx", "exercise_id"),
        Index("workout_exercises_unique_idx", "workout_id", "exercise_id", unique=True),
    )


class SetEntry(Base):
    __tablename__ = "sets"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    workout_id: Mapped[str] = mapped_column(
        "workout_id", Text, ForeignKey("workouts.id", ondelete="CASCADE"), nullable=False
    )
    exercise_id: Mapped[str] = mapped_column(
        "exercise_id", Text, ForeignKey("exercises.id"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    weight_kg: Mapped[float] = mapped_column("weight_kg", Float, nullable=False)
    reps: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[int] = mapped_column("created_at", BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column("updated_at", BigInteger, nullable=False)
    deleted_at: Mapped[int | None] = mapped_column("deleted_at", BigInteger)

    __table_args__ = (
        Index("sets_workout_idx", "workout_id"),
        Index("sets_exercise_idx", "exercise_id"),
        Index("sets_workout_exercise_idx", "workout_id", "exercise_id"),
    )


class UserProfile(Base):
    __tablename__ = "user_profiles"

    user_id: Mapped[str] = mapped_column("user_id", Text, primary_key=True)
    timezone: Mapped[str] = mapped_column(Text, nullable=False, default="Europe/Moscow")
    units: Mapped[str] = mapped_column(Text, nullable=False, default="metric")
    experience: Mapped[str] = mapped_column(Text, nullable=False, default="intermediate")
    mode: Mapped[str] = mapped_column(Text, nullable=False, default="growth")
    days_per_week: Mapped[int] = mapped_column("days_per_week", Integer, nullable=False, default=4)
    focus_groups: Mapped[str] = mapped_column("focus_groups", Text, nullable=False, default="[]")
    created_at: Mapped[int] = mapped_column("created_at", BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column("updated_at", BigInteger, nullable=False)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    user_id: Mapped[str] = mapped_column("user_id", Text, primary_key=True)
    request_id: Mapped[str] = mapped_column("request_id", Text, primary_key=True)
    tool: Mapped[str] = mapped_column(Text, nullable=False)
    response_json: Mapped[str] = mapped_column("response_json", Text, nullable=False)
    created_at: Mapped[int] = mapped_column("created_at", BigInteger, nullable=False)


class PendingAction(Base):
    __tablename__ = "pending_actions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column("user_id", Text, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str] = mapped_column("payload_json", Text, nullable=False)
    expires_at: Mapped[int] = mapped_column("expires_at", BigInteger, nullable=False)
    consumed_at: Mapped[int | None] = mapped_column("consumed_at", BigInteger)


class McpAudit(Base):
    __tablename__ = "mcp_audit"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column("user_id", Text, nullable=False)
    client_id: Mapped[str | None] = mapped_column("client_id", Text)
    tool: Mapped[str] = mapped_column(Text, nullable=False)
    args_json: Mapped[str] = mapped_column("args_json", Text, nullable=False)
    result_summary: Mapped[str | None] = mapped_column("result_summary", Text)
    before_json: Mapped[str | None] = mapped_column("before_json", Text)
    after_json: Mapped[str | None] = mapped_column("after_json", Text)
    created_at: Mapped[int] = mapped_column("created_at", BigInteger, nullable=False)

    __table_args__ = (Index("mcp_audit_user_created_idx", "user_id", "created_at"),)


class UserApproval(Base):
    __tablename__ = "user_approval"

    user_id: Mapped[str] = mapped_column("user_id", Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    requested_at: Mapped[int] = mapped_column("requested_at", BigInteger, nullable=False)
    reviewed_at: Mapped[int | None] = mapped_column("reviewed_at", BigInteger)
    reviewed_by: Mapped[str | None] = mapped_column("reviewed_by", Text)
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("user_approval_status_idx", "status"),)


class RateLimit(Base):
    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    attempts15: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window15_start: Mapped[int] = mapped_column("window15_start", BigInteger, nullable=False, default=0)
    attempts60: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window60_start: Mapped[int] = mapped_column("window60_start", BigInteger, nullable=False, default=0)
    attempts1440: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window1440_start: Mapped[int] = mapped_column(
        "window1440_start", BigInteger, nullable=False, default=0
    )
    blocked_until: Mapped[int] = mapped_column("blocked_until", BigInteger, nullable=False, default=0)
    updated_at: Mapped[int] = mapped_column("updated_at", BigInteger, nullable=False)

    __table_args__ = (Index("rate_limits_blocked_idx", "blocked_until"),)


class AdminAudit(Base):
    __tablename__ = "admin_audit"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    actor_user_id: Mapped[str | None] = mapped_column("actor_user_id", Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column("target_type", Text, nullable=False)
    target_id: Mapped[str | None] = mapped_column("target_id", Text)
    detail_json: Mapped[str | None] = mapped_column("detail_json", Text)
    ip_address: Mapped[str | None] = mapped_column("ip_address", Text)
    created_at: Mapped[int] = mapped_column("created_at", BigInteger, nullable=False)

    __table_args__ = (
        Index("admin_audit_created_idx", "created_at"),
        Index("admin_audit_target_idx", "target_type", "target_id"),
    )
