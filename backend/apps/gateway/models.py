import uuid
from decimal import Decimal

from django.db import models

from apps.billing.models import CreditPackage, CreditRechargeOrder, UserRequestQuota
from apps.products.models import ModelPricing
from apps.users.models import User
from apps.wallet.models import Transaction

# Domain models live in apps.users/apps.wallet/apps.products/apps.billing.
# Imports above keep old gateway.models import paths working during transition.
__all__ = [
    "ApiKey",
    "CreditPackage",
    "CreditRechargeOrder",
    "DeploymentIntegration",
    "GatewaySettings",
    "ModelMapping",
    "PlatformDomain",
    "ModelPricing",
    "Provider",
    "ProviderEndpoint",
    "ProviderHealth",
    "ProviderKey",
    "ProviderModelHealth",
    "ProviderTemplate",
    "RequestLog",
    "Transaction",
    "UsageDailyRollup",
    "User",
    "UserRequestQuota",
    "VirtualModel",
    "VirtualModelCandidate",
]


class Provider(models.Model):
    PROVIDER_TYPE_CHOICES = [
        ("openai", "OpenAI"),
        ("openai_compatible", "OpenAI 兼容"),
        ("anthropic", "Anthropic"),
        ("gemini", "Gemini"),
        ("azure", "Azure"),
        ("custom", "自定义"),
    ]
    APP_TYPE_CHOICES = [
        ("claude", "Claude"),
        ("codex", "Codex"),
        ("gemini", "Gemini"),
        ("generic", "通用"),
    ]
    CATEGORY_CHOICES = [
        ("official", "官方"),
        ("third_party", "第三方"),
        ("cn_official", "中国官方"),
        ("custom", "自定义"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    name = models.CharField(max_length=200, verbose_name="名称")
    provider_type = models.CharField(
        max_length=30, choices=PROVIDER_TYPE_CHOICES, blank=True, default="", verbose_name="提供商类型"
    )
    app_type = models.CharField(max_length=20, choices=APP_TYPE_CHOICES, default="generic", verbose_name="应用类型")
    api_key = models.TextField(blank=True, default="", verbose_name="API 密钥")
    api_key_header = models.CharField(max_length=100, default="Authorization", verbose_name="API Key 请求头")
    base_url = models.URLField(max_length=500, blank=True, default="", verbose_name="基础 URL")
    openai_url = models.URLField(max_length=500, blank=True, default="", verbose_name="OpenAI URL")
    anthropic_url = models.URLField(max_length=500, blank=True, default="", verbose_name="Anthropic URL")
    default_model = models.CharField(max_length=200, blank=True, default="", verbose_name="默认模型")
    supported_models = models.JSONField(default=list, blank=True, verbose_name="支持的模型")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, blank=True, default="", verbose_name="分类")
    website_url = models.URLField(max_length=500, blank=True, default="", verbose_name="官网地址")
    icon = models.CharField(max_length=100, blank=True, default="", verbose_name="图标")
    icon_color = models.CharField(max_length=50, blank=True, default="", verbose_name="图标颜色")
    cost_multiplier = models.DecimalField(
        max_digits=8, decimal_places=4, default=Decimal("1.0"), verbose_name="费用倍率"
    )
    limit_daily_usd = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True, verbose_name="每日限额(USD)"
    )
    limit_monthly_usd = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True, verbose_name="每月限额(USD)"
    )
    limit_requests_per_minute = models.IntegerField(null=True, blank=True, verbose_name="每分钟请求限制")
    limit_tokens_per_minute = models.IntegerField(null=True, blank=True, verbose_name="每分钟Token限制")
    is_enabled = models.BooleanField(default=True, verbose_name="是否启用")
    is_current = models.BooleanField(default=False, verbose_name="是否当前")
    in_failover_queue = models.BooleanField(default=False, verbose_name="故障转移队列")
    weight = models.IntegerField(default=100, verbose_name="权重")
    sort_index = models.IntegerField(null=True, blank=True, verbose_name="排序索引")
    config = models.JSONField(null=True, blank=True, verbose_name="配置")
    headers = models.JSONField(null=True, blank=True, verbose_name="请求头")
    params = models.JSONField(null=True, blank=True, verbose_name="参数")
    notes = models.TextField(blank=True, default="", verbose_name="备注")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        db_table = "providers"
        ordering = ["sort_index", "name"]
        verbose_name = "提供商"
        verbose_name_plural = verbose_name

    def __str__(self):
        return self.name


class PlatformDomain(models.Model):
    DOMAIN_TYPE_CHOICES = [
        ("primary", "Primary platform domain"),
        ("alias", "Platform alias domain"),
    ]
    STATUS_CHOICES = [
        ("active", "Active"),
        ("disabled", "Disabled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    domain = models.CharField(max_length=255, unique=True, verbose_name="Domain")
    domain_type = models.CharField(max_length=32, choices=DOMAIN_TYPE_CHOICES, default="alias", verbose_name="Type")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="active", verbose_name="Status")
    notes = models.TextField(blank=True, default="", verbose_name="Notes")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created at")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated at")

    class Meta:
        db_table = "platform_domains"
        ordering = ["domain"]
        verbose_name = "Platform domain"
        verbose_name_plural = "Platform domains"
        indexes = [
            models.Index(fields=["domain", "status"], name="platform_domain_status_idx"),
        ]

    def save(self, *args, **kwargs):
        self.domain = (self.domain or "").strip().lower().rstrip(".")
        super().save(*args, **kwargs)

    def __str__(self):
        return self.domain


