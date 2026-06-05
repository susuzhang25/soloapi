from decimal import Decimal

import uuid
from django.db import migrations, models


def seed_default_tiers(apps, schema_editor):
    MembershipTier = apps.get_model("billing", "MembershipTier")
    defaults = [
        {
            "code": "go",
            "name": "Go",
            "description": "适合轻量使用和个人试用。",
            "benefits": ["基础模型调用额度", "适合个人轻量使用"],
            "badge": "",
            "highlighted": False,
            "sort_order": 10,
        },
        {
            "code": "plus",
            "name": "Plus",
            "description": "适合稳定使用的个人和小团队。",
            "benefits": ["更高周期积分额度", "优先访问常用高性价比模型"],
            "badge": "推荐",
            "highlighted": True,
            "sort_order": 20,
        },
        {
            "code": "pro",
            "name": "Pro",
            "description": "适合高频调用和生产环境使用。",
            "benefits": ["更高周期积分额度", "适合生产环境高频调用"],
            "badge": "",
            "highlighted": False,
            "sort_order": 30,
        },
    ]
    for item in defaults:
        MembershipTier.objects.update_or_create(
            code=item["code"],
            defaults={
                **item,
                "annual_discount_percent": Decimal("16.67"),
                "activity_discount_percent": Decimal("0"),
                "is_active": True,
            },
        )


def unseed_default_tiers(apps, schema_editor):
    MembershipTier = apps.get_model("billing", "MembershipTier")
    MembershipTier.objects.filter(code__in=["go", "plus", "pro"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0005_creditpackage_payment_provider"),
    ]

    operations = [
        migrations.CreateModel(
            name="MembershipTier",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.SlugField(max_length=64, unique=True)),
                ("name", models.CharField(max_length=120)),
                ("description", models.TextField(blank=True, default="")),
                ("benefits", models.JSONField(blank=True, default=list)),
                ("badge", models.CharField(blank=True, default="", max_length=50)),
                ("highlighted", models.BooleanField(default=False)),
                (
                    "annual_discount_percent",
                    models.DecimalField(decimal_places=2, default=Decimal("16.67"), max_digits=5),
                ),
                (
                    "activity_discount_percent",
                    models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=5),
                ),
                ("is_active", models.BooleanField(default=True)),
                ("sort_order", models.IntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "membership_tiers",
                "ordering": ["sort_order", "name"],
            },
        ),
        migrations.AddIndex(
            model_name="membershiptier",
            index=models.Index(fields=["is_active", "sort_order"], name="tier_active_sort_idx"),
        ),
        migrations.AddConstraint(
            model_name="membershiptier",
            constraint=models.CheckConstraint(
                condition=models.Q(("annual_discount_percent__gte", 0)),
                name="tier_annual_discount_nonneg",
            ),
        ),
        migrations.AddConstraint(
            model_name="membershiptier",
            constraint=models.CheckConstraint(
                condition=models.Q(("annual_discount_percent__lte", 100)),
                name="tier_annual_discount_lte_100",
            ),
        ),
        migrations.AddConstraint(
            model_name="membershiptier",
            constraint=models.CheckConstraint(
                condition=models.Q(("activity_discount_percent__gte", 0)),
                name="tier_activity_discount_nonneg",
            ),
        ),
        migrations.AddConstraint(
            model_name="membershiptier",
            constraint=models.CheckConstraint(
                condition=models.Q(("activity_discount_percent__lte", 100)),
                name="tier_activity_discount_lte_100",
            ),
        ),
        migrations.RunPython(seed_default_tiers, reverse_code=unseed_default_tiers),
    ]
