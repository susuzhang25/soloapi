from django.core.management.base import BaseCommand

from apps.products.models import WorkspaceProduct
from apps.products.services import ensure_platform_product_domain


class Command(BaseCommand):
    help = "Create missing default platform subdomains for existing workspace products."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only report products that need a domain.")
        parser.add_argument(
            "--include-auto",
            action="store_true",
            help="Also backfill auto/migration-installed products.",
        )

    def handle(self, *args, **options):
        dry_run = bool(options["dry_run"])
        include_auto = bool(options["include_auto"])
        products = WorkspaceProduct.objects.select_related("product_definition").exclude(status="archived")
        if not include_auto:
            products = products.exclude(install_source__in=["auto", "migration"])
        created = 0
        skipped = 0
        for workspace_product in products.iterator():
            existing = workspace_product.domains.filter(domain_type="platform_subdomain").first()
            if existing:
                skipped += 1
                continue
            if dry_run:
                created += 1
                self.stdout.write(f"would create: {workspace_product} ({workspace_product.pk})")
                continue
            ensure_platform_product_domain(workspace_product)
            created += 1
        action = "would create" if dry_run else "created"
        self.stdout.write(self.style.SUCCESS(f"{action}: {created}, skipped: {skipped}"))
