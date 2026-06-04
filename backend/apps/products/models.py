"""Product catalog and product-instance models."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings as django_settings
from django.db import models


class ModelPricing(models.Model):
    model_id = models.CharField(max_length=200, primary_key=True, verbose_name="模型ID")
    display_name = models.CharField(max_length=200, blank=True, default="", verbose_name="显示名称")
    input_cost_per_million = models.DecimalField(
        max_digits=10, decimal_places=6, default=Decimal("0"), verbose_name="输入价格($/百万token)"
    )
    output_cost_per_million = models.DecimalField(
        max_digits=10, decimal_places=6, default=Decimal("0"), verbose_name="输出价格($/百万token)"
    )
    cache_read_cost_per_million = models.DecimalField(
        max_digits=10, decimal_places=6, default=Decimal("0"), verbose_name="缓存读取价格($/百万token)"
    )
    cache_creation_cost_per_million = models.DecimalField(
        max_digits=10, decimal_places=6, default=Decimal("0"), verbose_name="缓存创建价格($/百万token)"
    )
    fixed_request_cost_usd = models.DecimalField(
        max_digits=12, decimal_places=8, default=Decimal("0"), verbose_name="固定请求费用(USD)"
    )
    usd_cny_rate = models.DecimalField(
        max_digits=8, decimal_places=4, default=Decimal("7.2000"), verbose_name="美元/人民币汇率"
    )
    cost_buffer = models.DecimalField(
        max_digits=8, decimal_places=4, default=Decimal("1.2000"), verbose_name="成本缓冲"
    )
    markup = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal("2.0000"), verbose_name="加价倍率")
    credits_per_cny = models.DecimalField(
        max_digits=12, decimal_places=4, default=Decimal("100.0000"), verbose_name="每元积分数"
    )
    min_charge_credits = models.DecimalField(
        max_digits=12, decimal_places=6, default=Decimal("0.010000"), verbose_name="最低扣减积分"
    )
    request_quota_supported = models.BooleanField(default=True, verbose_name="支持请求配额")
    context_length = models.IntegerField(null=True, blank=True, verbose_name="上下文长度")
    max_output_tokens = models.IntegerField(null=True, blank=True, verbose_name="最大输出Token数")
    supports_streaming = models.BooleanField(default=True, verbose_name="支持流式")
    supports_vision = models.BooleanField(default=False, verbose_name="支持视觉")
    supports_function_calling = models.BooleanField(default=False, verbose_name="支持函数调用")
    supports_json_mode = models.BooleanField(default=False, verbose_name="支持JSON模式")
    is_active = models.BooleanField(default=False, verbose_name="是否启用")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        db_table = "model_pricing"
        ordering = ["model_id"]
        verbose_name = "模型定价"
        verbose_name_plural = verbose_name

    def __str__(self):
        return self.model_id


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
    draft_config_version = models.ForeignKey(
        "products.ProductConfigVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="draft_workspace_products",
    )
    testing_release = models.ForeignKey(
        "products.ProductRelease",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="testing_workspace_products",
    )
    live_release = models.ForeignKey(
        "products.ProductRelease",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="live_workspace_products",
    )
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


class ProductConfigVersion(models.Model):
    CHANGE_TYPE_CHOICES = [
        ("runtime", "Runtime"),
        ("structural", "Structural"),
        ("infra", "Infrastructure"),
        ("mixed", "Mixed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace_product = models.ForeignKey(
        WorkspaceProduct,
        on_delete=models.CASCADE,
        related_name="config_versions",
    )
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=160, blank=True, default="")
    config_json = models.JSONField(default=dict, blank=True)
    config_hash = models.CharField(max_length=64, blank=True, default="")
    change_type = models.CharField(max_length=32, choices=CHANGE_TYPE_CHOICES, default="runtime")
    requires_code_patch = models.BooleanField(default=False)
    diff_summary = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_product_config_versions",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "product_config_versions"
        ordering = ["workspace_product", "-version"]
        constraints = [
            models.UniqueConstraint(fields=["workspace_product", "version"], name="uniq_pcv_product_version"),
        ]
        indexes = [
            models.Index(fields=["workspace_product", "created_at"], name="pcv_product_created_idx"),
            models.Index(fields=["workspace_product", "change_type"], name="pcv_product_change_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.workspace_product_id}:config-v{self.version}"


class ProductRelease(models.Model):
    CODE_REF_TYPE_CHOICES = [
        ("commit", "Commit"),
        ("artifact", "Artifact"),
        ("manual", "Manual"),
    ]
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("testing", "Testing"),
        ("live", "Live"),
        ("archived", "Archived"),
        ("rolled_back", "Rolled back"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace_product = models.ForeignKey(
        WorkspaceProduct,
        on_delete=models.CASCADE,
        related_name="releases",
    )
    version = models.CharField(max_length=64)
    code_ref_type = models.CharField(max_length=32, choices=CODE_REF_TYPE_CHOICES, default="manual")
    code_ref = models.CharField(max_length=255, blank=True, default="")
    config_version = models.ForeignKey(
        ProductConfigVersion,
        on_delete=models.PROTECT,
        related_name="releases",
    )
    config_snapshot = models.JSONField(default=dict, blank=True)
    config_hash = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="draft")
    release_notes = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_product_releases",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "product_releases"
        ordering = ["workspace_product", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["workspace_product", "version"], name="uniq_pr_product_version"),
        ]
        indexes = [
            models.Index(fields=["workspace_product", "status"], name="pr_product_status_idx"),
            models.Index(fields=["config_version", "status"], name="pr_config_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.workspace_product_id}:release-{self.version}"


class ProductDeploymentBinding(models.Model):
    ENVIRONMENT_CHOICES = [
        ("dev", "Development"),
        ("staging", "Staging"),
        ("production", "Production"),
    ]
    COMPONENT_TYPE_CHOICES = [
        ("frontend", "Frontend"),
        ("backend", "Backend"),
        ("worker", "Worker"),
        ("storage", "Storage"),
        ("domain", "Domain"),
        ("other", "Other"),
    ]
    STATUS_CHOICES = [
        ("unknown", "Unknown"),
        ("healthy", "Healthy"),
        ("error", "Error"),
        ("disabled", "Disabled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        "workspaces.Workspace",
        on_delete=models.CASCADE,
        related_name="product_deployment_bindings",
    )
    workspace_product = models.ForeignKey(
        WorkspaceProduct,
        on_delete=models.CASCADE,
        related_name="deployment_bindings",
    )
    deployment_integration = models.ForeignKey(
        "gateway.DeploymentIntegration",
        on_delete=models.PROTECT,
        related_name="product_deployment_bindings",
    )
    environment = models.CharField(max_length=32, choices=ENVIRONMENT_CHOICES, default="production")
    component_type = models.CharField(max_length=32, choices=COMPONENT_TYPE_CHOICES, default="backend")
    name = models.CharField(max_length=128, blank=True, default="")
    url = models.URLField(max_length=500, blank=True, default="")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="unknown")
    notes = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_product_deployment_bindings",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "product_deployment_bindings"
        ordering = ["workspace_product", "environment", "component_type", "name"]
        indexes = [
            models.Index(fields=["workspace_product", "environment"], name="pdbind_product_env_idx"),
            models.Index(fields=["deployment_integration", "status"], name="pdbind_integration_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.workspace_product_id}:{self.environment}:{self.name or self.component_type}"


class ProductDomain(models.Model):
    DOMAIN_TYPE_CHOICES = [
        ("platform_subdomain", "Platform subdomain"),
        ("managed_domain", "Managed domain"),
        ("subdomain", "Subdomain"),
        ("custom", "Custom domain"),
    ]
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("verified", "Verified"),
        ("active", "Active"),
        ("disabled", "Disabled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace_product = models.ForeignKey(
        WorkspaceProduct,
        on_delete=models.CASCADE,
        related_name="domains",
    )
    domain = models.CharField(max_length=255, unique=True)
    domain_type = models.CharField(max_length=32, choices=DOMAIN_TYPE_CHOICES, default="platform_subdomain")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="pending")
    verification_token = models.CharField(max_length=128, blank=True, default="")
    is_primary = models.BooleanField(default=False)
    dns_provider = models.CharField(max_length=32, blank=True, default="")
    deployment_integration = models.ForeignKey(
        "gateway.DeploymentIntegration",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="product_domains",
    )
    created_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_product_domains",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "product_domains"
        ordering = ["workspace_product", "-is_primary", "domain"]
        indexes = [
            models.Index(fields=["domain", "status"], name="pdomain_domain_status_idx"),
            models.Index(fields=["workspace_product", "status"], name="pdomain_product_status_idx"),
        ]

    def save(self, *args, **kwargs):
        self.domain = (self.domain or "").strip().lower().rstrip(".")
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.domain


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


__all__ = [
    "ModelPricing",
    "ProductDefinition",
    "WorkspaceProduct",
    "ProductConfigVersion",
    "ProductRelease",
    "ProductDeploymentBinding",
    "ProductDomain",
    "ProductUser",
]
