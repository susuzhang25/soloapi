from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("agents", "0002_agentmodelprofile"),
    ]

    operations = [
        migrations.AddField(
            model_name="agentsession",
            name="model_selection_scope",
            field=models.CharField(blank=True, default="final_answer_only", max_length=32),
        ),
        migrations.AddField(
            model_name="agentsession",
            name="model_selection_source",
            field=models.CharField(blank=True, default="product_default", max_length=32),
        ),
        migrations.AddField(
            model_name="agentsession",
            name="requested_model_id",
            field=models.CharField(blank=True, default="", max_length=200),
        ),
    ]
