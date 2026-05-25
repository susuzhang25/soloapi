import uuid
from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    display_name = models.CharField(max_length=200, blank=True, default="")
    role = models.CharField(max_length=20, choices=[("admin", "Admin"), ("user", "User")], default="user")
    status = models.CharField(max_length=20, choices=[("active", "Active"), ("disabled", "Disabled"), ("suspended", "Suspended")], default="active")
    balance = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        default=Decimal("0"),
        help_text="Credit balance. Legacy field name kept for upgrade compatibility.",
    )
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "users"
        ordering = ["-created_at"]

    def __str__(self):
        return self.username

    @property
    def is_admin(self):
        return self.role == "admin"

    def save(self, *args, **kwargs):
        if not self.display_name:
            self.display_name = self.username
        super().save(*args, **kwargs)


class Transaction(models.Model):
    TYPE_CHOICES = [
        ("recharge", "Recharge"),
        ("admin_grant", "Admin Grant"),
        ("system_reward", "System Reward"),
        ("usage_deduction", "Usage Deduction"),
        ("credit_recharge", "Credit Recharge"),
        ("credit_grant", "Credit Grant"),
        ("credit_reward", "Credit Reward"),
        ("credit_consume", "Credit Consume"),
        ("credit_refund", "Credit Refund"),
        ("admin_adjustment", "Admin Adjustment"),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="transactions")
    type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=16, decimal_places=6)
    payment_amount = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal("0"))
    payment_currency = models.CharField(max_length=10, blank=True, default="")
    base_amount_usd = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal("0"))
    exchange_rate = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal("1.000000"))
    payment_provider = models.CharField(max_length=50, blank=True, default="")
    payment_status = models.CharField(max_length=30, blank=True, default="")
    balance_before = models.DecimalField(max_digits=16, decimal_places=6)
    balance_after = models.DecimalField(max_digits=16, decimal_places=6)
    description = models.TextField(blank=True, default="")
    operator = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="operated_transactions")
    reference_type = models.CharField(max_length=50, blank=True, default="")
    reference_id = models.CharField(max_length=100, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "transactions"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username} {self.type} {self.amount}"


class Provider(models.Model):
    PROVIDER_TYPE_CHOICES = [
        ("openai", "OpenAI"),
        ("openai_compatible", "OpenAI Compatible"),
        ("anthropic", "Anthropic"),
        ("gemini", "Gemini"),
        ("azure", "Azure"),
        ("custom", "Custom"),
    ]
    APP_TYPE_CHOICES = [
        ("claude", "Claude"),
        ("codex", "Codex"),
        ("gemini", "Gemini"),
        ("generic", "Generic"),
    ]
    CATEGORY_CHOICES = [
        ("official", "Official"),
        ("third_party", "Third Party"),
        ("cn_official", "CN Official"),
        ("custom", "Custom"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    provider_type = models.CharField(max_length=30, choices=PROVIDER_TYPE_CHOICES, blank=True, default="")
    app_type = models.CharField(max_length=20, choices=APP_TYPE_CHOICES, default="generic")
    api_key = models.TextField(blank=True, default="")
    api_key_header = models.CharField(max_length=100, default="Authorization")
    base_url = models.URLField(max_length=500, blank=True, default="")
    openai_url = models.URLField(max_length=500, blank=True, default="")
    anthropic_url = models.URLField(max_length=500, blank=True, default="")
    default_model = models.CharField(max_length=200, blank=True, default="")
    supported_models = models.JSONField(default=list, blank=True)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, blank=True, default="")
    website_url = models.URLField(max_length=500, blank=True, default="")
    icon = models.CharField(max_length=100, blank=True, default="")
    icon_color = models.CharField(max_length=50, blank=True, default="")
    cost_multiplier = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal("1.0"))
    limit_daily_usd = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    limit_monthly_usd = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    limit_requests_per_minute = models.IntegerField(null=True, blank=True)
    limit_tokens_per_minute = models.IntegerField(null=True, blank=True)
    is_enabled = models.BooleanField(default=True)
    is_current = models.BooleanField(default=False)
    in_failover_queue = models.BooleanField(default=False)
    weight = models.IntegerField(default=100)
    sort_index = models.IntegerField(null=True, blank=True)
    config = models.JSONField(null=True, blank=True)
    headers = models.JSONField(null=True, blank=True)
    params = models.JSONField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "providers"
        ordering = ["sort_index", "name"]

    def __str__(self):
        return self.name


