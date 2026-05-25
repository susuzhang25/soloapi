# Generated manually for index optimization

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("gateway", "0013_alter_meta_options_and_fields"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="requestlog",
            index=models.Index(
                fields=["api_key_id", "created_at"],
                name="rl_api_key_created_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="requestlog",
            index=models.Index(
                fields=["created_at"],
                name="rl_created_at_idx",
            ),
        ),
    ]
