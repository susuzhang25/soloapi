from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class Workspace(models.Model):
    TYPE_CHOICES = [
        ("official", "Official"),
        ("personal", "Personal"),
        ("developer", "Developer"),
        ("team", "Team"),
        ("organization", "Organization"),
    ]
    STATUS_CHOICES = [
        ("active", "Active"),
        ("suspended", "Suspended"),
        ("archived", "Archived"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=150, unique=True)
    type = models.CharField(max_length=32, choices=TYPE_CHOICES)
    owner_account = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="owned_workspaces",
    )
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="active")
    settings = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspaces"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["type", "status"], name="workspace_type_status_idx"),
            models.Index(fields=["owner_account", "type"], name="workspace_owner_type_idx"),
        ]

    def __str__(self) -> str:
        return self.name


class WorkspaceMember(models.Model):
    ROLE_CHOICES = [
        ("owner", "Owner"),
        ("admin", "Admin"),
        ("developer", "Developer"),
        ("viewer", "Viewer"),
    ]
    STATUS_CHOICES = [
        ("active", "Active"),
        ("invited", "Invited"),
        ("removed", "Removed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="members")
    account = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="workspace_memberships",
    )
    role = models.CharField(max_length=32, choices=ROLE_CHOICES)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="active")
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_workspace_invites",
    )
    joined_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspace_members"
        ordering = ["workspace", "role", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "account"], name="uniq_workspace_member_account"),
        ]
        indexes = [
            models.Index(fields=["account", "status"], name="wm_account_status_idx"),
            models.Index(fields=["workspace", "role"], name="wm_workspace_role_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.account_id} in {self.workspace_id} ({self.role})"


class AccountDefaultWorkspace(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="default_workspace_link",
    )
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT, related_name="default_for_accounts")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "account_default_workspaces"
        indexes = [
            models.Index(fields=["workspace"], name="adw_workspace_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.account_id} -> {self.workspace_id}"
