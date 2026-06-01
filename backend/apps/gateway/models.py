import uuid
from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q


# ============================================================================
# ⚠️  WARNING: 模型归属混乱问题
# ============================================================================
# 以下模型定义在 gateway/models.py 中，但通过 app_label 指向其他 app
# 这是历史遗留的架构问题，导致：
# 1. 维护成本高：开发者需要在 gateway 模块中查找业务模型
# 2. 迁移风险高：数据库迁移文件分散，难以追踪
# 3. 跨 app 依赖强耦合：违反 Django 最佳实践
# 4. 排障成本高：问题定位困难，日志追踪复杂
#
# 计划：
# - 短期（已完成）：添加清晰的文档注释和导入别名
# - 中期（规划中）：创建迁移脚本，逐步将模型移回正确的 app
# - 长期（v2.0）：完成架构重构，建立守护规则
#
# 相关文档：docs/architecture/model_refactoring_plan.md
# ============================================================================


# ── Users App Models ──────────────────────────────────────────────────────
# 实际属于: apps.users
# 正确位置: apps/users/models.py
# 临时导入: from apps.users.models import User


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    display_name = models.CharField(max_length=200, blank=True, default="", verbose_name="显示名称")
    role = models.CharField(
        max_length=20,
        choices=[("admin", "管理员"), ("user", "普通用户")],
        default="user",
        verbose_name="角色",
    )
    status = models.CharField(
        max_length=20,
        choices=[("active", "启用"), ("disabled", "停用"), ("suspended", "已暂停")],
        default="active",
        verbose_name="状态",
    )
    balance = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        default=Decimal("0"),
        help_text="积分余额",
        verbose_name="余额",
    )
    notes = models.TextField(blank=True, default="", verbose_name="备注")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")
    last_login_at = models.DateTimeField(null=True, blank=True, verbose_name="最后登录时间")

    class Meta:
        app_label = "users"
        db_table = "users"
        ordering = ["-created_at"]
        verbose_name = "用户"
        verbose_name_plural = verbose_name

    def __str__(self):
        return self.username

    @property
    def is_admin(self):
        return self.role == "admin"

    def save(self, *args, **kwargs):
        if not self.display_name:
            self.display_name = self.username
        super().save(*args, **kwargs)


# ── Wallet App Models ─────────────────────────────────────────────────────
# 实际属于: apps.wallet
# 正确位置: apps/wallet/models.py
# 临时导入: from apps.wallet.models import Transaction


class Transaction(models.Model):
    TYPE_CHOICES = [
        ("recharge", "充值"),
        ("admin_grant", "管理员发放"),
        ("system_reward", "系统奖励"),
        ("usage_deduction", "用量扣减"),
        ("credit_recharge", "积分充值"),
        ("credit_grant", "积分发放"),
        ("credit_reward", "积分奖励"),
        ("credit_consume", "积分消费"),
        ("credit_refund", "积分退款"),
        ("admin_adjustment", "管理员调整"),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="transactions", verbose_name="用户")
    type = models.CharField(max_length=20, choices=TYPE_CHOICES, verbose_name="交易类型")
    amount = models.DecimalField(max_digits=16, decimal_places=6, verbose_name="金额")
    payment_amount = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal("0"), verbose_name="支付金额")
    payment_currency = models.CharField(max_length=10, blank=True, default="", verbose_name="支付货币")
    base_amount_usd = models.DecimalField(
        max_digits=16, decimal_places=6, default=Decimal("0"), verbose_name="美元基准金额"
    )
    exchange_rate = models.DecimalField(
        max_digits=12, decimal_places=6, default=Decimal("1.000000"), verbose_name="汇率"
    )
    payment_provider = models.CharField(max_length=50, blank=True, default="", verbose_name="支付渠道")
    payment_status = models.CharField(max_length=30, blank=True, default="", verbose_name="支付状态")
    balance_before = models.DecimalField(max_digits=16, decimal_places=6, verbose_name="变动前余额")
    balance_after = models.DecimalField(max_digits=16, decimal_places=6, verbose_name="变动后余额")
    description = models.TextField(blank=True, default="", verbose_name="描述")
    operator = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="operated_transactions",
        verbose_name="操作人",
    )
    reference_type = models.CharField(max_length=50, blank=True, default="", verbose_name="关联类型")
    reference_id = models.CharField(max_length=100, blank=True, default="", verbose_name="关联ID")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")

    class Meta:
        app_label = "wallet"
        db_table = "transactions"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "created_at"], name="tx_user_created_idx"),
            models.Index(fields=["reference_type", "reference_id"], name="tx_reference_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["type", "reference_type", "reference_id"],
                condition=~models.Q(reference_type="") & ~models.Q(reference_id=""),
                name="uniq_tx_type_reference",
            ),
        ]
        verbose_name = "交易记录"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.user.username} {self.type} {self.amount}"


