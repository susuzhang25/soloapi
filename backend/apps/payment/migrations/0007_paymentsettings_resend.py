from django.db import migrations, models


def copy_smtp_sender_to_resend(apps, schema_editor):
    PaymentSettings = apps.get_model("payment", "PaymentSettings")
    for settings in PaymentSettings.objects.all():
        changed = []
        if not settings.resend_from_email and getattr(settings, "smtp_from_email", ""):
            settings.resend_from_email = settings.smtp_from_email
            changed.append("resend_from_email")
        if not settings.resend_from_name and getattr(settings, "smtp_from_name", ""):
            settings.resend_from_name = settings.smtp_from_name
            changed.append("resend_from_name")
        if changed:
            settings.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [
        ("payment", "0006_paymentsettings_paddle_client_token"),
    ]

    operations = [
        migrations.AddField("paymentsettings", "resend_enabled", models.BooleanField(default=False)),
        migrations.AddField(
            "paymentsettings", "resend_api_key", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField("paymentsettings", "resend_from_email", models.EmailField(blank=True, default="")),
        migrations.AddField(
            "paymentsettings", "resend_from_name", models.CharField(blank=True, default="SoloAPI", max_length=100)
        ),
        migrations.RunPython(copy_smtp_sender_to_resend, migrations.RunPython.noop),
    ]
