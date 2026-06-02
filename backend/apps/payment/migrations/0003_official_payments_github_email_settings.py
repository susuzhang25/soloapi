from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payment", "0002_lemonsqueezy_google_settings"),
    ]

    operations = [
        migrations.AddField("paymentsettings", "stripe_enabled", models.BooleanField(default=False)),
        migrations.AddField(
            "paymentsettings", "stripe_secret_key", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField(
            "paymentsettings", "stripe_webhook_secret", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField(
            "paymentsettings", "stripe_price_currency", models.CharField(blank=True, default="USD", max_length=10)
        ),
        migrations.AddField("paymentsettings", "alipay_enabled", models.BooleanField(default=False)),
        migrations.AddField("paymentsettings", "alipay_app_id", models.CharField(blank=True, default="", max_length=64)),
        migrations.AddField("paymentsettings", "alipay_private_key", models.TextField(blank=True, default="")),
        migrations.AddField("paymentsettings", "alipay_public_key", models.TextField(blank=True, default="")),
        migrations.AddField(
            "paymentsettings",
            "alipay_gateway_url",
            models.CharField(blank=True, default="https://openapi.alipay.com/gateway.do", max_length=255),
        ),
        migrations.AddField("paymentsettings", "wechat_pay_enabled", models.BooleanField(default=False)),
        migrations.AddField(
            "paymentsettings", "wechat_pay_app_id", models.CharField(blank=True, default="", max_length=64)
        ),
        migrations.AddField(
            "paymentsettings", "wechat_pay_mch_id", models.CharField(blank=True, default="", max_length=64)
        ),
        migrations.AddField(
            "paymentsettings", "wechat_pay_api_v3_key", models.CharField(blank=True, default="", max_length=64)
        ),
        migrations.AddField(
            "paymentsettings", "wechat_pay_cert_serial_no", models.CharField(blank=True, default="", max_length=128)
        ),
        migrations.AddField("paymentsettings", "wechat_pay_private_key", models.TextField(blank=True, default="")),
        migrations.AddField(
            "paymentsettings", "wechat_pay_platform_public_key", models.TextField(blank=True, default="")
        ),
        migrations.AddField(
            "paymentsettings",
            "wechat_pay_platform_public_key_id",
            models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField("paymentsettings", "github_login_enabled", models.BooleanField(default=False)),
        migrations.AddField(
            "paymentsettings", "github_client_id", models.CharField(blank=True, default="", max_length=128)
        ),
        migrations.AddField(
            "paymentsettings", "github_client_secret", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField("paymentsettings", "email_login_enabled", models.BooleanField(default=True)),
    ]