# ── Gateway App Models (正确归属) ─────────────────────────────────────────
# 以下模型正确属于 gateway app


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


# ── Products App Models ───────────────────────────────────────────────────
# 实际属于: apps.products
# 正确位置: apps/products/models.py
# 临时导入: from apps.products.models import ModelPricing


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
        app_label = "products"
        db_table = "model_pricing"
        ordering = ["model_id"]
        verbose_name = "模型定价"
        verbose_name_plural = verbose_name

    def __str__(self):
        return self.model_id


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


# ── Billing App Models ────────────────────────────────────────────────────
# 实际属于: apps.billing
# 正确位置: apps/billing/models.py
# 临时导入: from apps.billing.models import UserRequestQuota, CreditPackage, CreditRechargeOrder


class UserRequestQuota(models.Model):
    STATUS_CHOICES = [
        ("active", "生效中"),
        ("expired", "已过期"),
        ("depleted", "已耗尽"),
        ("disabled", "已停用"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="request_quotas", verbose_name="用户")
    model_scope = models.CharField(max_length=200, verbose_name="模型范围")
    total_count = models.IntegerField(default=0, verbose_name="总次数")
    used_count = models.IntegerField(default=0, verbose_name="已使用次数")
    remaining_count = models.IntegerField(default=0, verbose_name="剩余次数")
    starts_at = models.DateTimeField(null=True, blank=True, verbose_name="开始时间")
    expires_at = models.DateTimeField(null=True, blank=True, verbose_name="过期时间")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active", verbose_name="状态")
    notes = models.TextField(blank=True, default="", verbose_name="备注")
    reference_type = models.CharField(max_length=50, blank=True, default="", verbose_name="关联类型")
    reference_id = models.CharField(max_length=100, blank=True, default="", verbose_name="关联ID")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    account = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, related_name="scoped_request_quotas"
    )
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="request_quotas",
    )
    product_user = models.ForeignKey(
        "products.ProductUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="request_quotas",
    )

    class Meta:
        app_label = "billing"
        db_table = "user_request_quotas"
        ordering = ["-created_at"]
        verbose_name = "用户请求配额"
        verbose_name_plural = verbose_name
        indexes = [
            models.Index(fields=["user", "status", "remaining_count"], name="quota_user_status_rem_idx"),
            models.Index(fields=["user", "expires_at"], name="quota_user_expires_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["reference_type", "reference_id"],
                condition=~Q(reference_type="") & ~Q(reference_id=""),
                name="uniq_quota_reference",
            ),
            models.CheckConstraint(condition=Q(total_count__gte=0), name="quota_total_count_nonneg"),
            models.CheckConstraint(condition=Q(used_count__gte=0), name="quota_used_count_nonneg"),
            models.CheckConstraint(condition=Q(remaining_count__gte=0), name="quota_remaining_count_nonneg"),
        ]

    def __str__(self):
        return f"{self.user.username} {self.model_scope} {self.remaining_count}/{self.total_count}"


