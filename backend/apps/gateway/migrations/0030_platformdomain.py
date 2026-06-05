import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0029_internal_product_keys_and_request_context"),
    ]

    operations = [
        migrations.CreateModel(
            name="PlatformDomain",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False, verbose_name="ID")),
                ("domain", models.CharField(max_length=255, unique=True, verbose_name="Domain")),
                (
                    "domain_type",
                    models.CharField(
                        choices=[("primary", "Primary platform domain"), ("alias", "Platform alias domain")],
                        default="alias",
                        max_length=32,
                        verbose_name="Type",
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[("active", "Active"), ("disabled", "Disabled")],
                        default="active",
                        max_length=32,
                        verbose_name="Status",
                    ),
                ),
                ("notes", models.TextField(blank=True, default="", verbose_name="Notes")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Created at")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Updated at")),
            ],
            options={
                "verbose_name": "Platform domain",
                "verbose_name_plural": "Platform domains",
                "db_table": "platform_domains",
                "ordering": ["domain"],
            },
        ),
        migrations.AddIndex(
            model_name="platformdomain",
            index=models.Index(fields=["domain", "status"], name="platform_domain_status_idx"),
        ),
    ]
