"""Product catalog and product-instance models."""

from __future__ import annotations

import uuid

from django.conf import settings as django_settings
from django.db import models
from gateway.models import ModelPricing


class ProductDefinition(models.Model):
    TYPE_CHOICES = [
        ("router", "Router"),
        ("agent", "Agent"),
        ("api", "API"),
        ("app", "App"),
        ("workflow", "Workflow"),
    ]
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("active", "Active"),
        ("suspended", "Suspended"),
        ("archived", "Archived"),
    ]
    VISIBILITY_CHOICES = [
        ("private", "Private"),
        ("workspace", "Workspace"),
        ("public", "Public"),
    ]
    PROVIDER_MODE_CHOICES = [
        ("platform_managed", "Platform managed"),
        ("workspace_managed", "Workspace managed"),
        ("disabled", "Disabled"),
    ]
    BILLING_MODE_CHOICES = [
        ("product_user_wallet", "Product user wallet"),
        ("workspace_credit", "Workspace credit"),
        ("disabled", "Disabled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    publisher_workspace = models.ForeignKey(
        "workspaces.Workspace",
        on_delete=models.PROTECT,
        related_name="published_product_definitions",
    )
    slug = models.SlugField(max_length=150)
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, default="")
    type = models.CharField(max_length=32, choices=TYPE_CHOICES, default="app")
    is_official = models.BooleanField(default=False)
    visibility = models.CharField(max_length=32, choices=VISIBILITY_CHOICES, default="private")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="draft")
    installable = models.BooleanField(default=False)
    auto_install_for_new_workspace = models.BooleanField(default=False)
    auto_install_for_existing_workspace = models.BooleanField(default=False)
    required = models.BooleanField(default=False)
    allowed_workspace_types = models.JSONField(default=list, blank=True)
    configurable_by_workspace = models.BooleanField(default=False)
    provider_mode = models.CharField(max_length=32, choices=PROVIDER_MODE_CHOICES, default="platform_managed")
    billing_mode = models.CharField(max_length=32, choices=BILLING_MODE_CHOICES, default="product_user_wallet")
    default_capabilities = models.JSONField(default=dict, blank=True)
    capability_schema = models.JSONField(default=dict, blank=True)
    default_settings = models.JSONField(default=dict, blank=True)
    config_schema = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "product_definitions"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["publisher_workspace", "slug"],
                name="uniq_pd_publisher_slug",
            ),
        ]
        indexes = [
            models.Index(fields=["type", "status"], name="pd_type_status_idx"),
            models.Index(fields=["is_official", "installable"], name="pd_official_install_idx"),
        ]

    def __str__(self) -> str:
        return self.name


class WorkspaceProduct(models.Model):
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("active", "Active"),
        ("suspended", "Suspended"),
        ("archived", "Archived"),
    ]
    INSTALL_SOURCE_CHOICES = [
        ("auto", "Auto"),
        ("admin", "Admin"),
        ("workspace_admin", "Workspace admin"),
        ("migration", "Migration"),
        ("system", "System"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        "workspaces.Workspace",
        on_delete=models.CASCADE,
        related_name="workspace_products",
    )
    product_definition = models.ForeignKey(
        ProductDefinition,
        on_delete=models.PROTECT,
        related_name="workspace_products",
    )
    instance_name = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="active")
    enabled_capabilities = models.JSONField(default=dict, blank=True)
    capability_settings = models.JSONField(default=dict, blank=True)
    settings = models.JSONField(default=dict, blank=True)
    install_source = models.CharField(max_length=32, choices=INSTALL_SOURCE_CHOICES, default="system")
    installed_by_account = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="installed_workspace_products",
    )
    installed_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspace_products"
        ordering = ["workspace", "instance_name", "installed_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "product_definition"],
                name="uniq_wp_workspace_definition",
            ),
        ]
        indexes = [
            models.Index(fields=["workspace", "status"], name="wp_workspace_status_idx"),
            models.Index(fields=["product_definition", "status"], name="wp_definition_status_idx"),
        ]

    def __str__(self) -> str:
        return self.instance_name or self.product_definition.name


class ProductUser(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("disabled", "Disabled"),
        ("suspended", "Suspended"),
    ]
    SOURCE_CHOICES = [
        ("auto", "Auto"),
        ("self_signup", "Self signup"),
        ("admin_grant", "Admin grant"),
        ("migration", "Migration"),
        ("invitation", "Invitation"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace_product = models.ForeignKey(
        WorkspaceProduct,
        on_delete=models.CASCADE,
        related_name="product_users",
    )
    account = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="product_users",
    )
    display_name = models.CharField(max_length=200, blank=True, default="")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="active")
    source = models.CharField(max_length=32, choices=SOURCE_CHOICES, default="auto")
    settings = models.JSONField(default=dict, blank=True)
    joined_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "product_users"
        ordering = ["-joined_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace_product", "account"],
                name="uniq_pu_product_account",
            ),
        ]
        indexes = [
            models.Index(fields=["account", "status"], name="pu_account_status_idx"),
            models.Index(fields=["workspace_product", "status"], name="pu_product_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.account_id} @ {self.workspace_product_id}"


__all__ = ["ModelPricing", "ProductDefinition", "WorkspaceProduct", "ProductUser"]
