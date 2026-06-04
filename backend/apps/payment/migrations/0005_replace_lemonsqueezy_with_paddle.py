from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payment", "0004_email_smtp_settings"),
    ]

    operations = [
        migrations.AddField("paymentsettings", "paddle_enabled", models.BooleanField(default=False)),
        migrations.AddField(
            "paymentsettings", "paddle_api_key", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField(
            "paymentsettings", "paddle_webhook_secret", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField("paymentsettings", "paddle_sandbox", models.BooleanField(default=False)),
        migrations.RemoveField("paymentsettings", "lemonsqueezy_enabled"),
        migrations.RemoveField("paymentsettings", "lemonsqueezy_api_key"),
        migrations.RemoveField("paymentsettings", "lemonsqueezy_signing_secret"),
        migrations.RemoveField("paymentsettings", "lemonsqueezy_store_id"),
        migrations.RemoveField("paymentsettings", "lemonsqueezy_variant_id"),
        migrations.RemoveField("paymentsettings", "lemonsqueezy_test_mode"),
    ]
