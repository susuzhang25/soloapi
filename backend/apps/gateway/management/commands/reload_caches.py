from django.core.management.base import BaseCommand

from apps.billing.calculators import CostService
from gateway.services.model_mapping import ModelMappingService


class Command(BaseCommand):
    help = "Reload in-memory service caches from database"

    def handle(self, *args, **options):
        ModelMappingService.reload()
        self.stdout.write(self.style.SUCCESS("Model mapping cache reloaded"))
        CostService.reload()
        self.stdout.write(self.style.SUCCESS("Cost service cache reloaded"))
