from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.products.config_versions import ProductReleaseService
from apps.products.models import WorkspaceProduct


class Command(BaseCommand):
    help = "Create initial product config versions and live releases for existing workspace products."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=500)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        batch_size = max(1, int(options["batch_size"]))
        dry_run = bool(options["dry_run"])
        products = WorkspaceProduct.objects.select_related("workspace", "product_definition").order_by("installed_at", "id")
        total = products.count()
        processed = 0
        created = 0
        skipped = 0
        failed = 0

        for workspace_product in products[:batch_size]:
            processed += 1
            if workspace_product.live_release_id:
                skipped += 1
                continue
            if dry_run:
                created += 1
                continue
            try:
                ProductReleaseService.ensure_initial_live_release(workspace_product=workspace_product)
                created += 1
            except Exception as exc:  # pragma: no cover - command diagnostics
                failed += 1
                self.stderr.write(f"failed product={workspace_product.pk}: {exc}")

        self.stdout.write(
            self.style.SUCCESS(
                f"product release bootstrap total={total} processed={processed} created={created} "
                f"skipped={skipped} failed={failed} dry_run={dry_run}"
            )
        )
