"""Users domain models."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.text import slugify


class User(AbstractUser):
    email = models.EmailField(unique=True, verbose_name="email address")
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
        if self.email:
            self.email = self.email.strip().lower()
        else:
            base = slugify(self.username or str(self.id)) or str(self.id)
            self.email = f"{base}@soloapi.local"
        if not self.display_name:
            self.display_name = self.username
        super().save(*args, **kwargs)


class EmailVerificationCode(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(db_index=True)
    purpose = models.CharField(max_length=20, db_index=True)
    code_hash = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "email_verification_codes"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["email", "purpose", "consumed_at", "expires_at"]),
        ]

    def __str__(self):
        return f"{self.purpose}:{self.email}"


__all__ = ["EmailVerificationCode", "User"]
