from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0026_backupplan_retention_count_backupfilerecord"),
    ]

    operations = [
        migrations.AddField(
            model_name="deploymentintegration",
            name="environment",
            field=models.CharField(
                choices=[
                    ("shared", "Shared"),
                    ("dev", "Development"),
                    ("staging", "Staging"),
                    ("production", "Production"),
                ],
                default="shared",
                max_length=32,
                verbose_name="Default environment",
            ),
        ),
    ]
