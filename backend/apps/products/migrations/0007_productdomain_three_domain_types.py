import os

from django.db import migrations, models


def classify_legacy_subdomains(apps, schema_editor):
    ProductDomain = apps.get_model("products", "ProductDomain")
    base_domain = (os.environ.get("SOLOAPI_PRODUCT_BASE_DOMAIN") or "soloapi.cloud").strip().lower().rstrip(".")
    for domain in ProductDomain.objects.filter(domain_type="subdomain"):
        name = (domain.domain or "").strip().lower().rstrip(".")
        domain.domain_type = "platform_subdomain" if name.endswith(f".{base_domain}") else "managed_domain"
        domain.save(update_fields=["domain_type"])


class Migration(migrations.Migration):
    dependencies = [
        ("products", "0006_productdomain"),
    ]

    operations = [
        migrations.AlterField(
            model_name="productdomain",
            name="domain_type",
            field=models.CharField(
                choices=[
                    ("platform_subdomain", "Platform subdomain"),
                    ("managed_domain", "Managed domain"),
                    ("subdomain", "Subdomain"),
                    ("custom", "Custom domain"),
                ],
                default="platform_subdomain",
                max_length=32,
            ),
        ),
        migrations.RunPython(classify_legacy_subdomains, migrations.RunPython.noop),
    ]
