from decimal import Decimal, ROUND_HALF_UP

from django.db import migrations, models


def backfill_request_log_amounts(apps, schema_editor):
    RequestLog = apps.get_model("gateway", "RequestLog")
    ModelPricing = apps.get_model("gateway", "ModelPricing")
    pricing = {
        p.model_id.lower(): (p.usd_cny_rate, p.credits_per_cny)
        for p in ModelPricing.objects.all()
    }
    default_rate = Decimal("7.2")
    default_credits_per_cny = Decimal("100")

    for log in RequestLog.objects.all().only("id", "model", "charged_credits", "total_cost_usd"):
        usd_cny_rate, credits_per_cny = pricing.get(
            (log.model or "").lower(),
            (default_rate, default_credits_per_cny),
        )
        denominator = usd_cny_rate * credits_per_cny
        if denominator > 0 and log.charged_credits > 0:
            revenue = (log.charged_credits / denominator).quantize(
                Decimal("0.00000001"),
                rounding=ROUND_HALF_UP,
            )
        else:
            revenue = Decimal("0")
        log.revenue_amount_usd = revenue
        log.gross_profit_usd = revenue - log.total_cost_usd
        log.save(update_fields=["revenue_amount_usd", "gross_profit_usd"])


class Migration(migrations.Migration):

    dependencies = [
        ("gateway", "0010_alter_transaction_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="transaction",
            name="base_amount_usd",
            field=models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=16),
        ),
        migrations.AddField(
            model_name="transaction",
            name="exchange_rate",
            field=models.DecimalField(decimal_places=6, default=Decimal("1.000000"), max_digits=12),
        ),
        migrations.AddField(
            model_name="transaction",
            name="payment_amount",
            field=models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=16),
        ),
        migrations.AddField(
            model_name="transaction",
            name="payment_currency",
            field=models.CharField(blank=True, default="", max_length=10),
        ),
        migrations.AddField(
            model_name="transaction",
            name="payment_provider",
            field=models.CharField(blank=True, default="", max_length=50),
        ),
        migrations.AddField(
            model_name="transaction",
            name="payment_status",
            field=models.CharField(blank=True, default="", max_length=30),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="gross_profit_usd",
            field=models.DecimalField(decimal_places=8, default=Decimal("0"), max_digits=12),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="revenue_amount_usd",
            field=models.DecimalField(decimal_places=8, default=Decimal("0"), max_digits=12),
        ),
        migrations.RunPython(backfill_request_log_amounts, migrations.RunPython.noop),
    ]
