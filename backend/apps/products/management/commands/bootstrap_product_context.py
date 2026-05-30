from django.core.management.base import BaseCommand

from apps.products.services import ProductInstallationService


class Command(BaseCommand):
    help = "Bootstrap default workspaces, TokenRouter products, ProductUsers, wallets, and product context fields."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=500)
        parser.add_argument("--start-id", default=None)
        parser.add_argument("--end-id", default=None)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        result = ProductInstallationService.backfill_existing_accounts(
            batch_size=options["batch_size"],
            start_id=options["start_id"],
            end_id=options["end_id"],
            dry_run=options["dry_run"],
        )
        self.stdout.write(self.style.SUCCESS(str(result)))
