from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class DatabaseService(models.Model):
    SERVICE_TYPE_CHOICES = [
        ("postgresql", "PostgreSQL"),
        ("cloudflare_d1", "Cloudflare D1"),
        ("mysql", "MySQL"),
        ("sqlite", "SQLite"),
        ("supabase", "Supabase"),
    ]
    SOURCE_TYPE_CHOICES = [
        ("local_docker", "Local Docker"),
        ("ssh_docker", "SSH Docker"),
        ("cloudflare", "Cloudflare"),
        ("external", "External"),
    ]
    PROVISIONING_MODE_CHOICES = [
        ("isolated_container", "Isolated container"),
        ("shared_container_database", "Shared container database"),
        ("cloudflare_d1", "Cloudflare D1"),
        ("placeholder", "Placeholder"),
    ]
    STATUS_CHOICES = [
        ("available", "Available"),
        ("unavailable", "Unavailable"),
        ("pending", "Pending"),
        ("error", "Error"),
        ("disabled", "Disabled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE, related_name="database_services")
    name = models.CharField(max_length=100)
    service_type = models.CharField(max_length=32, choices=SERVICE_TYPE_CHOICES)
    source_type = models.CharField(max_length=32, choices=SOURCE_TYPE_CHOICES)
    provisioning_mode = models.CharField(
        max_length=40,
        choices=PROVISIONING_MODE_CHOICES,
        default="isolated_container",
    )
    integration = models.ForeignKey(
        "gateway.DeploymentIntegration",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="database_services",
    )
    host = models.CharField(max_length=255, blank=True, default="")
    port = models.IntegerField(null=True, blank=True)
    region = models.CharField(max_length=100, blank=True, default="")
    docker_config = models.JSONField(default=dict, blank=True)
    connection_config = models.JSONField(default=dict, blank=True)
    capability_snapshot = models.JSONField(default=dict, blank=True)
    is_default = models.BooleanField(default=False)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="pending")
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "database_services"
        ordering = ["workspace", "-is_default", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace"],
                condition=Q(is_default=True),
                name="uniq_default_database_service_per_workspace",
            ),
        ]
        indexes = [
            models.Index(fields=["workspace", "service_type"], name="dbsvc_workspace_type_idx"),
            models.Index(fields=["workspace", "status"], name="dbsvc_workspace_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.workspace_id}:{self.name}"


class ProductDatabase(models.Model):
    STATUS_CHOICES = [
        ("creating", "Creating"),
        ("available", "Available"),
        ("failed", "Failed"),
        ("disabled", "Disabled"),
        ("archived", "Archived"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE, related_name="product_databases")
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.CASCADE,
        related_name="databases",
    )
    database_service = models.ForeignKey(
        DatabaseService,
        on_delete=models.PROTECT,
        related_name="product_databases",
    )
    name = models.CharField(max_length=128)
    display_name = models.CharField(max_length=100, blank=True, default="")
    external_database_id = models.CharField(max_length=255, blank=True, default="")
    container_name = models.CharField(max_length=128, blank=True, default="")
    volume_name = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="creating")
    schema_snapshot = models.JSONField(default=dict, blank=True)
    table_count = models.IntegerField(default=0)
    connection_preview = models.JSONField(default=dict, blank=True)
    secret_config = models.JSONField(default=dict, blank=True)
    provisioning_error = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "product_databases"
        ordering = ["workspace", "workspace_product", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "name"], name="uniq_product_database_workspace_name"),
            models.UniqueConstraint(
                fields=["workspace_product"],
                condition=~Q(status="archived"),
                name="uniq_active_database_per_workspace_product",
            ),
        ]
        indexes = [
            models.Index(fields=["workspace", "status"], name="pdb_workspace_status_idx"),
            models.Index(fields=["database_service", "status"], name="pdb_service_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.workspace_product_id}:{self.name}"


class DatabaseBackup(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("running", "Running"),
        ("success", "Success"),
        ("failed", "Failed"),
    ]
    BACKUP_TYPE_CHOICES = [
        ("manual", "Manual"),
        ("scheduled", "Scheduled"),
        ("before_migration", "Before migration"),
    ]
    STORAGE_TYPE_CHOICES = [
        ("local", "Local"),
        ("r2", "Cloudflare R2"),
        ("ssh", "SSH"),
        ("external", "External"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE, related_name="database_backups")
    product_database = models.ForeignKey(ProductDatabase, on_delete=models.CASCADE, related_name="backups")
    backup_type = models.CharField(max_length=32, choices=BACKUP_TYPE_CHOICES, default="manual")
    storage_type = models.CharField(max_length=32, choices=STORAGE_TYPE_CHOICES, default="local")
    storage_path = models.CharField(max_length=500, blank=True, default="")
    size_bytes = models.BigIntegerField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="pending")
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "database_backups"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["workspace", "-created_at"], name="dbbackup_workspace_created_idx"),
            models.Index(fields=["product_database", "-created_at"], name="dbbackup_product_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.product_database_id}:{self.backup_type}:{self.status}"
