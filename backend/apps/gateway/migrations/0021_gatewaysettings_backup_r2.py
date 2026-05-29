from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("gateway", "0020_virtualmodel_requestlog_requested_model_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_auto_enabled",
            field=models.BooleanField(default=True, verbose_name="启用自动备份"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_frequency",
            field=models.CharField(
                choices=[("daily", "每天"), ("weekly", "每周"), ("monthly", "每月")],
                default="weekly",
                max_length=20,
                verbose_name="备份频率",
            ),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_last_run_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="上次自动备份时间"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_enabled",
            field=models.BooleanField(default=False, verbose_name="启用 Cloudflare R2 备份上传"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_account_id",
            field=models.CharField(blank=True, default="", max_length=64, verbose_name="Cloudflare Account ID"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_bucket",
            field=models.CharField(blank=True, default="", max_length=255, verbose_name="Cloudflare R2 Bucket"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_access_key_id",
            field=models.CharField(blank=True, default="", max_length=128, verbose_name="R2 Access Key ID"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_secret_access_key",
            field=models.TextField(blank=True, default="", verbose_name="R2 Secret Access Key"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_endpoint_url",
            field=models.URLField(blank=True, default="", max_length=500, verbose_name="R2 Endpoint URL"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_prefix",
            field=models.CharField(blank=True, default="soloapi-backups", max_length=255, verbose_name="R2 对象前缀"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_last_upload_key",
            field=models.CharField(blank=True, default="", max_length=512, verbose_name="上次 R2 对象"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_last_upload_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="上次 R2 上传时间"),
        ),
        migrations.AddField(
            model_name="gatewaysettings",
            name="backup_r2_last_error",
            field=models.TextField(blank=True, default="", verbose_name="上次 R2 上传错误"),
        ),
    ]
