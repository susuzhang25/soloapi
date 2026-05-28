from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("products", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(
                    model_name="modelpricing",
                    name="is_active",
                    field=models.BooleanField(default=False, verbose_name="是否启用"),
                ),
            ],
        ),
    ]
