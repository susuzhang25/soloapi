from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0030_platformdomain"),
    ]

    operations = [
        migrations.AddField(
            model_name="gatewaysettings",
            name="cdn_enabled",
            field=models.BooleanField(default=False, verbose_name="启用 CDN 加速"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="cdn_provider",
            field=models.CharField(
                blank=True,
                choices=[("cloudflare", "Cloudflare"), ("edgeone", "EdgeOne")],
                default="cloudflare",
                max_length=32,
                verbose_name="CDN 服务商",
            ),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="cdn_origin_host",
            field=models.CharField(blank=True, default="", max_length=255, verbose_name="CDN 源站地址"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="cdn_primary_domain",
            field=models.CharField(blank=True, default="soloapi.cloud", max_length=255, verbose_name="平台主域名"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="cdn_wildcard_domain",
            field=models.CharField(blank=True, default="*.soloapi.cloud", max_length=255, verbose_name="产品泛域名"),
        ),
    ]
