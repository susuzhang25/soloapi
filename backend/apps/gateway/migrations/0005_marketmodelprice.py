from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0004_alter_providertemplate_slug"),
    ]

    operations = [
        migrations.CreateModel(
            name="MarketModelPrice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("source", models.CharField(default="openrouter", max_length=50)),
                ("source_model_id", models.CharField(max_length=200)),
                ("normalized_name", models.CharField(blank=True, default="", max_length=200)),
                ("display_name", models.CharField(blank=True, default="", max_length=200)),
                ("input_cost_per_million", models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=10)),
                ("output_cost_per_million", models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=10)),
                (
                    "cache_read_cost_per_million",
                    models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=10),
                ),
                (
                    "cache_creation_cost_per_million",
                    models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=10),
                ),
                ("context_length", models.IntegerField(blank=True, null=True)),
                ("max_output_tokens", models.IntegerField(blank=True, null=True)),
                ("supports_streaming", models.BooleanField(default=True)),
                ("supports_vision", models.BooleanField(default=False)),
                ("supports_function_calling", models.BooleanField(default=False)),
                ("supports_json_mode", models.BooleanField(default=False)),
                ("is_active", models.BooleanField(default=True)),
                ("raw_payload", models.JSONField(blank=True, default=dict)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "market_model_prices",
                "ordering": ["source", "source_model_id"],
                "unique_together": {("source", "source_model_id")},
            },
        ),
    ]
