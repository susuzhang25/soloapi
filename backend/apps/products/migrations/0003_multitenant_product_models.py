import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("products", "0002_modelpricing_inactive_by_default"),
        ("workspaces", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProductDefinition",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("slug", models.SlugField(max_length=150)),
                ("name", models.CharField(max_length=128)),
                ("description", models.TextField(blank=True, default="")),
                (
                    "type",
                    models.CharField(
                        choices=[
                            ("router", "Router"),
                            ("agent", "Agent"),
                            ("api", "API"),
                            ("app", "App"),
                            ("workflow", "Workflow"),
                        ],
                        default="app",
                        max_length=32,
                    ),
                ),
                ("is_official", models.BooleanField(default=False)),
                (
                    "visibility",
                    models.CharField(
                        choices=[("private", "Private"), ("workspace", "Workspace"), ("public", "Public")],
                        default="private",
                        max_length=32,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("active", "Active"),
                            ("suspended", "Suspended"),
                            ("archived", "Archived"),
                        ],
                        default="draft",
                        max_length=32,
                    ),
                ),
                ("installable", models.BooleanField(default=False)),
                ("auto_install_for_new_workspace", models.BooleanField(default=False)),
                ("auto_install_for_existing_workspace", models.BooleanField(default=False)),
                ("required", models.BooleanField(default=False)),
                ("allowed_workspace_types", models.JSONField(blank=True, default=list)),
                ("configurable_by_workspace", models.BooleanField(default=False)),
                (
                    "provider_mode",
                    models.CharField(
                        choices=[
                            ("platform_managed", "Platform managed"),
                            ("workspace_managed", "Workspace managed"),
                            ("disabled", "Disabled"),
                        ],
                        default="platform_managed",
                        max_length=32,
                    ),
                ),
                (
                    "billing_mode",
                    models.CharField(
                        choices=[
                            ("product_user_wallet", "Product user wallet"),
                            ("workspace_credit", "Workspace credit"),
                            ("disabled", "Disabled"),
                        ],
                        default="product_user_wallet",
                        max_length=32,
                    ),
                ),
                ("default_capabilities", models.JSONField(blank=True, default=dict)),
                ("capability_schema", models.JSONField(blank=True, default=dict)),
                ("default_settings", models.JSONField(blank=True, default=dict)),
                ("config_schema", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "publisher_workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="published_product_definitions",
                        to="workspaces.workspace",
                    ),
                ),
            ],
            options={
                "db_table": "product_definitions",
                "ordering": ["name"],
                "indexes": [
                    models.Index(fields=["type", "status"], name="pd_type_status_idx"),
                    models.Index(fields=["is_official", "installable"], name="pd_official_install_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("publisher_workspace", "slug"), name="uniq_pd_publisher_slug"),
                ],
            },
        ),
        migrations.CreateModel(
            name="WorkspaceProduct",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("instance_name", models.CharField(blank=True, default="", max_length=128)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("active", "Active"),
                            ("suspended", "Suspended"),
                            ("archived", "Archived"),
                        ],
                        default="active",
                        max_length=32,
                    ),
                ),
                ("enabled_capabilities", models.JSONField(blank=True, default=dict)),
                ("capability_settings", models.JSONField(blank=True, default=dict)),
                ("settings", models.JSONField(blank=True, default=dict)),
                (
                    "install_source",
                    models.CharField(
                        choices=[
                            ("auto", "Auto"),
                            ("admin", "Admin"),
                            ("workspace_admin", "Workspace admin"),
                            ("migration", "Migration"),
                            ("system", "System"),
                        ],
                        default="system",
                        max_length=32,
                    ),
                ),
                ("installed_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "installed_by_account",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="installed_workspace_products",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "product_definition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="workspace_products",
                        to="products.productdefinition",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="workspace_products",
                        to="workspaces.workspace",
                    ),
                ),
            ],
            options={
                "db_table": "workspace_products",
                "ordering": ["workspace", "instance_name", "installed_at"],
                "indexes": [
                    models.Index(fields=["workspace", "status"], name="wp_workspace_status_idx"),
                    models.Index(fields=["product_definition", "status"], name="wp_definition_status_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("workspace", "product_definition"), name="uniq_wp_workspace_definition"
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ProductUser",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("display_name", models.CharField(blank=True, default="", max_length=200)),
                (
                    "status",
                    models.CharField(
                        choices=[("active", "Active"), ("disabled", "Disabled"), ("suspended", "Suspended")],
                        default="active",
                        max_length=32,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("auto", "Auto"),
                            ("self_signup", "Self signup"),
                            ("admin_grant", "Admin grant"),
                            ("migration", "Migration"),
                            ("invitation", "Invitation"),
                        ],
                        default="auto",
                        max_length=32,
                    ),
                ),
                ("settings", models.JSONField(blank=True, default=dict)),
                ("joined_at", models.DateTimeField(auto_now_add=True)),
                ("last_used_at", models.DateTimeField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="product_users",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "workspace_product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="product_users",
                        to="products.workspaceproduct",
                    ),
                ),
            ],
            options={
                "db_table": "product_users",
                "ordering": ["-joined_at"],
                "indexes": [
                    models.Index(fields=["account", "status"], name="pu_account_status_idx"),
                    models.Index(fields=["workspace_product", "status"], name="pu_product_status_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("workspace_product", "account"), name="uniq_pu_product_account"),
                ],
            },
        ),
    ]
