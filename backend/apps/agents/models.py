from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class AgentRuntime(models.Model):
    CLI_CHOICES = [
        ("claude", "Claude"),
        ("codex", "Codex"),
        ("opencode", "OpenCode"),
    ]
    HOST_TYPE_CHOICES = [
        ("local", "Local"),
        ("ssh", "SSH"),
    ]
    STATUS_CHOICES = [
        ("available", "Available"),
        ("not_installed", "Not installed"),
        ("misconfigured", "Misconfigured"),
        ("error", "Error"),
        ("disabled", "Disabled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cli_name = models.CharField(max_length=32, choices=CLI_CHOICES)
    display_name = models.CharField(max_length=160, blank=True, default="")
    host_type = models.CharField(max_length=16, choices=HOST_TYPE_CHOICES)
    deployment_integration = models.ForeignKey(
        "gateway.DeploymentIntegration",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="agent_runtimes",
    )
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="not_installed")
    executable_path = models.CharField(max_length=500, blank=True, default="")
    version = models.CharField(max_length=500, blank=True, default="")
    default_model = models.CharField(max_length=200, blank=True, default="")
    configured_models = models.JSONField(default=list, blank=True)
    enabled = models.BooleanField(default=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "agent_runtimes"
        ordering = ["host_type", "deployment_integration__name", "cli_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["cli_name", "host_type"],
                condition=Q(host_type="local"),
                name="uniq_agent_runtime_local_cli",
            ),
            models.UniqueConstraint(
                fields=["cli_name", "deployment_integration"],
                condition=Q(host_type="ssh"),
                name="uniq_agent_runtime_ssh_cli_integration",
            ),
            models.CheckConstraint(
                condition=(
                    Q(host_type="local", deployment_integration__isnull=True)
                    | Q(host_type="ssh", deployment_integration__isnull=False)
                ),
                name="agent_runtime_host_binding_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["host_type", "status"], name="agent_runtime_host_status_idx"),
            models.Index(fields=["cli_name", "enabled"], name="agent_runtime_cli_enabled_idx"),
        ]

    def __str__(self) -> str:
        host = "local" if self.host_type == "local" else str(self.deployment_integration_id)
        return f"{self.cli_name}@{host}"


class AgentModelProfile(models.Model):
    PROVIDER_CHOICES = [
        ("soloapi", "SoloAPI"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    runtime = models.ForeignKey(AgentRuntime, on_delete=models.CASCADE, related_name="model_profiles")
    provider = models.CharField(max_length=32, choices=PROVIDER_CHOICES, default="soloapi")
    profile_name = models.CharField(max_length=160)
    model_id = models.CharField(max_length=200)
    base_url = models.URLField(max_length=500)
    api_key_env = models.CharField(max_length=100, default="SOLOAPI_API_KEY")
    config_path = models.CharField(max_length=500, blank=True, default="")
    config_payload = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_agent_model_profiles",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "agent_model_profiles"
        ordering = ["runtime", "-is_active", "profile_name"]
        constraints = [
            models.UniqueConstraint(fields=["runtime", "profile_name"], name="uniq_agent_profile_name"),
        ]
        indexes = [
            models.Index(fields=["runtime", "is_active"], name="agent_profile_active_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.profile_name}:{self.runtime_id}"


class AgentSession(models.Model):
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("active", "Active"),
        ("completed", "Completed"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.CASCADE,
        related_name="agent_sessions",
    )
    runtime = models.ForeignKey(
        AgentRuntime,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sessions",
    )
    title = models.CharField(max_length=200, blank=True, default="")
    goal = models.TextField(blank=True, default="")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="draft")
    workdir = models.CharField(max_length=500, blank=True, default="")
    requested_model_id = models.CharField(max_length=200, blank=True, default="")
    model_selection_source = models.CharField(max_length=32, blank=True, default="product_default")
    model_selection_scope = models.CharField(max_length=32, blank=True, default="final_answer_only")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_agent_sessions",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "agent_sessions"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["workspace_product", "status"], name="agent_sess_product_status_idx"),
            models.Index(fields=["created_by", "created_at"], name="agent_session_creator_idx"),
        ]

    def __str__(self) -> str:
        return self.title or str(self.id)


class AgentMessage(models.Model):
    ROLE_CHOICES = [
        ("user", "User"),
        ("assistant", "Assistant"),
        ("system", "System"),
        ("tool", "Tool"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(AgentSession, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=32, choices=ROLE_CHOICES)
    content = models.TextField()
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "agent_messages"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["session", "created_at"], name="agent_message_session_time_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.role}:{self.session_id}"


class AgentExecution(models.Model):
    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("running", "Running"),
        ("succeeded", "Succeeded"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(AgentSession, on_delete=models.CASCADE, related_name="executions")
    runtime = models.ForeignKey(AgentRuntime, on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="queued")
    command = models.JSONField(default=list, blank=True)
    exit_code = models.IntegerField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "agent_executions"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["session", "status"], name="agent_exec_session_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.status}:{self.session_id}"


__all__ = ["AgentExecution", "AgentMessage", "AgentModelProfile", "AgentRuntime", "AgentSession"]
