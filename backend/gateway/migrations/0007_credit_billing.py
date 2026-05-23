from decimal import Decimal
import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0006_delete_marketmodelprice"),
    ]

    operations = [
        migrations.AddField(
            model_name="modelpricing",
            name="fixed_request_cost_usd",
            field=models.DecimalField(
                decimal_places=8,
                default=Decimal("0"),
                max_digits=12,
            ),
        ),
        migrations.AddField(
            model_name="modelpricing",
            name="usd_cny_rate",
            field=models.DecimalField(
                decimal_places=4,
                default=Decimal("7.2000"),
                max_digits=8,
            ),
        ),
        migrations.AddField(
            model_name="modelpricing",
            name="cost_buffer",
            field=models.DecimalField(
                decimal_places=4,
                default=Decimal("1.2000"),
                max_digits=8,
            ),
        ),
        migrations.AddField(
            model_name="modelpricing",
            name="markup",
            field=models.DecimalField(
                decimal_places=4,
                default=Decimal("2.0000"),
                max_digits=8,
            ),
        ),
        migrations.AddField(
            model_name="modelpricing",
            name="credits_per_cny",
            field=models.DecimalField(
                decimal_places=4,
                default=Decimal("100.0000"),
                max_digits=12,
            ),
        ),
        migrations.AddField(
            model_name="modelpricing",
            name="min_charge_credits",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0.010000"),
                max_digits=12,
            ),
        ),
        migrations.AddField(
            model_name="modelpricing",
            name="request_quota_supported",
            field=models.BooleanField(default=True),
        ),
        migrations.CreateModel(
            name="UserRequestQuota",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("model_scope", models.CharField(max_length=200)),
                ("total_count", models.IntegerField(default=0)),
                ("used_count", models.IntegerField(default=0)),
                ("remaining_count", models.IntegerField(default=0)),
                ("starts_at", models.DateTimeField(blank=True, null=True)),
                ("expires_at", models.DateTimeField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("active", "Active"),
                            ("expired", "Expired"),
                            ("depleted", "Depleted"),
                            ("disabled", "Disabled"),
                        ],
                        default="active",
                        max_length=20,
                    ),
                ),
                ("notes", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="request_quotas",
                        to="gateway.user",
                    ),
                ),
            ],
            options={
                "db_table": "user_request_quotas",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddField(
            model_name="requestlog",
            name="charge_mode",
            field=models.CharField(blank=True, default="", max_length=30),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="charged_credits",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                max_digits=16,
            ),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="credit_balance_before",
            field=models.DecimalField(
                blank=True,
                decimal_places=6,
                max_digits=16,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="credit_balance_after",
            field=models.DecimalField(
                blank=True,
                decimal_places=6,
                max_digits=16,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="is_refunded",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="charged_quota",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to="gateway.userrequestquota",
            ),
        ),
    ]