class ProviderTemplate(models.Model):
    """预配置的提供商模板，用户只需填写 API 密钥。"""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    name = models.CharField(max_length=200, verbose_name="名称")
    slug = models.SlugField(max_length=100, unique=True, blank=True, default="", verbose_name="标识符")
    description = models.TextField(blank=True, default="", verbose_name="描述")
    provider_type = models.CharField(
        max_length=30,
        choices=Provider.PROVIDER_TYPE_CHOICES,
        blank=True,
        default="",
        verbose_name="提供商类型",
    )
    app_type = models.CharField(
        max_length=20,
        choices=Provider.APP_TYPE_CHOICES,
        default="generic",
        verbose_name="应用类型",
    )
    category = models.CharField(
        max_length=20,
        choices=Provider.CATEGORY_CHOICES,
        blank=True,
        default="",
        verbose_name="分类",
    )
    base_url = models.URLField(max_length=500, blank=True, default="", verbose_name="基础 URL")
    openai_url = models.URLField(max_length=500, blank=True, default="", verbose_name="OpenAI URL")
    anthropic_url = models.URLField(max_length=500, blank=True, default="", verbose_name="Anthropic URL")
    api_key_header = models.CharField(max_length=100, default="Authorization", verbose_name="API Key 请求头")
    default_model = models.CharField(max_length=200, blank=True, default="", verbose_name="默认模型")
    supported_models = models.JSONField(default=list, blank=True, verbose_name="支持的模型")
    website_url = models.URLField(max_length=500, blank=True, default="", verbose_name="官网地址")
    icon = models.CharField(max_length=100, blank=True, default="", verbose_name="图标")
    is_builtin = models.BooleanField(default=False, verbose_name="是否内置")
    sort_index = models.IntegerField(default=0, verbose_name="排序索引")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        db_table = "provider_templates"
        ordering = ["sort_index", "name"]
        verbose_name = "提供商模板"
        verbose_name_plural = verbose_name

    def __str__(self):
        return self.name


class ProviderEndpoint(models.Model):
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="endpoints", verbose_name="提供商")
    app_type = models.CharField(max_length=20, default="generic", verbose_name="应用类型")
    name = models.CharField(max_length=200, blank=True, default="", verbose_name="名称")
    url = models.URLField(max_length=500, verbose_name="URL")
    region = models.CharField(max_length=100, blank=True, default="", verbose_name="区域")
    model = models.CharField(max_length=200, blank=True, default="", verbose_name="模型")
    is_official = models.BooleanField(default=False, verbose_name="是否官方")
    is_enabled = models.BooleanField(default=True, verbose_name="是否启用")
    weight = models.IntegerField(default=100, verbose_name="权重")
    added_at = models.DateTimeField(auto_now_add=True, verbose_name="添加时间")

    class Meta:
        db_table = "provider_endpoints"
        ordering = ["-added_at"]
        verbose_name = "提供商端点"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.provider.name} - {self.name}"


class ProviderKey(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="keys", verbose_name="提供商")
    name = models.CharField(max_length=200, blank=True, default="", verbose_name="名称")
    api_key = models.TextField(verbose_name="API 密钥")
    is_active = models.BooleanField(default=True, verbose_name="是否启用")
    in_cooldown = models.BooleanField(default=False, verbose_name="是否冷却中")
    cooldown_until = models.DateTimeField(null=True, blank=True, verbose_name="冷却截止时间")
    total_requests = models.IntegerField(default=0, verbose_name="总请求数")
    total_errors = models.IntegerField(default=0, verbose_name="总错误数")
    last_used_at = models.DateTimeField(null=True, blank=True, verbose_name="最后使用时间")
    last_error_at = models.DateTimeField(null=True, blank=True, verbose_name="最后错误时间")
    last_error = models.TextField(blank=True, default="", verbose_name="最后错误信息")
    weight = models.IntegerField(default=100, verbose_name="权重")
    notes = models.TextField(blank=True, default="", verbose_name="备注")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")

    class Meta:
        db_table = "provider_keys"
        ordering = ["-created_at"]
        verbose_name = "提供商密钥"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.provider.name} - {self.name or '密钥'}"


class ModelMapping(models.Model):
    provider = models.ForeignKey(
        Provider, on_delete=models.CASCADE, related_name="model_mappings", verbose_name="提供商"
    )
    platform_model = models.CharField(max_length=200, verbose_name="平台模型")
    provider_model = models.CharField(max_length=200, verbose_name="供应商模型")
    is_active = models.BooleanField(default=True, verbose_name="是否启用")
    notes = models.TextField(blank=True, default="", verbose_name="备注")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")

    class Meta:
        db_table = "model_mappings"
        unique_together = [("platform_model", "provider")]
        ordering = ["platform_model"]
        verbose_name = "模型映射"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.platform_model} -> {self.provider_model}"


