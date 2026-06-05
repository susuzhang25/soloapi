from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payment", "0007_paymentsettings_resend"),
    ]

    operations = [
        migrations.AddField(
            model_name="paymentsettings",
            name="google_client_secret",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
    ]
