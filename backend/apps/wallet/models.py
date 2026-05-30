"""Wallet domain models."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from gateway.models import Transaction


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
