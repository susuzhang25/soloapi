from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payment", "0003_official_payments_github_email_settings"),
    ]

    operations = [
        migrations.AddField("paymentsettings", "email_registration_enabled", models.BooleanField(default=True)),
        migrations.AddField("paymentsettings", "email_code_login_enabled", models.BooleanField(default=True)),
        migrations.AddField("paymentsettings", "smtp_enabled", models.BooleanField(default=False)),
        migrations.AddField("paymentsettings", "smtp_host", models.CharField(blank=True, default="", max_length=255)),
        migrations.AddField("paymentsettings", "smtp_port", models.PositiveIntegerField(default=587)),
        migrations.AddField(
            "paymentsettings", "smtp_username", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField(
            "paymentsettings", "smtp_password", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField("paymentsettings", "smtp_from_email", models.EmailField(blank=True, default="")),
        migrations.AddField(
            "paymentsettings", "smtp_from_name", models.CharField(blank=True, default="SoloAPI", max_length=100)
        ),
        migrations.AddField(
            "paymentsettings", "smtp_encryption", models.CharField(blank=True, default="starttls", max_length=20)
        ),
    ]