class VirtualModel(models.Model):
    MODE_CHOICES = [
        ("random", "Random"),
        ("auto", "Auto"),
    ]
    PRICING_POLICY_CHOICES = [
        ("alias", "Alias pricing"),
        ("selected_model", "Selected model pricing"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    model_id = models.CharField(max_length=200, unique=True, verbose_name="Virtual model ID")
    display_name = models.CharField(max_length=200, blank=True, default="", verbose_name="Display name")
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default="auto", verbose_name="Routing mode")
    pricing_policy = models.CharField(
        max_length=30,
        choices=PRICING_POLICY_CHOICES,
        default="alias",
        verbose_name="Pricing policy",
    )
    expose_to_users = models.BooleanField(default=True, verbose_name="Expose to users")
    is_active = models.BooleanField(default=True, verbose_name="Is active")
    config = models.JSONField(default=dict, blank=True, verbose_name="Router config")
    notes = models.TextField(blank=True, default="", verbose_name="Notes")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created at")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated at")

    class Meta:
        db_table = "virtual_models"
        ordering = ["model_id"]
        verbose_name = "Virtual model"
        verbose_name_plural = verbose_name

    def save(self, *args, **kwargs):
        self.model_id = (self.model_id or "").strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.model_id


class VirtualModelCandidate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    virtual_model = models.ForeignKey(
        VirtualModel,
        on_delete=models.CASCADE,
        related_name="candidates",
        verbose_name="Virtual model",
    )
    target_model = models.CharField(max_length=200, verbose_name="Target model")
    provider = models.ForeignKey(
        Provider,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="virtual_model_candidates",
        verbose_name="Provider",
    )
    weight = models.IntegerField(default=100, verbose_name="Weight")
    quality_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("50.00"),
        verbose_name="Quality score",
    )
    min_context_length = models.IntegerField(null=True, blank=True, verbose_name="Minimum context length")
    supports_vision = models.BooleanField(null=True, blank=True, verbose_name="Supports vision")
    supports_function_calling = models.BooleanField(null=True, blank=True, verbose_name="Supports function calling")
    supports_json_mode = models.BooleanField(null=True, blank=True, verbose_name="Supports JSON mode")
    is_active = models.BooleanField(default=True, verbose_name="Is active")
    sort_order = models.IntegerField(default=0, verbose_name="Sort order")
    notes = models.TextField(blank=True, default="", verbose_name="Notes")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created at")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated at")

    class Meta:
        db_table = "virtual_model_candidates"
        ordering = ["sort_order", "target_model"]
        indexes = [
            models.Index(fields=["virtual_model", "is_active"], name="vmc_virtual_active_idx"),
            models.Index(fields=["target_model"], name="vmc_target_model_idx"),
        ]
        verbose_name = "Virtual model candidate"
        verbose_name_plural = verbose_name

    def save(self, *args, **kwargs):
        self.target_model = (self.target_model or "").strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        provider = self.provider.name if self.provider else "any provider"
        return f"{self.virtual_model.model_id} -> {self.target_model} ({provider})"


class ApiKey(models.Model):
    KEY_TYPE_CHOICES = [
        ("external_user", "External user key"),
        ("internal_product_user", "Internal product user key"),
        ("admin", "Admin / testing key"),
    ]
    VISIBILITY_CHOICES = [
        ("user_visible", "User visible"),
        ("internal", "Internal"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    provider = models.ForeignKey(
        Provider, on_delete=models.SET_NULL, null=True, blank=True, related_name="api_keys", verbose_name="提供商"
    )
    name = models.CharField(max_length=200, blank=True, default="", verbose_name="名称")
    key_hash = models.CharField(max_length=64, unique=True, verbose_name="密钥哈希")
    key_value = models.TextField(blank=True, default="", verbose_name="密钥值")
    key_prefix = models.CharField(max_length=50, blank=True, default="", verbose_name="密钥前缀")
    is_active = models.BooleanField(default=True, verbose_name="是否启用")
    expires_at = models.DateTimeField(null=True, blank=True, verbose_name="过期时间")
    rate_limit_per_minute = models.IntegerField(null=True, blank=True, verbose_name="每分钟频率限制")
    daily_limit_usd = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True, verbose_name="每日限额(USD)"
    )
    total_requests = models.IntegerField(default=0, verbose_name="总请求数")
    total_cost_usd = models.DecimalField(
        max_digits=14, decimal_places=6, default=Decimal("0"), verbose_name="总费用(USD)"
    )
    user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="api_keys", verbose_name="用户"
    )
    tags = models.TextField(blank=True, default="", verbose_name="标签")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    last_used_at = models.DateTimeField(null=True, blank=True, verbose_name="最后使用时间")

    account = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="scoped_api_keys")
    created_by_account = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="created_api_keys"
    )
    legacy_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="legacy_api_keys"
    )
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="api_keys",
    )
    product_user = models.ForeignKey(
        "products.ProductUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="api_keys",
    )
    key_type = models.CharField(max_length=32, choices=KEY_TYPE_CHOICES, default="external_user")
    visibility = models.CharField(max_length=32, choices=VISIBILITY_CHOICES, default="user_visible")
    scopes = models.JSONField(default=list, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "api_keys"
        ordering = ["-created_at"]
        verbose_name = "API 密钥"
        verbose_name_plural = "API 密钥"
        constraints = [
            models.UniqueConstraint(
                fields=["product_user", "key_type"],
                condition=models.Q(is_active=True, key_type="internal_product_user", product_user_id__isnull=False),
                name="uniq_active_internal_key_product_user",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(key_type="internal_product_user")
                    | (
                        models.Q(visibility="internal")
                        & models.Q(user_id__isnull=False)
                        & models.Q(account_id__isnull=False)
                        & models.Q(workspace_product_id__isnull=False)
                        & models.Q(product_user_id__isnull=False)
                    )
                ),
                name="internal_key_context_valid",
            ),
        ]

    def __str__(self):
        return self.name or self.key_prefix


