"""Billing domain models."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q


class UserRequestQuota(models.Model):
    STATUS_CHOICES = [
        ("active", "生效中"),
        ("expired", "已过期"),
        ("depleted", "已耗尽"),
        ("disabled", "已停用"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, verbose_name="ID")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="request_quotas", verbose_name="用户")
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
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="scoped_request_quotas",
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
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="credit_packages",
    )
    name = models.CharField(max_length=120, verbose_name="Name")
    description = models.TextField(blank=True, default="", verbose_name="Description")
    package_type = models.CharField(max_length=30, choices=PACKAGE_TYPE_CHOICES, default="credit")
    price_amount = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0"))
    price_currency = models.CharField(max_length=10, default="CNY")
    payment_provider = models.CharField(max_length=50, blank=True, default="wx")
    credit_amount = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal("0"))
    request_count = models.IntegerField(default=0)
    model_scope = models.CharField(max_length=200, blank=True, default="*")
    valid_days = models.IntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "credit_packages"
        ordering = ["sort_order", "price_amount", "created_at"]
        indexes = [
            models.Index(fields=["is_active", "sort_order"], name="pkg_active_sort_idx"),
            models.Index(fields=["workspace_product", "is_active"], name="pkg_product_active_idx"),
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


class Plan(models.Model):
    INTERVAL_CHOICES = [
        ("month", "Month"),
        ("year", "Year"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="billing_plans",
    )
    slug = models.SlugField(max_length=120)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    plan_code = models.CharField(max_length=120, blank=True, default="")
    monthly_credits = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal("0"))
    billing_interval = models.CharField(max_length=16, choices=INTERVAL_CHOICES, default="month")
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "plans"
        ordering = ["sort_order", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["workspace_product", "slug"], name="uniq_plan_product_slug"),
            models.CheckConstraint(condition=Q(monthly_credits__gte=0), name="plan_monthly_credits_nonneg"),
        ]
        indexes = [
            models.Index(fields=["workspace_product", "is_active"], name="plan_product_active_idx"),
            models.Index(fields=["slug", "is_active"], name="plan_slug_active_idx"),
        ]

    def __str__(self) -> str:
        return self.name


class MembershipTier(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    benefits = models.JSONField(default=list, blank=True)
    badge = models.CharField(max_length=50, blank=True, default="")
    highlighted = models.BooleanField(default=False)
    annual_discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("16.67"))
    activity_discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "membership_tiers"
        ordering = ["sort_order", "name"]
        indexes = [
            models.Index(fields=["is_active", "sort_order"], name="tier_active_sort_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(annual_discount_percent__gte=0), name="tier_annual_discount_nonneg"),
            models.CheckConstraint(condition=Q(annual_discount_percent__lte=100), name="tier_annual_discount_lte_100"),
            models.CheckConstraint(condition=Q(activity_discount_percent__gte=0), name="tier_activity_discount_nonneg"),
            models.CheckConstraint(condition=Q(activity_discount_percent__lte=100), name="tier_activity_discount_lte_100"),
        ]

    def __str__(self) -> str:
        return self.name


class PaymentPriceMapping(models.Model):
    ITEM_TYPE_CHOICES = [
        ("subscription", "Subscription"),
        ("credit_pack", "Credit pack"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=50, default="paddle")
    price_id = models.CharField(max_length=100)
    item_type = models.CharField(max_length=32, choices=ITEM_TYPE_CHOICES)
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="payment_price_mappings",
    )
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, null=True, blank=True, related_name="price_mappings")
    credit_pack = models.ForeignKey(
        CreditPackage,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="price_mappings",
    )
    is_active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payment_price_mappings"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "price_id"], name="uniq_payment_provider_price"),
        ]
        indexes = [
            models.Index(fields=["provider", "item_type", "is_active"], name="ppm_provider_type_active_idx"),
            models.Index(fields=["workspace_product", "is_active"], name="ppm_product_active_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.price_id}"


class Subscription(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("trialing", "Trialing"),
        ("past_due", "Past due"),
        ("paused", "Paused"),
        ("canceled", "Canceled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=50, default="paddle")
    provider_subscription_id = models.CharField(max_length=100)
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE, related_name="subscriptions")
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.CASCADE,
        related_name="subscriptions",
    )
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="active")
    current_period_starts_at = models.DateTimeField(null=True, blank=True)
    current_period_ends_at = models.DateTimeField(null=True, blank=True)
    canceled_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "subscriptions"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "provider_subscription_id"], name="uniq_subscription_provider_id"),
        ]
        indexes = [
            models.Index(fields=["workspace", "status"], name="sub_workspace_status_idx"),
            models.Index(fields=["workspace_product", "status"], name="sub_product_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.provider_subscription_id}"


class PaymentEvent(models.Model):
    STATUS_CHOICES = [
        ("received", "Received"),
        ("processed", "Processed"),
        ("ignored", "Ignored"),
        ("failed", "Failed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=50, default="paddle")
    provider_event_id = models.CharField(max_length=100)
    event_type = models.CharField(max_length=100)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="received")
    error = models.TextField(blank=True, default="")
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment_events"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "provider_event_id"], name="uniq_payment_provider_event"),
        ]
        indexes = [
            models.Index(fields=["provider", "event_type"], name="payment_event_type_idx"),
            models.Index(fields=["status", "created_at"], name="payment_event_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.provider_event_id}"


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
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recharge_orders")
    account = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="scoped_recharge_orders",
    )
    legacy_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="legacy_recharge_orders",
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

__all__ = [
    "CreditPackage",
    "CreditRechargeOrder",
    "PaymentEvent",
    "PaymentPriceMapping",
    "Plan",
    "Subscription",
    "UserRequestQuota",
]
