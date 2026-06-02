import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0023_deploymentintegration"),
        ("products", "0003_multitenant_product_models"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProductDeploymentBinding",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "environment",
                    models.CharField(
                        choices=[
                            ("dev", "Development"),
                            ("staging", "Staging"),
                            ("production", "Production"),
                        ],
                        default="production",
                        max_length=32,
                    ),
                ),
                (
                    "component_type",
                    models.CharField(
                        choices=[
                            ("frontend", "Frontend"),
                            ("backend", "Backend"),
                            ("worker", "Worker"),
                            ("storage", "Storage"),
                            ("domain", "Domain"),
                            ("other", "Other"),
                        ],
                        default="backend",
                        max_length=32,
                    ),
                ),
                ("name", models.CharField(blank=True, default="", max_length=128)),
                ("url", models.URLField(blank=True, default="", max_length=500)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("unknown", "Unknown"),
                            ("healthy", "Healthy"),
                            ("error", "Error"),
                            ("disabled", "Disabled"),
                        ],
                        default="unknown",
                        max_length=32,
                    ),
                ),
                ("notes", models.TextField(blank=True, default="")),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_product_deployment_bindings",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "deployment_integration",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="product_deployment_bindings",
                        to="gateway.deploymentintegration",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="product_deployment_bindings",
                        to="workspaces.workspace",
                    ),
                ),
                (
                    "workspace_product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="deployment_bindings",
                        to="products.workspaceproduct",
                    ),
                ),
            ],
            options={
                "db_table": "product_deployment_bindings",
                "ordering": ["workspace_product", "environment", "component_type", "name"],
                "indexes": [
                    models.Index(fields=["workspace_product", "environment"], name="pdbind_product_env_idx"),
                    models.Index(fields=["deployment_integration", "status"], name="pdbind_integration_status_idx"),
                ],
            },
        ),
    ]