class RequestLog(models.Model):
    requested_model = models.CharField(max_length=200, blank=True, default="", verbose_name="Requested model")
    resolved_model = models.CharField(max_length=200, blank=True, default="", verbose_name="Resolved model")
    routing_mode = models.CharField(max_length=30, blank=True, default="", verbose_name="Routing mode")
    routing_metadata = models.JSONField(default=dict, blank=True, verbose_name="Routing metadata")
    request_id = models.CharField(max_length=100, unique=True, verbose_name="请求ID")
    provider = models.ForeignKey(Provider, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="提供商")
    api_key = models.ForeignKey(ApiKey, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="API Key")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="用户")
    app_type = models.CharField(max_length=20, blank=True, default="", verbose_name="应用类型")
    model = models.CharField(max_length=200, blank=True, default="", verbose_name="模型")
    request_model = models.CharField(max_length=200, blank=True, default="", verbose_name="请求模型")
    input_tokens = models.IntegerField(default=0, verbose_name="输入Token数")
    output_tokens = models.IntegerField(default=0, verbose_name="输出Token数")
    cache_read_tokens = models.IntegerField(default=0, verbose_name="缓存读取Token数")
    cache_creation_tokens = models.IntegerField(default=0, verbose_name="缓存创建Token数")
    input_cost_usd = models.DecimalField(
        max_digits=12, decimal_places=8, default=Decimal("0"), verbose_name="输入费用(USD)"
    )
    output_cost_usd = models.DecimalField(
        max_digits=12, decimal_places=8, default=Decimal("0"), verbose_name="输出费用(USD)"
    )
    cache_read_cost_usd = models.DecimalField(
        max_digits=12, decimal_places=8, default=Decimal("0"), verbose_name="缓存读取费用(USD)"
    )
    cache_creation_cost_usd = models.DecimalField(
        max_digits=12, decimal_places=8, default=Decimal("0"), verbose_name="缓存创建费用(USD)"
    )
    total_cost_usd = models.DecimalField(
        max_digits=12, decimal_places=8, default=Decimal("0"), verbose_name="总费用(USD)"
    )
    revenue_amount_usd = models.DecimalField(
        max_digits=12, decimal_places=8, default=Decimal("0"), verbose_name="营收金额(USD)"
    )
    gross_profit_usd = models.DecimalField(
        max_digits=12, decimal_places=8, default=Decimal("0"), verbose_name="毛利(USD)"
    )
    cost_multiplier = models.DecimalField(
        max_digits=8, decimal_places=4, default=Decimal("1.0"), verbose_name="费用倍率"
    )
    charge_mode = models.CharField(max_length=30, blank=True, default="", verbose_name="计费模式")
    charged_credits = models.DecimalField(
        max_digits=16, decimal_places=6, default=Decimal("0"), verbose_name="扣减积分"
    )
    charged_quota = models.ForeignKey(
        UserRequestQuota, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="扣减配额"
    )
    quota_count_before = models.IntegerField(null=True, blank=True, verbose_name="配额扣减前")
    quota_count_after = models.IntegerField(null=True, blank=True, verbose_name="配额扣减后")
    credit_balance_before = models.DecimalField(
        max_digits=16, decimal_places=6, null=True, blank=True, verbose_name="积分余额(前)"
    )
    credit_balance_after = models.DecimalField(
        max_digits=16, decimal_places=6, null=True, blank=True, verbose_name="积分余额(后)"
    )
    is_refunded = models.BooleanField(default=False, verbose_name="是否退款")
    latency_ms = models.IntegerField(null=True, blank=True, verbose_name="延迟(毫秒)")
    first_token_ms = models.IntegerField(null=True, blank=True, verbose_name="首Token延迟(毫秒)")
    status_code = models.IntegerField(default=0, verbose_name="HTTP状态码")
    error_message = models.TextField(blank=True, default="", verbose_name="错误信息")
    error_type = models.CharField(max_length=100, blank=True, default="", verbose_name="错误类型")
    is_streaming = models.BooleanField(default=False, verbose_name="是否流式")
    client_ip = models.GenericIPAddressField(null=True, blank=True, verbose_name="客户端IP")
    user_agent = models.TextField(blank=True, default="", verbose_name="User Agent")
    session_id = models.CharField(max_length=100, blank=True, default="", verbose_name="会话ID")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="完成时间")

    account = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="scoped_request_logs"
    )
    legacy_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="legacy_request_logs"
    )
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="request_logs",
    )
    product_user = models.ForeignKey(
        "products.ProductUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="request_logs",
    )
    owner_workspace_id_snapshot = models.UUIDField(null=True, blank=True)
    product_definition_id_snapshot = models.UUIDField(null=True, blank=True)
    source = models.CharField(max_length=32, blank=True, default="")
    task_id = models.CharField(max_length=100, blank=True, default="")
    run_id = models.CharField(max_length=100, blank=True, default="")
    agent_id = models.CharField(max_length=100, blank=True, default="")
    conversation_id = models.CharField(max_length=100, blank=True, default="")
    trace_id = models.CharField(max_length=100, blank=True, default="")
    step_id = models.CharField(max_length=100, blank=True, default="")
    model_selection_source = models.CharField(max_length=32, blank=True, default="")
    model_purpose = models.CharField(max_length=64, blank=True, default="")
    fallback_used = models.BooleanField(default=False)
    fallback_reason = models.CharField(max_length=100, blank=True, default="")

    class Meta:
        db_table = "request_logs"
        ordering = ["-created_at"]
        verbose_name = "请求日志"
        verbose_name_plural = verbose_name
        indexes = [
            models.Index(fields=["api_key_id", "created_at"], name="rl_api_key_created_idx"),
            models.Index(fields=["user", "created_at"], name="rl_user_created_idx"),
            models.Index(fields=["created_at"], name="rl_created_at_idx"),
            models.Index(fields=["workspace_product", "created_at"], name="rl_product_created_idx"),
            models.Index(fields=["product_user", "created_at"], name="rl_product_user_created_idx"),
            models.Index(fields=["task_id"], name="rl_task_id_idx"),
            models.Index(fields=["run_id"], name="rl_run_id_idx"),
            models.Index(fields=["trace_id"], name="rl_trace_id_idx"),
        ]

    def __str__(self):
        return self.request_id


