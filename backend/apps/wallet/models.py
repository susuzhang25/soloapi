"""Wallet domain models."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models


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
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="transactions", verbose_name="用户")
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
        settings.AUTH_USER_MODEL,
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


class CreditAccount(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("disabled", "Disabled"),
        ("suspended", "Suspended"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product_user = models.ForeignKey(
        "products.ProductUser",
        on_delete=models.PROTECT,
        related_name="credit_accounts",
    )
    workspace_product = models.ForeignKey(
        "products.WorkspaceProduct",
        on_delete=models.PROTECT,
        related_name="credit_accounts",
    )
    account = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="credit_accounts",
    )
    credit_type = models.CharField(max_length=64, default="credit")
    currency = models.CharField(max_length=16, default="credit")
    balance = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal("0"))
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="active")
    version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "credit_accounts"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["product_user", "credit_type"], name="uniq_ca_product_user_type"),
            models.CheckConstraint(condition=models.Q(balance__gte=0), name="credit_account_balance_nonneg"),
        ]
        indexes = [
            models.Index(fields=["account", "status"], name="ca_account_status_idx"),
            models.Index(fields=["workspace_product", "status"], name="ca_product_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.product_user_id} {self.credit_type}: {self.balance}"


class CreditLedgerEntry(models.Model):
    DIRECTION_CHOICES = [
        ("credit", "Credit"),
        ("debit", "Debit"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    credit_account = models.ForeignKey(
        CreditAccount,
        on_delete=models.PROTECT,
        related_name="ledger_entries",
    )
    direction = models.CharField(max_length=16, choices=DIRECTION_CHOICES)
    amount = models.DecimalField(max_digits=18, decimal_places=6)
    balance_before = models.DecimalField(max_digits=18, decimal_places=6)
    balance_after = models.DecimalField(max_digits=18, decimal_places=6)
    reason = models.CharField(max_length=64)
    source_type = models.CharField(max_length=64)
    source_id = models.CharField(max_length=128)
    idempotency_key = models.CharField(max_length=255, unique=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "credit_ledger_entries"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["credit_account", "created_at"], name="cle_account_created_idx"),
            models.Index(fields=["source_type", "source_id"], name="cle_source_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.credit_account_id} {self.direction} {self.amount}"


__all__ = ["Transaction", "CreditAccount", "CreditLedgerEntry"]
