from django.db import migrations, models


def classify_existing_api_keys(apps, schema_editor):
    ApiKey = apps.get_model("gateway", "ApiKey")
    for key in ApiKey.objects.all().only("id", "provider_id", "workspace_product_id", "product_user_id"):
        if key.workspace_product_id and key.product_user_id:
            key_type = "external_user"
        elif key.provider_id and not key.workspace_product_id:
            key_type = "admin"
        else:
            key_type = "external_user"
        ApiKey.objects.filter(pk=key.pk).update(key_type=key_type, visibility="user_visible")


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0028_deploymentintegration_aliyun_provider"),
    ]

    operations = [
        migrations.AddField(
            model_name="apikey",
            name="key_type",
            field=models.CharField(
                choices=[
                    ("external_user", "External user key"),
                    ("internal_product_user", "Internal product user key"),
                    ("admin", "Admin / testing key"),
                ],
                default="external_user",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="apikey",
            name="metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="apikey",
            name="scopes",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="apikey",
            name="visibility",
            field=models.CharField(
                choices=[("user_visible", "User visible"), ("internal", "Internal")],
                default="user_visible",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="agent_id",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="conversation_id",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="fallback_reason",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="fallback_used",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="model_purpose",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="model_selection_source",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="run_id",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="source",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="step_id",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="task_id",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="requestlog",
            name="trace_id",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.RunPython(classify_existing_api_keys, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="apikey",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("is_active", True),
                    ("key_type", "internal_product_user"),
                    ("product_user_id__isnull", False),
                ),
                fields=("product_user", "key_type"),
                name="uniq_active_internal_key_product_user",
            ),
        ),
        migrations.AddConstraint(
            model_name="apikey",
            constraint=models.CheckConstraint(
                condition=(
                    ~models.Q(("key_type", "internal_product_user"))
                    | (
                        models.Q(("visibility", "internal"))
                        & models.Q(("user_id__isnull", False))
                        & models.Q(("account_id__isnull", False))
                        & models.Q(("workspace_product_id__isnull", False))
                        & models.Q(("product_user_id__isnull", False))
                    )
                ),
                name="internal_key_context_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="requestlog",
            index=models.Index(fields=["workspace_product", "created_at"], name="rl_product_created_idx"),
        ),
        migrations.AddIndex(
            model_name="requestlog",
            index=models.Index(fields=["product_user", "created_at"], name="rl_product_user_created_idx"),
        ),
        migrations.AddIndex(
            model_name="requestlog",
            index=models.Index(fields=["task_id"], name="rl_task_id_idx"),
        ),
        migrations.AddIndex(
            model_name="requestlog",
            index=models.Index(fields=["run_id"], name="rl_run_id_idx"),
        ),
        migrations.AddIndex(
            model_name="requestlog",
            index=models.Index(fields=["trace_id"], name="rl_trace_id_idx"),
        ),
    ]
