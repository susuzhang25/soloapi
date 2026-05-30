import uuid
from decimal import Decimal

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("wallet", "0001_initial"),
        ("products", "0003_multitenant_product_models"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CreditAccount",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("credit_type", models.CharField(default="credit", max_length=64)),
                ("currency", models.CharField(default="credit", max_length=16)),
                ("balance", models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=18)),
                (
                    "status",
                    models.CharField(
                        choices=[("active", "Active"), ("disabled", "Disabled"), ("suspended", "Suspended")],
                        default="active",
                        max_length=32,
                    ),
                ),
                ("version", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="credit_accounts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "product_user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="credit_accounts",
                        to="products.productuser",
                    ),
                ),
                (
                    "workspace_product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="credit_accounts",
                        to="products.workspaceproduct",
                    ),
                ),
            ],
            options={
                "db_table": "credit_accounts",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["account", "status"], name="ca_account_status_idx"),
                    models.Index(fields=["workspace_product", "status"], name="ca_product_status_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("product_user", "credit_type"), name="uniq_ca_product_user_type"),
                    models.CheckConstraint(
                        condition=models.Q(("balance__gte", 0)), name="credit_account_balance_nonneg"
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="CreditLedgerEntry",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("direction", models.CharField(choices=[("credit", "Credit"), ("debit", "Debit")], max_length=16)),
                ("amount", models.DecimalField(decimal_places=6, max_digits=18)),
                ("balance_before", models.DecimalField(decimal_places=6, max_digits=18)),
                ("balance_after", models.DecimalField(decimal_places=6, max_digits=18)),
                ("reason", models.CharField(max_length=64)),
                ("source_type", models.CharField(max_length=64)),
                ("source_id", models.CharField(max_length=128)),
                ("idempotency_key", models.CharField(max_length=255, unique=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "credit_account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="ledger_entries",
                        to="wallet.creditaccount",
                    ),
                ),
            ],
            options={
                "db_table": "credit_ledger_entries",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["credit_account", "created_at"], name="cle_account_created_idx"),
                    models.Index(fields=["source_type", "source_id"], name="cle_source_idx"),
                ],
            },
        ),
    ]
