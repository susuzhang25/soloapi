"""Management command to preview OpenRouter market pricing."""
import asyncio

from django.core.management.base import BaseCommand, CommandParser

from gateway.services.openrouter_pricing import OpenRouterPricingClient, OpenRouterPricingSync


class Command(BaseCommand):
    help = "Preview market model prices from OpenRouter API"

    def add_arguments(self, parser: CommandParser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Accepted for backward compatibility. Preview is always non-persistent.",
        )
        parser.add_argument(
            "--provider",
            type=str,
            help="Only sync models from this provider (e.g., 'anthropic', 'openai')",
        )
        parser.add_argument(
            "--model",
            type=str,
            help="Preview matches for a specific local model ID",
        )
        parser.add_argument(
            "--api-key",
            type=str,
            help="OpenRouter API key (optional, public endpoint works without it)",
        )

    def handle(self, *args, **options):
        self.stdout.write("Starting OpenRouter market price preview...")

        client = OpenRouterPricingClient(api_key=options.get("api_key"))
        sync = OpenRouterPricingSync(client)

        if options.get("model"):
            results = asyncio.run(sync.find_matches(options["model"], provider_filter=options.get("provider")))
            if results:
                self.stdout.write(self.style.SUCCESS(f"Top matches for {options['model']}:"))
                for result in results:
                    self.stdout.write(
                        f"  [{result['score']}] {result['source_model_id']}: "
                        f"${result['input_cost_per_million']}/${result['output_cost_per_million']}"
                    )
            else:
                self.stdout.write(
                    self.style.ERROR(f"Model not found: {options['model']}")
                )
            return

        preview = asyncio.run(sync.preview_all(provider_filter=options.get("provider")))
        details = preview["details"]

        self.stdout.write("\n" + "=" * 50)
        self.stdout.write(f"Fetched: {preview['fetched']} models")

        if details:
            self.stdout.write("\nPreview details:")
            for detail in details[:20]:
                self.stdout.write(
                    f"  {detail['source_model_id']}: "
                    f"${detail['input_cost_per_million']}/${detail['output_cost_per_million']}"
                )

        self.stdout.write("=" * 50)
        self.stdout.write(self.style.SUCCESS("Preview completed successfully!"))
