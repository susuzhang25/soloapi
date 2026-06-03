import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0002_product_context_fields"),
        ("products", "0003_multitenant_product_models"),
    ]

    operations = [
        migrations.AddField(
            model_name="creditpackage",
            name="workspace_product",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="credit_packages",
                to="products.workspaceproduct",
            ),
        ),
        migrations.AddIndex(
            model_name="creditpackage",
            index=models.Index(fields=["workspace_product", "is_active"], name="pkg_product_active_idx"),
        ),
    ]