class CreditPackage(models.Model):
    PACKAGE_TYPE_CHOICES = [
        ("credit", "Credit"),
        ("request_quota", "Request quota"),
        ("mixed", "Mixed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    name = models.CharField(max_length=120, verbose_name="Name")
    description = models.TextField(blank=True, default="", verbose_name="Description")
    package_type = models.CharField(max_length=30, choices=PACKAGE_TYPE_CHOICES, default="credit")
    price_amount = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0"))
    price_currency = models.CharField(max_length=10, default="CNY")
    credit_amount = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal("0"))
    request_count = models.IntegerField(default=0)
    model_scope = models.CharField(max_length=200, blank=True, default="*")
    valid_days = models.IntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "billing"
        db_table = "credit_packages"
        ordering = ["sort_order", "price_amount", "created_at"]
        indexes = [
            models.Index(fields=["is_active", "sort_order"], name="pkg_active_sort_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(price_amount__gte=0), name="credit_pkg_price_nonneg"),
            models.CheckConstraint(condition=Q(credit_amount__gte=0), name="credit_pkg_credit_nonneg"),
            models.CheckConstraint(condition=Q(request_count__gte=0), name="credit_pkg_request_nonneg"),
            models.CheckConstraint(
                condition=Q(valid_days__isnull=True) | Q(valid_days__gt=0),
                name="credit_pkg_valid_days_positive",
            ),
        ]

    def __str__(self):
        return self.name


class CreditRechargeOrder(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("paid", "Paid"),
        ("granted", "Granted"),
        ("cancelled", "Cancelled"),
        ("expired", "Expired"),
        ("refunded", "Refunded"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    order_no = models.CharField(max_length=40, unique=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="recharge_orders")
    account = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, related_name="scoped_recharge_orders"
    )
    legacy_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="legacy_recharge_orders"
    )
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recharge_orders",
    )
    product_user = models.ForeignKey(
        "products.ProductUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recharge_orders",
    )
    credit_account = models.ForeignKey(
        "wallet.CreditAccount",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recharge_orders",
    )
    package = models.ForeignKey(
        CreditPackage, on_delete=models.SET_NULL, null=True, blank=True, related_name="recharge_orders"
    )
    package_name = models.CharField(max_length=120, blank=True, default="")
    package_type = models.CharField(max_length=30, blank=True, default="")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="pending")
    price_amount = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0"))
    price_currency = models.CharField(max_length=10, default="CNY")
    credit_amount = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal("0"))
    request_count = models.IntegerField(default=0)
    model_scope = models.CharField(max_length=200, blank=True, default="")
    valid_days = models.IntegerField(null=True, blank=True)
    payment_provider = models.CharField(max_length=50, blank=True, default="")
    payment_trade_no = models.CharField(max_length=100, blank=True, default="")
    paid_at = models.DateTimeField(null=True, blank=True)
    granted_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "billing"
        db_table = "credit_recharge_orders"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status", "created_at"], name="order_user_status_idx"),
            models.Index(fields=["status", "created_at"], name="order_status_created_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(price_amount__gte=0), name="recharge_order_price_nonneg"),
            models.CheckConstraint(condition=Q(credit_amount__gte=0), name="recharge_order_credit_nonneg"),
            models.CheckConstraint(condition=Q(request_count__gte=0), name="recharge_order_request_nonneg"),
            models.CheckConstraint(
                condition=Q(valid_days__isnull=True) | Q(valid_days__gt=0),
                name="recharge_order_valid_days_positive",
            ),
        ]

    def __str__(self):
        return self.order_no


class ApiKey(models.Model):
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

    class Meta:
        db_table = "api_keys"
        ordering = ["-created_at"]
        verbose_name = "API 密钥"
        verbose_name_plural = "API 密钥"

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

    class Meta:
        db_table = "request_logs"
        ordering = ["-created_at"]
        verbose_name = "请求日志"
        verbose_name_plural = verbose_name
        indexes = [
            models.Index(fields=["api_key_id", "created_at"], name="rl_api_key_created_idx"),
            models.Index(fields=["user", "created_at"], name="rl_user_created_idx"),
            models.Index(fields=["created_at"], name="rl_created_at_idx"),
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