class ProviderTemplate(models.Model):
    """Pre-configured provider blueprints. Users only need to fill in the API key."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=100, unique=True, blank=True, default="")
    description = models.TextField(blank=True, default="")
    provider_type = models.CharField(
        max_length=30, choices=Provider.PROVIDER_TYPE_CHOICES, blank=True, default=""
    )
    app_type = models.CharField(
        max_length=20, choices=Provider.APP_TYPE_CHOICES, default="generic"
    )
    category = models.CharField(
        max_length=20, choices=Provider.CATEGORY_CHOICES, blank=True, default=""
    )
    base_url = models.URLField(max_length=500, blank=True, default="")
    openai_url = models.URLField(max_length=500, blank=True, default="")
    anthropic_url = models.URLField(max_length=500, blank=True, default="")
    api_key_header = models.CharField(max_length=100, default="Authorization")
    default_model = models.CharField(max_length=200, blank=True, default="")
    supported_models = models.JSONField(default=list, blank=True)
    website_url = models.URLField(max_length=500, blank=True, default="")
    icon = models.CharField(max_length=100, blank=True, default="")
    is_builtin = models.BooleanField(default=False)
    sort_index = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_templates"
        ordering = ["sort_index", "name"]

    def __str__(self):
        return self.name


class ProviderEndpoint(models.Model):
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="endpoints")
    app_type = models.CharField(max_length=20, default="generic")
    name = models.CharField(max_length=200, blank=True, default="")
    url = models.URLField(max_length=500)
    region = models.CharField(max_length=100, blank=True, default="")
    model = models.CharField(max_length=200, blank=True, default="")
    is_official = models.BooleanField(default=False)
    is_enabled = models.BooleanField(default=True)
    weight = models.IntegerField(default=100)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "provider_endpoints"
        ordering = ["-added_at"]

    def __str__(self):
        return f"{self.provider.name} - {self.name}"


class ProviderKey(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="keys")
    name = models.CharField(max_length=200, blank=True, default="")
    api_key = models.TextField()
    is_active = models.BooleanField(default=True)
    in_cooldown = models.BooleanField(default=False)
    cooldown_until = models.DateTimeField(null=True, blank=True)
    total_requests = models.IntegerField(default=0)
    total_errors = models.IntegerField(default=0)
    last_used_at = models.DateTimeField(null=True, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")
    weight = models.IntegerField(default=100)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "provider_keys"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.provider.name} - {self.name or 'Key'}"


class ModelMapping(models.Model):
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="model_mappings")
    platform_model = models.CharField(max_length=200)
    provider_model = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "model_mappings"
        unique_together = [("platform_model", "provider")]
        ordering = ["platform_model"]

    def __str__(self):
        return f"{self.platform_model} -> {self.provider_model}"


class ModelPricing(models.Model):
    model_id = models.CharField(max_length=200, primary_key=True)
    display_name = models.CharField(max_length=200, blank=True, default="")
    input_cost_per_million = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal("0"))
    output_cost_per_million = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal("0"))
    cache_read_cost_per_million = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal("0"))
    cache_creation_cost_per_million = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal("0"))
    fixed_request_cost_usd = models.DecimalField(max_digits=12, decimal_places=8, default=Decimal("0"))
    usd_cny_rate = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal("7.2000"))
    cost_buffer = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal("1.2000"))
    markup = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal("2.0000"))
    credits_per_cny = models.DecimalField(max_digits=12, decimal_places=4, default=Decimal("100.0000"))
    min_charge_credits = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal("0.010000"))
    request_quota_supported = models.BooleanField(default=True)
    context_length = models.IntegerField(null=True, blank=True)
    max_output_tokens = models.IntegerField(null=True, blank=True)
    supports_streaming = models.BooleanField(default=True)
    supports_vision = models.BooleanField(default=False)
    supports_function_calling = models.BooleanField(default=False)
    supports_json_mode = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "model_pricing"
        ordering = ["model_id"]

    def __str__(self):
        return self.model_id


class UserRequestQuota(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("expired", "Expired"),
        ("depleted", "Depleted"),
        ("disabled", "Disabled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="request_quotas")
    model_scope = models.CharField(max_length=200)
    total_count = models.IntegerField(default=0)
    used_count = models.IntegerField(default=0)
    remaining_count = models.IntegerField(default=0)
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "user_request_quotas"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status", "remaining_count"], name="quota_user_status_rem_idx"),
            models.Index(fields=["user", "expires_at"], name="quota_user_expires_idx"),
        ]

    def __str__(self):
        return f"{self.user.username} {self.model_scope} {self.remaining_count}/{self.total_count}"


class ApiKey(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.ForeignKey(Provider, on_delete=models.SET_NULL, null=True, blank=True, related_name="api_keys")
    name = models.CharField(max_length=200, blank=True, default="")
    key_hash = models.CharField(max_length=64, unique=True)
    key_value = models.TextField(blank=True, default="")
    key_prefix = models.CharField(max_length=50, blank=True, default="")
    is_active = models.BooleanField(default=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    rate_limit_per_minute = models.IntegerField(null=True, blank=True)
    daily_limit_usd = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    total_requests = models.IntegerField(default=0)
    total_cost_usd = models.DecimalField(max_digits=14, decimal_places=6, default=Decimal("0"))
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="api_keys")
    tags = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "api_keys"
        ordering = ["-created_at"]
        verbose_name = "API Key"
        verbose_name_plural = "API Keys"

    def __str__(self):
        return self.name or self.key_prefix


class RequestLog(models.Model):
    request_id = models.CharField(max_length=100, unique=True)
    provider = models.ForeignKey(Provider, on_delete=models.SET_NULL, null=True, blank=True)
    api_key = models.ForeignKey(ApiKey, on_delete=models.SET_NULL, null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    app_type = models.CharField(max_length=20, blank=True, default="")
    model = models.CharField(max_length=200, blank=True, default="")
    request_model = models.CharField(max_length=200, blank=True, default="")
    input_tokens = models.IntegerField(default=0)
    output_tokens = models.IntegerField(default=0)
    cache_read_tokens = models.IntegerField(default=0)
    cache_creation_tokens = models.IntegerField(default=0)
    input_cost_usd = models.DecimalField(max_digits=12, decimal_places=8, default=Decimal("0"))
    output_cost_usd = models.DecimalField(max_digits=12, decimal_places=8, default=Decimal("0"))
    cache_read_cost_usd = models.DecimalField(max_digits=12, decimal_places=8, default=Decimal("0"))
    cache_creation_cost_usd = models.DecimalField(max_digits=12, decimal_places=8, default=Decimal("0"))
    total_cost_usd = models.DecimalField(max_digits=12, decimal_places=8, default=Decimal("0"))
    revenue_amount_usd = models.DecimalField(max_digits=12, decimal_places=8, default=Decimal("0"))
    gross_profit_usd = models.DecimalField(max_digits=12, decimal_places=8, default=Decimal("0"))
    cost_multiplier = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal("1.0"))
    charge_mode = models.CharField(max_length=30, blank=True, default="")
    charged_credits = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal("0"))
    charged_quota = models.ForeignKey(UserRequestQuota, on_delete=models.SET_NULL, null=True, blank=True)
    quota_count_before = models.IntegerField(null=True, blank=True)
    quota_count_after = models.IntegerField(null=True, blank=True)
    credit_balance_before = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True)
    credit_balance_after = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True)
    is_refunded = models.BooleanField(default=False)
    latency_ms = models.IntegerField(null=True, blank=True)
    first_token_ms = models.IntegerField(null=True, blank=True)
    status_code = models.IntegerField(default=0)
    error_message = models.TextField(blank=True, default="")
    error_type = models.CharField(max_length=100, blank=True, default="")
    is_streaming = models.BooleanField(default=False)
    client_ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, default="")
    session_id = models.CharField(max_length=100, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "request_logs"
        ordering = ["-created_at"]

    def __str__(self):
        return self.request_id


class UsageDailyRollup(models.Model):
    date = models.DateField()
    hour = models.IntegerField(null=True, blank=True)
    provider = models.ForeignKey(Provider, on_delete=models.SET_NULL, null=True, blank=True)
    api_key = models.ForeignKey(ApiKey, on_delete=models.SET_NULL, null=True, blank=True)
    model = models.CharField(max_length=200, blank=True, default="")
    app_type = models.CharField(max_length=20, blank=True, default="")
    request_count = models.IntegerField(default=0)
    success_count = models.IntegerField(default=0)
    failure_count = models.IntegerField(default=0)
    input_tokens = models.BigIntegerField(default=0)
    output_tokens = models.BigIntegerField(default=0)
    cache_read_tokens = models.BigIntegerField(default=0)
    cache_creation_tokens = models.BigIntegerField(default=0)
    total_cost_usd = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal("0"))
    avg_latency_ms = models.IntegerField(null=True, blank=True)
    min_latency_ms = models.IntegerField(null=True, blank=True)
    max_latency_ms = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "usage_daily_rollups"
        unique_together = [("date", "hour", "provider", "model")]
        ordering = ["-date", "-hour"]

    def __str__(self):
        return f"{self.date} h{self.hour} {self.model}"


class ProviderHealth(models.Model):
    STATUS_CHOICES = [
        ("healthy", "Healthy"),
        ("degraded", "Degraded"),
        ("unhealthy", "Unhealthy"),
        ("unknown", "Unknown"),
    ]

    provider = models.OneToOneField(Provider, on_delete=models.CASCADE, primary_key=True, related_name="health")
    app_type = models.CharField(max_length=20, default="generic")
    is_healthy = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="unknown")
    consecutive_failures = models.IntegerField(default=0)
    failure_rate = models.FloatField(default=0.0)
    avg_response_time_ms = models.IntegerField(null=True, blank=True)
    last_response_time_ms = models.IntegerField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_failure_at = models.DateTimeField(null=True, blank=True)
    last_check_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_health"

    def __str__(self):
        return f"{self.provider.name} - {self.status}"


class ProviderModelHealth(models.Model):
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="model_health")
    model_id = models.CharField(max_length=200)
    is_healthy = models.BooleanField(default=True)
    error_message = models.TextField(blank=True, default="")
    latency_ms = models.IntegerField(null=True, blank=True)
    last_check_at = models.DateTimeField(null=True, blank=True)
    checked_by = models.CharField(max_length=100, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_model_health"
        unique_together = [("provider", "model_id")]

    def __str__(self):
        return f"{self.provider.name} - {self.model_id}"


class GatewaySettings(models.Model):
    """Singleton model for gateway runtime configuration.

    Admin can override these values via Web UI.  When a field is left at
    its default, ``GatewayConfigService.get()`` falls back to the
    environment-variable / settings.py value.
    """

    # ── Thinking 控制 ──────────────────────────────────────────────────────
    thinking_mode = models.CharField(
        max_length=20,
        default="force_disable",
        choices=[
            ("force_disable", "强制关闭"),
            ("force_enable", "强制开启"),
            ("user_choice", "自主选择"),
        ],
        help_text="Anthropic extended thinking 控制策略",
    )

    # ── 请求调度 ──────────────────────────────────────────────────────────
    provider_selection_mode = models.CharField(
        max_length=20,
        default="load_balance",
        choices=[
            ("load_balance", "负载均衡"),
            ("speed_priority", "速度优先"),
        ],
    )
    provider_cache_enabled = models.BooleanField(default=True)
    provider_cache_ttl = models.IntegerField(default=30)
    max_provider_attempts = models.IntegerField(default=4)
    max_key_attempts_per_provider = models.IntegerField(default=3)
    failover_enabled = models.BooleanField(default=True)
    failover_max_attempts = models.IntegerField(default=3)

    # ── 超时与连接 ────────────────────────────────────────────────────────
    request_timeout = models.IntegerField(default=120, help_text="非流式请求超时(秒)")
    stream_timeout = models.IntegerField(default=300, help_text="流式请求超时(秒)")
    upstream_connect_timeout = models.IntegerField(default=10, help_text="上游连接超时(秒)")

    # ── 熔断与错误处理 ────────────────────────────────────────────────────
    cb_failure_threshold = models.IntegerField(default=5, help_text="熔断失败阈值")
    cb_recovery_timeout = models.IntegerField(default=60, help_text="熔断恢复超时(秒)")
    cooldown_auth_error = models.IntegerField(default=600, help_text="认证错误冷却(秒)")
    cooldown_rate_limit = models.IntegerField(default=30, help_text="限流冷却(秒)")
    cooldown_server_error = models.IntegerField(default=120, help_text="服务器错误冷却(秒)")
    cooldown_quota_exhausted = models.IntegerField(default=3600, help_text="配额耗尽冷却(秒)")
    cooldown_timeout = models.IntegerField(default=60, help_text="超时冷却(秒)")

    # ── Token 优化 ────────────────────────────────────────────────────────
    prompt_caching_enabled = models.BooleanField(default=False)
    max_tokens_cap = models.IntegerField(default=4096, help_text="全局 max_tokens 上限")
    default_max_tokens = models.IntegerField(default=2048, help_text="默认 max_tokens")

    # ── 日志与追踪 ────────────────────────────────────────────────────────
    log_level = models.CharField(
        max_length=10,
        default="INFO",
        choices=[
            ("DEBUG", "Debug"),
            ("INFO", "Info"),
            ("WARNING", "Warning"),
            ("ERROR", "Error"),
        ],
    )
    request_trace_enabled = models.BooleanField(default=True)
    log_request_body = models.BooleanField(default=False)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gateway_settings"
        verbose_name = "网关设置"
        verbose_name_plural = verbose_name

    @classmethod
    def load(cls):
        """Get-or-create the singleton row."""
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return f"GatewaySettings (updated {self.updated_at})"
