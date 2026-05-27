from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0008_credit_safety_indexes"),
    ]

    operations = [
        migrations.AddField(
            model_name="requestlog",
            name="quota_count_before",
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="quota_count_after",
            field=models.IntegerField(blank=True, null=True),
        ),
    ]
