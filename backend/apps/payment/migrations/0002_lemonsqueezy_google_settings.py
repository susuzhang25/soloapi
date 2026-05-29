from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payment", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="paymentsettings",
            name="lemonsqueezy_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="paymentsettings",
            name="lemonsqueezy_api_key",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="paymentsettings",
            name="lemonsqueezy_signing_secret",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="paymentsettings",
            name="lemonsqueezy_store_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="paymentsettings",
            name="lemonsqueezy_variant_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="paymentsettings",
            name="lemonsqueezy_test_mode",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="paymentsettings",
            name="google_login_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="paymentsettings",
            name="google_client_ids",
            field=models.TextField(blank=True, default=""),
        ),
    ]
