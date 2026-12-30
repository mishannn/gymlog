import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


def uuid_str() -> str:
    return str(uuid.uuid4())


class OAuthClient(models.Model):
    id = models.CharField(max_length=128, primary_key=True, default=uuid_str, editable=False)
    client_id = models.CharField(max_length=2048, unique=True)
    client_secret = models.TextField(null=True, blank=True)
    client_discovery_id = models.CharField(max_length=2048, null=True, blank=True)
    disabled = models.BooleanField(default=False)
    skip_consent = models.BooleanField(default=False)
    enable_end_session = models.BooleanField(null=True, blank=True)
    subject_type = models.CharField(max_length=64, null=True, blank=True)
    scopes = models.JSONField(default=list, blank=True)
    client_credentials_scopes = models.JSONField(null=True, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="oauth_clients",
        db_column="user_id",
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    name = models.CharField(max_length=255, null=True, blank=True)
    uri = models.TextField(null=True, blank=True)
    icon = models.TextField(null=True, blank=True)
    contacts = models.JSONField(null=True, blank=True)
    tos = models.TextField(null=True, blank=True)
    policy = models.TextField(null=True, blank=True)
    software_id = models.CharField(max_length=255, null=True, blank=True)
    software_version = models.CharField(max_length=128, null=True, blank=True)
    software_statement = models.TextField(null=True, blank=True)
    redirect_uris = models.JSONField(default=list)
    post_logout_redirect_uris = models.JSONField(null=True, blank=True)
    backchannel_logout_uri = models.TextField(null=True, blank=True)
    backchannel_logout_session_required = models.BooleanField(null=True, blank=True)
    token_endpoint_auth_method = models.CharField(max_length=64, null=True, blank=True)
    application_type = models.CharField(max_length=64, null=True, blank=True)
    jwks = models.JSONField(null=True, blank=True)
    jwks_uri = models.TextField(null=True, blank=True)
    grant_types = models.JSONField(null=True, blank=True)
    response_types = models.JSONField(null=True, blank=True)
    require_pkce = models.BooleanField(default=True)
    dpop_bound_access_tokens = models.BooleanField(null=True, blank=True)
    reference_id = models.CharField(max_length=255, null=True, blank=True)
    metadata = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "oauth_client"
        indexes = [
            models.Index(fields=["client_discovery_id"], name="oauth_client_discovery_idx"),
        ]

    def __str__(self) -> str:
        return self.client_id


class OAuthResource(models.Model):
    id = models.CharField(max_length=128, primary_key=True, default=uuid_str, editable=False)
    identifier = models.CharField(max_length=2048, unique=True)
    name = models.CharField(max_length=255)
    access_token_ttl = models.IntegerField(null=True, blank=True)
    refresh_token_ttl = models.IntegerField(null=True, blank=True)
    signing_algorithm = models.CharField(max_length=32, null=True, blank=True)
    signing_key_id = models.CharField(max_length=128, null=True, blank=True)
    allowed_scopes = models.JSONField(null=True, blank=True)
    custom_claims = models.JSONField(null=True, blank=True)
    dpop_bound_access_tokens_required = models.BooleanField(null=True, blank=True)
    disabled = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    policy_version = models.IntegerField(null=True, blank=True)
    metadata = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "oauth_resource"

    def __str__(self) -> str:
        return self.identifier


class OAuthClientResource(models.Model):
    id = models.CharField(max_length=128, primary_key=True, default=uuid_str, editable=False)
    client = models.ForeignKey(
        OAuthClient,
        to_field="client_id",
        on_delete=models.CASCADE,
        related_name="resource_links",
        db_column="client_id",
    )
    resource = models.ForeignKey(
        OAuthResource,
        to_field="identifier",
        on_delete=models.CASCADE,
        related_name="client_links",
        db_column="resource_id",
    )
    metadata = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "oauth_client_resource"
        constraints = [
            models.UniqueConstraint(fields=["client", "resource"], name="oauth_client_resource_uniq"),
        ]


class OAuthRefreshToken(models.Model):
    id = models.CharField(max_length=128, primary_key=True, default=uuid_str, editable=False)
    token = models.CharField(max_length=128, unique=True)
    client_id = models.CharField(max_length=2048, db_index=True)
    session_id = models.CharField(max_length=255, null=True, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="oauth_refresh_tokens",
        db_column="user_id",
    )
    reference_id = models.CharField(max_length=255, null=True, blank=True)
    authorization_code_id = models.CharField(max_length=128, null=True, blank=True)
    resources = models.JSONField(null=True, blank=True)
    requested_user_info_claims = models.JSONField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(null=True, blank=True, default=timezone.now)
    revoked = models.DateTimeField(null=True, blank=True)
    rotated_at = models.DateTimeField(null=True, blank=True)
    rotation_replay_response = models.TextField(null=True, blank=True)
    rotation_replay_expires_at = models.DateTimeField(null=True, blank=True)
    auth_time = models.DateTimeField(null=True, blank=True)
    confirmation = models.JSONField(null=True, blank=True)
    scopes = models.JSONField(default=list)

    class Meta:
        db_table = "oauth_refresh_token"
        indexes = [
            models.Index(fields=["user", "client_id"], name="oauth_refresh_user_idx"),
        ]


class OAuthAccessToken(models.Model):
    id = models.CharField(max_length=128, primary_key=True)
    token = models.TextField(null=True, blank=True, unique=True)
    client_id = models.CharField(max_length=2048, db_index=True)
    session_id = models.CharField(max_length=255, null=True, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="oauth_access_tokens",
        db_column="user_id",
    )
    reference_id = models.CharField(max_length=255, null=True, blank=True)
    authorization_code_id = models.CharField(max_length=128, null=True, blank=True)
    resources = models.JSONField(null=True, blank=True)
    requested_user_info_claims = models.JSONField(null=True, blank=True)
    refresh = models.ForeignKey(
        OAuthRefreshToken,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="access_tokens",
        db_column="refresh_id",
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(null=True, blank=True, default=timezone.now)
    revoked = models.DateTimeField(null=True, blank=True)
    confirmation = models.JSONField(null=True, blank=True)
    scopes = models.JSONField(default=list)

    class Meta:
        db_table = "oauth_access_token"
        indexes = [
            models.Index(fields=["user", "client_id"], name="oauth_access_user_idx"),
        ]


class OAuthConsentNonce(models.Model):
    id = models.CharField(max_length=128, primary_key=True, default=uuid_str, editable=False)
    nonce = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        db_table = "oauth_consent_nonce"


class OAuthConsent(models.Model):
    id = models.CharField(max_length=128, primary_key=True, default=uuid_str, editable=False)
    client_id = models.CharField(max_length=2048, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="oauth_consents",
        db_column="user_id",
    )
    reference_id = models.CharField(max_length=255, null=True, blank=True)
    resources = models.JSONField(null=True, blank=True)
    requested_user_info_claims = models.JSONField(null=True, blank=True)
    scopes = models.JSONField(default=list)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "oauth_consent"
        indexes = [
            models.Index(fields=["user", "client_id"], name="oauth_consent_user_idx"),
        ]


class OAuthAuthorizationCode(models.Model):
    id = models.CharField(max_length=128, primary_key=True)
    client_id = models.CharField(max_length=2048, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="oauth_authorization_codes",
        db_column="user_id",
    )
    session_id = models.CharField(max_length=255, null=True, blank=True)
    redirect_uri = models.TextField()
    scopes = models.JSONField(default=list)
    resources = models.JSONField(null=True, blank=True)
    code_challenge = models.TextField()
    code_challenge_method = models.CharField(max_length=32, default="S256")
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "oauth_authorization_code"
        indexes = [
            models.Index(fields=["client_id", "created_at"], name="oauth_code_client_idx"),
        ]


class OAuthJWK(models.Model):
    id = models.CharField(max_length=128, primary_key=True)
    public_key = models.TextField()
    private_key = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    alg = models.CharField(max_length=32, null=True, blank=True)
    crv = models.CharField(max_length=32, null=True, blank=True)

    class Meta:
        db_table = "oauth_jwk"


# Short aliases matching the conceptual model names used in documentation/tests.
Resource = OAuthResource
RefreshToken = OAuthRefreshToken
AccessToken = OAuthAccessToken
Consent = OAuthConsent
ConsentNonce = OAuthConsentNonce
AuthorizationCode = OAuthAuthorizationCode
JWK = OAuthJWK
