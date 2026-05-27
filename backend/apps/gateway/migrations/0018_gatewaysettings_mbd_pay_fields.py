from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("gateway", "0017_tx_reference_index"),
    ]

    operations = [
        migrations.AddField(
            model_name="gatewaysettings",
            name="mbd_enabled",
            field=models.BooleanField(default=False, verbose_name="启用面包多支付"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="mbd_app_id",
            field=models.CharField(blank=True, default="", max_length=64, verbose_name="面包多 App ID"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="mbd_app_key",
            field=models.CharField(blank=True, default="", max_length=128, verbose_name="面包多 App Key"),
        ),
    ]
