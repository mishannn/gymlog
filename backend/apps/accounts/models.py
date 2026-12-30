import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models


def public_uuid() -> str:
    return str(uuid.uuid4())


class UserManager(BaseUserManager):
    use_in_migrations = True

    def get_by_natural_key(self, username):
        return self.get(email=str(username).strip().lower())

    def create_user(self, email, password=None, **extra_fields):
        email = self.normalize_email(email).strip().lower()
        if not email:
            raise ValueError("Email is required")
        extra_fields.setdefault("name", "")
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("name", "Admin")
        extra_fields.setdefault("role", User.Role.ADMIN)
        user = self.create_user(email, password, **extra_fields)
        Approval.objects.update_or_create(
            user=user,
            defaults={"status": Approval.Status.APPROVED, "requested_at": 0, "reviewed_at": 0},
        )
        return user


class User(AbstractBaseUser):
    class Role(models.TextChoices):
        USER = "user", "User"
        ADMIN = "admin", "Admin"

    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=200)
    email_verified = models.BooleanField(default=False)
    image = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.USER)
    banned = models.BooleanField(default=False)
    ban_reason = models.TextField(blank=True, default="")
    ban_expires = models.DateTimeField(null=True, blank=True)
    password = models.CharField(max_length=255)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        db_table = "accounts_user"

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def get_full_name(self):
        return self.name

    def get_short_name(self):
        return self.name

    def set_password(self, raw_password):
        if raw_password is None:
            self.set_unusable_password()
            return
        from .hashers import GoArgon2idHasher

        hasher = GoArgon2idHasher()
        self.password = hasher.encode(raw_password, hasher.salt())

    def check_password(self, raw_password):
        from .hashers import verify_password_hash

        valid, needs_rehash = verify_password_hash(raw_password, self.password)
        if valid and needs_rehash:
            self.set_password(raw_password)
            self.save(update_fields=["password", "updated_at"])
        return valid

    @property
    def is_active(self):
        return not self.banned and self.approval_ok

    @property
    def approval_ok(self):
        try:
            approval = self.approval
        except Approval.DoesNotExist:
            return True
        return approval.status == Approval.Status.APPROVED

    @property
    def is_staff(self):
        return self.role == self.Role.ADMIN and self.is_active

    @property
    def is_superuser(self):
        return self.is_staff

    def has_perm(self, perm, obj=None):
        return self.is_staff

    def has_module_perms(self, app_label):
        return self.is_staff

    def __str__(self):
        return self.email


class Approval(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    user = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE, related_name="approval")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    requested_at = models.BigIntegerField()
    reviewed_at = models.BigIntegerField(null=True, blank=True)
    reviewed_by = models.CharField(max_length=64, blank=True, default="")
    note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "accounts_approval"


class Session(models.Model):
    """Cookie session. Only the SHA-256 hash of the raw token is stored."""

    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions", db_column="user_id")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    ip_address = models.CharField(max_length=100, blank=True, default="")
    user_agent = models.TextField(blank=True, default="")

    class Meta:
        db_table = "accounts_session"
        indexes = [models.Index(fields=["user"], name="accounts_session_user_idx")]


class RateLimit(models.Model):
    """Durable sliding-window rate limit state (15m / 1h / 24h)."""

    key = models.CharField(primary_key=True, max_length=255)
    attempts15 = models.IntegerField(default=0)
    window15_start = models.BigIntegerField(default=0)
    attempts60 = models.IntegerField(default=0)
    window60_start = models.BigIntegerField(default=0)
    attempts1440 = models.IntegerField(default=0)
    window1440_start = models.BigIntegerField(default=0)
    blocked_until = models.BigIntegerField(default=0)
    updated_at = models.BigIntegerField(default=0)

    class Meta:
        db_table = "accounts_rate_limit"
        indexes = [models.Index(fields=["blocked_until"], name="accounts_rate_blocked_idx")]


class AdminAudit(models.Model):
    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    actor_user_id = models.CharField(max_length=64, blank=True, default="")
    action = models.CharField(max_length=100)
    target_type = models.CharField(max_length=64)
    target_id = models.CharField(max_length=128, blank=True, default="")
    detail_json = models.TextField(null=True, blank=True)
    ip_address = models.CharField(max_length=100, blank=True, default="")
    created_at = models.BigIntegerField()

    class Meta:
        db_table = "accounts_admin_audit"
        indexes = [
            models.Index(fields=["created_at"], name="accounts_audit_created_idx"),
            models.Index(fields=["target_type", "target_id"], name="accounts_audit_target_idx"),
        ]
