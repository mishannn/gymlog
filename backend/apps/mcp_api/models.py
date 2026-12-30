"""MCP idempotency, confirmation and audit storage.

Tables mirror the Go backend schema (``idempotency_keys``, ``pending_actions``,
``mcp_audit``) while using Django ORM types and a user ForeignKey with the
same ``user_id`` column name so both ``user=`` and ``user_id=`` work.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


def public_uuid() -> str:
    return str(uuid.uuid4())


class IdempotencyKey(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mcp_idempotency_keys",
        db_column="user_id",
    )
    request_id = models.CharField(max_length=255)
    tool = models.CharField(max_length=100)
    response_json = models.TextField()
    created_at = models.BigIntegerField()

    class Meta:
        db_table = "idempotency_keys"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "request_id"],
                name="mcp_idempotency_user_request_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["user"], name="mcp_idem_user_idx"),
        ]


class PendingAction(models.Model):
    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mcp_pending_actions",
        db_column="user_id",
    )
    action = models.CharField(max_length=100)
    payload_json = models.TextField()
    expires_at = models.BigIntegerField()
    consumed_at = models.BigIntegerField(null=True, blank=True)

    class Meta:
        db_table = "pending_actions"
        indexes = [
            models.Index(fields=["user"], name="mcp_pending_user_idx"),
        ]


class McpAudit(models.Model):
    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mcp_audits",
        db_column="user_id",
    )
    client_id = models.CharField(max_length=2048, null=True, blank=True)
    tool = models.CharField(max_length=100)
    args_json = models.TextField()
    result_summary = models.TextField(null=True, blank=True)
    before_json = models.TextField(null=True, blank=True)
    after_json = models.TextField(null=True, blank=True)
    created_at = models.BigIntegerField()

    class Meta:
        db_table = "mcp_audit"
        indexes = [
            models.Index(fields=["user", "created_at"], name="mcp_audit_user_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.tool} {self.created_at}"