class UsageDailyRollup(models.Model):
    date = models.DateField(verbose_name="日期")
    hour = models.IntegerField(null=True, blank=True, verbose_name="小时")
    provider = models.ForeignKey(Provider, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="提供商")
    api_key = models.ForeignKey(ApiKey, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="API Key")
    model = models.CharField(max_length=200, blank=True, default="", verbose_name="模型")
    app_type = models.CharField(max_length=20, blank=True, default="", verbose_name="应用类型")
    request_count = models.IntegerField(default=0, verbose_name="请求数")
    success_count = models.IntegerField(default=0, verbose_name="成功数")
    failure_count = models.IntegerField(default=0, verbose_name="失败数")
    input_tokens = models.BigIntegerField(default=0, verbose_name="输入Token数")
    output_tokens = models.BigIntegerField(default=0, verbose_name="输出Token数")
    cache_read_tokens = models.BigIntegerField(default=0, verbose_name="缓存读取Token数")
    cache_creation_tokens = models.BigIntegerField(default=0, verbose_name="缓存创建Token数")
    total_cost_usd = models.DecimalField(
        max_digits=12, decimal_places=6, default=Decimal("0"), verbose_name="总费用(USD)"
    )
    avg_latency_ms = models.IntegerField(null=True, blank=True, verbose_name="平均延迟(毫秒)")
    min_latency_ms = models.IntegerField(null=True, blank=True, verbose_name="最小延迟(毫秒)")
    max_latency_ms = models.IntegerField(null=True, blank=True, verbose_name="最大延迟(毫秒)")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")

    class Meta:
        db_table = "usage_daily_rollups"
        unique_together = [("date", "hour", "provider", "model")]
        ordering = ["-date", "-hour"]
        verbose_name = "每日用量汇总"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.date} h{self.hour} {self.model}"


