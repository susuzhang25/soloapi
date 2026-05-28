from django.core.management.base import BaseCommand

from apps.billing.models import ModelPricing
from gateway.models import Provider


class Command(BaseCommand):
    help = "Sync model pricing entries from provider supported_models"

    def handle(self, *args, **options):
        providers = Provider.objects.filter(is_enabled=True)
        count = 0
        for provider in providers:
            if provider.supported_models:
                for model_name in provider.supported_models:
                    model_id = model_name.lower().strip()
                    _, created = ModelPricing.objects.get_or_create(
                        model_id=model_id,
                        defaults={"display_name": model_name, "is_active": False},
                    )
                    if created:
                        count += 1
                        self.stdout.write(f"  Created pricing: {model_id}")
        self.stdout.write(self.style.SUCCESS(f"Synced {count} new pricing entries"))
