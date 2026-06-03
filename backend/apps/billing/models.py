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
    "UserRequestQuota",
]