class ProviderHealth(models.Model):
    STATUS_CHOICES = [
        ("healthy", "健康"),
        ("degraded", "降级"),
        ("unhealthy", "不健康"),
        ("unknown", "未知"),
    ]

    provider = models.OneToOneField(
        Provider, on_delete=models.CASCADE, primary_key=True, related_name="health", verbose_name="提供商"
    )
    app_type = models.CharField(max_length=20, default="generic", verbose_name="应用类型")
    is_healthy = models.BooleanField(default=True, verbose_name="是否健康")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="unknown", verbose_name="状态")
    consecutive_failures = models.IntegerField(default=0, verbose_name="连续失败次数")
    failure_rate = models.FloatField(default=0.0, verbose_name="失败率")
    avg_response_time_ms = models.IntegerField(null=True, blank=True, verbose_name="平均响应时间(毫秒)")
    last_response_time_ms = models.IntegerField(null=True, blank=True, verbose_name="最后响应时间(毫秒)")
    last_success_at = models.DateTimeField(null=True, blank=True, verbose_name="最后成功时间")
    last_failure_at = models.DateTimeField(null=True, blank=True, verbose_name="最后失败时间")
    last_check_at = models.DateTimeField(null=True, blank=True, verbose_name="最后检查时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        db_table = "provider_health"
        verbose_name = "提供商健康"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.provider.name} - {self.status}"


class ProviderModelHealth(models.Model):
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="model_health", verbose_name="提供商")
    model_id = models.CharField(max_length=200, verbose_name="模型ID")
    is_healthy = models.BooleanField(default=True, verbose_name="是否健康")
    error_message = models.TextField(blank=True, default="", verbose_name="错误信息")
    latency_ms = models.IntegerField(null=True, blank=True, verbose_name="延迟(毫秒)")
    last_check_at = models.DateTimeField(null=True, blank=True, verbose_name="最后检查时间")
    checked_by = models.CharField(max_length=100, blank=True, default="", verbose_name="检查来源")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        db_table = "provider_model_health"
        unique_together = [("provider", "model_id")]
        verbose_name = "提供商模型健康"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.provider.name} - {self.model_id}"


class DeploymentIntegration(models.Model):
    PROVIDER_CHOICES = [
        ("cloudflare", "Cloudflare"),
        ("tencent", "Tencent Cloud"),
        ("aliyun", "Alibaba Cloud"),
        ("ssh", "SSH"),
    ]
    STATUS_CHOICES = [
        ("unknown", "Unknown"),
        ("healthy", "Healthy"),
        ("error", "Error"),
    ]
    ENVIRONMENT_CHOICES = [
        ("shared", "Shared"),
        ("dev", "Development"),
        ("staging", "Staging"),
        ("production", "Production"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    provider = models.CharField(max_length=30, choices=PROVIDER_CHOICES, verbose_name="Provider")
    name = models.CharField(max_length=200, blank=True, default="", verbose_name="Name")
    environment = models.CharField(
        max_length=32,
        choices=ENVIRONMENT_CHOICES,
        default="shared",
        verbose_name="Default environment",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="unknown", verbose_name="Status")
    public_config = models.JSONField(default=dict, blank=True, verbose_name="Public config")
    secret_config = models.JSONField(default=dict, blank=True, verbose_name="Secret config")
    permissions = models.JSONField(default=list, blank=True, verbose_name="Permissions")
    capabilities = models.JSONField(default=list, blank=True, verbose_name="Capabilities")
    metadata = models.JSONField(default=dict, blank=True, verbose_name="Metadata")
    last_checked_at = models.DateTimeField(null=True, blank=True, verbose_name="Last checked at")
    last_error = models.TextField(blank=True, default="", verbose_name="Last error")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created at")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated at")

    class Meta:
        db_table = "deployment_integrations"
        ordering = ["provider", "name", "-created_at"]
        verbose_name = "Deployment integration"
        verbose_name_plural = verbose_name
        indexes = [
            models.Index(fields=["provider", "status"], name="deploy_provider_status_idx"),
        ]

    def __str__(self):
        return f"{self.provider}:{self.name or self.id}"


class BackupPlan(models.Model):
    TARGET_CHOICES = [
        ("local", "Local"),
        ("r2", "Cloudflare R2"),
        ("server", "Server directory"),
    ]
    MODE_CHOICES = [
        ("auto", "Automatic"),
        ("manual", "Manual"),
    ]
    FREQUENCY_CHOICES = [
        ("manual", "Manual"),
        ("daily", "Daily"),
        ("weekly", "Weekly"),
        ("monthly", "Monthly"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    name = models.CharField(max_length=200, blank=True, default="", verbose_name="Name")
    enabled = models.BooleanField(default=True, verbose_name="Enabled")
    target = models.CharField(max_length=20, choices=TARGET_CHOICES, default="local", verbose_name="Target")
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default="auto", verbose_name="Mode")
    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default="weekly", verbose_name="Frequency")
    cloudflare_integration_id = models.UUIDField(null=True, blank=True, verbose_name="Cloudflare integration ID")
    server_integration_id = models.UUIDField(null=True, blank=True, verbose_name="Server integration ID")
    server_directory = models.CharField(max_length=500, blank=True, default="", verbose_name="Server backup dir")
    r2_account_id = models.CharField(max_length=64, blank=True, default="", verbose_name="Cloudflare Account ID")
    r2_bucket = models.CharField(max_length=255, blank=True, default="", verbose_name="Cloudflare R2 Bucket")
    r2_access_key_id = models.CharField(max_length=128, blank=True, default="", verbose_name="R2 Access Key ID")
    r2_secret_access_key = models.TextField(blank=True, default="", verbose_name="R2 Secret Access Key")
    r2_endpoint_url = models.URLField(max_length=500, blank=True, default="", verbose_name="R2 Endpoint URL")
    r2_prefix = models.CharField(max_length=255, blank=True, default="soloapi-backups", verbose_name="R2 object prefix")
    r2_token_id = models.CharField(max_length=128, blank=True, default="", verbose_name="R2 token ID")
    r2_token_name = models.CharField(max_length=200, blank=True, default="", verbose_name="R2 token name")
    retention_count = models.PositiveIntegerField(default=7, verbose_name="Retention count")
    last_run_at = models.DateTimeField(null=True, blank=True, verbose_name="Last run at")
    last_success_at = models.DateTimeField(null=True, blank=True, verbose_name="Last success at")
    last_upload_key = models.CharField(max_length=700, blank=True, default="", verbose_name="Last upload key")
    last_error = models.TextField(blank=True, default="", verbose_name="Last error")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created at")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated at")

    class Meta:
        db_table = "backup_plans"
        ordering = ["target", "name", "-created_at"]
        verbose_name = "Backup plan"
        verbose_name_plural = verbose_name
        indexes = [
            models.Index(fields=["enabled", "frequency"], name="backup_plan_due_idx"),
            models.Index(fields=["target"], name="backup_plan_target_idx"),
        ]

    def __str__(self):
        return f"{self.target}:{self.name or self.id}"


class BackupFileRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    plan = models.ForeignKey(
        BackupPlan,
        on_delete=models.CASCADE,
        related_name="file_records",
        null=True,
        blank=True,
        verbose_name="Backup plan",
    )
    filename = models.CharField(max_length=255, verbose_name="Filename")
    size_bytes = models.BigIntegerField(default=0, verbose_name="Size bytes")
    reason = models.CharField(max_length=200, blank=True, default="", verbose_name="Reason")
    target = models.CharField(max_length=20, blank=True, default="", verbose_name="Target")
    remote_uploaded = models.BooleanField(default=False, verbose_name="Remote uploaded")
    remote_key = models.CharField(max_length=700, blank=True, default="", verbose_name="Remote key")
    remote_error = models.TextField(blank=True, default="", verbose_name="Remote error")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created at")

    class Meta:
        db_table = "backup_file_records"
        ordering = ["-created_at"]
        verbose_name = "Backup file record"
        verbose_name_plural = verbose_name
        indexes = [
            models.Index(fields=["plan", "-created_at"], name="backup_file_plan_created_idx"),
            models.Index(fields=["filename"], name="backup_file_filename_idx"),
        ]

    def __str__(self):
        return self.filename


class GatewaySettings(models.Model):
    """网关运行时配置单例模型。管理员可通过 Web UI 覆盖这些值。"""

    thinking_mode = models.CharField(
        max_length=20,
        default="force_disable",
        choices=[
            ("force_disable", "强制关闭"),
            ("force_enable", "强制开启"),
            ("user_choice", "自主选择"),
        ],
        help_text="Anthropic extended thinking 控制策略",
        verbose_name="Thinking 模式",
    )

    provider_selection_mode = models.CharField(
        max_length=20,
        default="load_balance",
        choices=[
            ("load_balance", "负载均衡"),
            ("speed_priority", "速度优先"),
        ],
        verbose_name="Provider 选择策略",
    )
    provider_cache_enabled = models.BooleanField(default=True, verbose_name="启用 Provider 缓存")
    provider_cache_ttl = models.IntegerField(default=30, verbose_name="Provider 缓存时间(秒)")
    max_provider_attempts = models.IntegerField(default=4, verbose_name="最大 Provider 尝试数")
    max_key_attempts_per_provider = models.IntegerField(default=3, verbose_name="每个 Provider 最大 Key 尝试数")
    failover_enabled = models.BooleanField(default=True, verbose_name="启用故障转移")
    failover_max_attempts = models.IntegerField(default=3, verbose_name="故障转移最大尝试数")

    request_timeout = models.IntegerField(default=120, help_text="非流式请求超时(秒)", verbose_name="非流式超时")
    stream_timeout = models.IntegerField(default=300, help_text="流式请求超时(秒)", verbose_name="流式超时")
    upstream_connect_timeout = models.IntegerField(default=10, help_text="上游连接超时(秒)", verbose_name="连接超时")

    cb_failure_threshold = models.IntegerField(default=5, help_text="熔断失败阈值", verbose_name="熔断失败阈值")
    cb_recovery_timeout = models.IntegerField(default=60, help_text="熔断恢复超时(秒)", verbose_name="熔断恢复超时")
    cooldown_auth_error = models.IntegerField(default=600, help_text="认证错误冷却(秒)", verbose_name="认证错误冷却")
    cooldown_rate_limit = models.IntegerField(default=30, help_text="限流冷却(秒)", verbose_name="限流冷却")
    cooldown_server_error = models.IntegerField(
        default=120, help_text="服务器错误冷却(秒)", verbose_name="服务器错误冷却"
    )
    cooldown_quota_exhausted = models.IntegerField(
        default=3600, help_text="配额耗尽冷却(秒)", verbose_name="配额耗尽冷却"
    )
    cooldown_timeout = models.IntegerField(default=60, help_text="超时冷却(秒)", verbose_name="超时冷却")

    prompt_caching_enabled = models.BooleanField(default=False, verbose_name="启用 Prompt Caching")
    max_tokens_cap = models.IntegerField(
        default=4096, help_text="全局 max_tokens 上限", verbose_name="全局 max_tokens 上限"
    )
    default_max_tokens = models.IntegerField(default=2048, help_text="默认 max_tokens", verbose_name="默认 max_tokens")

    log_level = models.CharField(
        max_length=10,
        default="INFO",
        choices=[
            ("DEBUG", "Debug"),
            ("INFO", "Info"),
            ("WARNING", "Warning"),
            ("ERROR", "Error"),
        ],
        verbose_name="日志级别",
    )
    request_trace_enabled = models.BooleanField(default=True, verbose_name="启用请求追踪")
    log_request_body = models.BooleanField(default=False, verbose_name="记录请求体")

    mbd_enabled = models.BooleanField(default=False, verbose_name="启用面包多支付")
    mbd_app_id = models.CharField(max_length=64, blank=True, default="", verbose_name="面包多 App ID")
    mbd_app_key = models.CharField(max_length=128, blank=True, default="", verbose_name="面包多 App Key")

    cdn_enabled = models.BooleanField(default=False, verbose_name="启用 CDN 加速")
    cdn_provider = models.CharField(
        max_length=32,
        blank=True,
        default="cloudflare",
        choices=[("cloudflare", "Cloudflare"), ("edgeone", "EdgeOne")],
        verbose_name="CDN 服务商",
    )
    cdn_origin_host = models.CharField(max_length=255, blank=True, default="", verbose_name="CDN 源站地址")
    cdn_primary_domain = models.CharField(max_length=255, blank=True, default="soloapi.cloud", verbose_name="平台主域名")
    cdn_wildcard_domain = models.CharField(
        max_length=255, blank=True, default="*.soloapi.cloud", verbose_name="产品泛域名"
    )

    backup_auto_enabled = models.BooleanField(default=True, verbose_name="启用自动备份")
    backup_frequency = models.CharField(
        max_length=20,
        default="weekly",
        choices=[("daily", "每天"), ("weekly", "每周"), ("monthly", "每月")],
        verbose_name="备份频率",
    )
    backup_last_run_at = models.DateTimeField(null=True, blank=True, verbose_name="上次自动备份时间")
    backup_r2_enabled = models.BooleanField(default=False, verbose_name="启用 Cloudflare R2 备份上传")
    backup_r2_account_id = models.CharField(max_length=64, blank=True, default="", verbose_name="Cloudflare Account ID")
    backup_r2_bucket = models.CharField(max_length=255, blank=True, default="", verbose_name="Cloudflare R2 Bucket")
    backup_r2_access_key_id = models.CharField(max_length=128, blank=True, default="", verbose_name="R2 Access Key ID")
    backup_r2_secret_access_key = models.TextField(blank=True, default="", verbose_name="R2 Secret Access Key")
    backup_r2_endpoint_url = models.URLField(max_length=500, blank=True, default="", verbose_name="R2 Endpoint URL")
    backup_r2_prefix = models.CharField(
        max_length=255, blank=True, default="soloapi-backups", verbose_name="R2 对象前缀"
    )
    backup_r2_last_upload_key = models.CharField(max_length=512, blank=True, default="", verbose_name="上次 R2 对象")
    backup_r2_last_upload_at = models.DateTimeField(null=True, blank=True, verbose_name="上次 R2 上传时间")
    backup_r2_last_error = models.TextField(blank=True, default="", verbose_name="上次 R2 上传错误")
    backup_target = models.CharField(
        max_length=20,
        default="local",
        choices=[("local", "Local"), ("r2", "Cloudflare R2"), ("server", "Server directory")],
        verbose_name="Backup target",
    )
    backup_cloudflare_integration_id = models.UUIDField(null=True, blank=True, verbose_name="Cloudflare integration ID")
    backup_server_integration_id = models.UUIDField(null=True, blank=True, verbose_name="Server integration ID")
    backup_server_directory = models.CharField(max_length=500, blank=True, default="", verbose_name="Server backup dir")
    backup_server_last_upload_path = models.CharField(
        max_length=700, blank=True, default="", verbose_name="Last server path"
    )
    backup_server_last_upload_at = models.DateTimeField(null=True, blank=True, verbose_name="Last server upload at")
    backup_server_last_error = models.TextField(blank=True, default="", verbose_name="Last server upload error")

    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        db_table = "gateway_settings"
        verbose_name = "网关设置"
        verbose_name_plural = verbose_name

    @classmethod
    def load(cls):
        """获取或创建单例行。"""
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return f"GatewaySettings (updated {self.updated_at})"
