from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0027_deploymentintegration_environment"),
    ]

    operations = [
        migrations.AlterField(
            model_name="deploymentintegration",
            name="provider",
            field=models.CharField(
                choices=[
                    ("cloudflare", "Cloudflare"),
                    ("tencent", "Tencent Cloud"),
                    ("aliyun", "Alibaba Cloud"),
                    ("ssh", "SSH"),
                ],
                max_length=30,
                verbose_name="Provider",
            ),
        ),
    ]
