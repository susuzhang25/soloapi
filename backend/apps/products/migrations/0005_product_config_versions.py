import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("products", "0004_productdeploymentbinding"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProductConfigVersion",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField()),
                ("name", models.CharField(blank=True, default="", max_length=160)),
                ("config_json", models.JSONField(blank=True, default=dict)),
                ("config_hash", models.CharField(blank=True, default="", max_length=64)),
                (
                    "change_type",
                    models.CharField(
                        choices=[
                            ("runtime", "Runtime"),
                            ("structural", "Structural"),
                            ("infra", "Infrastructure"),
                            ("mixed", "Mixed"),
                        ],
                        default="runtime",
                        max_length=32,
                    ),
                ),
                ("requires_code_patch", models.BooleanField(default=False)),
                ("diff_summary", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_product_config_versions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "workspace_product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="config_versions",
                        to="products.workspaceproduct",
                    ),
                ),
            ],
            options={
                "db_table": "product_config_versions",
                "ordering": ["workspace_product", "-version"],
                "indexes": [
                    models.Index(fields=["workspace_product", "created_at"], name="pcv_product_created_idx"),
                    models.Index(fields=["workspace_product", "change_type"], name="pcv_product_change_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("workspace_product", "version"),
                        name="uniq_pcv_product_version",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ProductRelease",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.CharField(max_length=64)),
                (
                    "code_ref_type",
                    models.CharField(
                        choices=[("commit", "Commit"), ("artifact", "Artifact"), ("manual", "Manual")],
                        default="manual",
                        max_length=32,
                    ),
                ),
                ("code_ref", models.CharField(blank=True, default="", max_length=255)),
                ("config_snapshot", models.JSONField(blank=True, default=dict)),
                ("config_hash", models.CharField(blank=True, default="", max_length=64)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("testing", "Testing"),
                            ("live", "Live"),
                            ("archived", "Archived"),
                            ("rolled_back", "Rolled back"),
                        ],
                        default="draft",
                        max_length=32,
                    ),
                ),
                ("release_notes", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                (
                    "config_version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="releases",
                        to="products.productconfigversion",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_product_releases",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "workspace_product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="releases",
                        to="products.workspaceproduct",
                    ),
                ),
            ],
            options={
                "db_table": "product_releases",
                "ordering": ["workspace_product", "-created_at"],
                "indexes": [
                    models.Index(fields=["workspace_product", "status"], name="pr_product_status_idx"),
                    models.Index(fields=["config_version", "status"], name="pr_config_status_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("workspace_product", "version"), name="uniq_pr_product_version"),
                ],
            },
        ),
        migrations.AddField(
            model_name="workspaceproduct",
            name="draft_config_version",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="draft_workspace_products",
                to="products.productconfigversion",
            ),
        ),
        migrations.AddField(
            model_name="workspaceproduct",
            name="live_release",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="live_workspace_products",
                to="products.productrelease",
            ),
        ),
        migrations.AddField(
            model_name="workspaceproduct",
            name="testing_release",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="testing_workspace_products",
                to="products.productrelease",
            ),
        ),
    ]
