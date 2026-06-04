from __future__ import annotations

import os
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.billing.models import CreditPackage, PaymentPriceMapping, Plan
from apps.billing.paddle import PaddleBillingService
from apps.payment.models import PaymentSettings
from apps.products.services import ProductInstallationService
from apps.users.models import User

PADDLE_EVENTS = [
    "transaction.completed",
    "subscription.created",
    "subscription.activated",
    "subscription.canceled",
]


def amount_to_minor_units(amount: Decimal, currency: str) -> str:
    zero_decimal = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"}
    if currency.upper() in zero_decimal:
        return str(int(amount))
    return str(int((amount * Decimal("100")).quantize(Decimal("1"))))


class Command(BaseCommand):
    help = "Create Paddle sandbox products/prices for TokenRouter and save SoloAPI price mappings."

    def add_arguments(self, parser):
        parser.add_argument("--api-key", default=os.getenv("PADDLE_API_KEY", ""), help="Paddle sandbox API key.")
        parser.add_argument("--owner-email", default=os.getenv("PADDLE_SEED_OWNER_EMAIL", ""))
        parser.add_argument("--webhook-url", default=os.getenv("PADDLE_WEBHOOK_URL", ""))
        parser.add_argument("--currency", default=os.getenv("PADDLE_SEED_CURRENCY", "USD"))
        parser.add_argument("--pro-price", default=os.getenv("PADDLE_SEED_PRO_PRICE", "19.00"))
        parser.add_argument("--pack-price", default=os.getenv("PADDLE_SEED_PACK_PRICE", "10.00"))
        parser.add_argument("--monthly-credits", default=os.getenv("PADDLE_SEED_MONTHLY_CREDITS", "100000"))
        parser.add_argument("--pack-credits", default=os.getenv("PADDLE_SEED_PACK_CREDITS", "100000"))

    def handle(self, *args, **options):
        api_key = str(options["api_key"] or "").strip()
        if not api_key:
            raise CommandError("Missing Paddle sandbox API key. Pass --api-key or set PADDLE_API_KEY.")

        owner = self._owner(options["owner_email"])
        context = ProductInstallationService.bootstrap_account(owner, source="paddle_sandbox")
        currency = str(options["currency"]).upper()
        pro_price_amount = Decimal(str(options["pro_price"]))
        pack_price_amount = Decimal(str(options["pack_price"]))
        monthly_credits = Decimal(str(options["monthly_credits"]))
        pack_credits = Decimal(str(options["pack_credits"]))

        client_token = PaddleBillingService.create_client_token(
            api_key=api_key,
            sandbox=True,
            name="SoloAPI TokenRouter sandbox",
            description="Client-side token for SoloAPI Paddle.js sandbox checkout.",
        )["data"]["token"]
        pro_product = PaddleBillingService.create_product(
            api_key=api_key,
            sandbox=True,
            payload={
                "name": "SoloAPI TokenRouter Pro",
                "description": "Monthly TokenRouter subscription for SoloAPI sandbox testing.",
                "tax_category": "saas",
                "custom_data": {"soloapi_item_type": "subscription", "soloapi_slug": "pro_monthly"},
            },
        )["data"]
        pack_product = PaddleBillingService.create_product(
            api_key=api_key,
            sandbox=True,
            payload={
                "name": "SoloAPI TokenRouter Credits 100K",
                "description": "One-time TokenRouter credit pack for SoloAPI sandbox testing.",
                "tax_category": "saas",
                "custom_data": {"soloapi_item_type": "credit_pack", "soloapi_slug": "credits_100k"},
            },
        )["data"]
        pro_price = PaddleBillingService.create_price(
            api_key=api_key,
            sandbox=True,
            payload={
                "product_id": pro_product["id"],
                "name": "Pro Monthly",
                "description": "SoloAPI TokenRouter pro_monthly",
                "billing_cycle": {"interval": "month", "frequency": 1},
                "unit_price": {"amount": amount_to_minor_units(pro_price_amount, currency), "currency_code": currency},
                "quantity": {"minimum": 1, "maximum": 1},
                "custom_data": {"soloapi_item_type": "subscription", "soloapi_slug": "pro_monthly"},
            },
        )["data"]
        pack_price_payload = {
            "product_id": pack_product["id"],
            "name": "Credits 100K",
            "description": "SoloAPI TokenRouter credits_100k",
            "unit_price": {"amount": amount_to_minor_units(pack_price_amount, currency), "currency_code": currency},
            "quantity": {"minimum": 1, "maximum": 1},
            "custom_data": {"soloapi_item_type": "credit_pack", "soloapi_slug": "credits_100k"},
        }
        pack_price = PaddleBillingService.create_price(
            api_key=api_key,
            sandbox=True,
            payload=pack_price_payload,
        )["data"]

        webhook_secret = ""
        webhook_url = str(options["webhook_url"] or "").strip()
        if webhook_url:
            notification = PaddleBillingService.create_notification_setting(
                api_key=api_key,
                sandbox=True,
                payload={
                    "description": "SoloAPI sandbox Paddle webhook",
                    "type": "url",
                    "destination": webhook_url,
                    "subscribed_events": PADDLE_EVENTS,
                    "traffic_source": "platform",
                },
            )["data"]
            webhook_secret = str(notification.get("endpoint_secret_key") or "")

        with transaction.atomic():
            plan, _ = Plan.objects.update_or_create(
                workspace_product=context.workspace_product,
                slug="pro_monthly",
                defaults={
                    "name": "TokenRouter Pro Monthly",
                    "description": "Monthly TokenRouter plan for Paddle sandbox testing.",
                    "plan_code": "pro_monthly",
                    "monthly_credits": monthly_credits,
                    "billing_interval": "month",
                    "is_active": True,
                    "sort_order": 10,
                    "metadata": {"paddle_product_id": pro_product["id"]},
                },
            )
            credit_pack, _ = CreditPackage.objects.update_or_create(
                workspace_product=context.workspace_product,
                name="TokenRouter Credits 100K",
                defaults={
                    "description": "One-time TokenRouter credit pack for Paddle sandbox testing.",
                    "package_type": "credit",
                    "price_amount": pack_price_amount,
                    "price_currency": currency,
                    "credit_amount": pack_credits,
                    "request_count": 0,
                    "model_scope": "*",
                    "valid_days": None,
                    "is_active": True,
                    "sort_order": 20,
                },
            )
            PaymentPriceMapping.objects.update_or_create(
                provider="paddle",
                price_id=pro_price["id"],
                defaults={
                    "item_type": "subscription",
                    "workspace_product": context.workspace_product,
                    "plan": plan,
                    "credit_pack": None,
                    "is_active": True,
                    "metadata": {"paddle_product_id": pro_product["id"]},
                },
            )
            PaymentPriceMapping.objects.update_or_create(
                provider="paddle",
                price_id=pack_price["id"],
                defaults={
                    "item_type": "credit_pack",
                    "workspace_product": context.workspace_product,
                    "plan": None,
                    "credit_pack": credit_pack,
                    "is_active": True,
                    "metadata": {"paddle_product_id": pack_product["id"]},
                },
            )
            settings = PaymentSettings.load()
            settings.paddle_enabled = True
            settings.paddle_api_key = api_key
            settings.paddle_client_token = client_token
            settings.paddle_sandbox = True
            if webhook_secret:
                settings.paddle_webhook_secret = webhook_secret
            settings.save()

        self.stdout.write(self.style.SUCCESS("Paddle sandbox TokenRouter catalog created."))
        self.stdout.write(f"subscription price_id: {pro_price['id']}")
        self.stdout.write(f"credit_pack price_id: {pack_price['id']}")
        self.stdout.write(f"workspace_product_id: {context.workspace_product.pk}")
        if webhook_secret:
            self.stdout.write("webhook secret saved from Paddle notification destination.")
        else:
            self.stdout.write("webhook destination was not created; pass --webhook-url to create one automatically.")

    @staticmethod
    def _owner(owner_email: str) -> User:
        if owner_email:
            owner = User.objects.filter(email=owner_email.strip().lower()).first()
            if not owner:
                raise CommandError(f"Owner user not found for email: {owner_email}")
            return owner
        owner = (
            User.objects.filter(is_superuser=True).order_by("created_at").first()
            or User.objects.filter(role="admin").order_by("created_at").first()
            or User.objects.order_by("created_at").first()
        )
        if not owner:
            raise CommandError("No users found. Create an admin/user before seeding Paddle sandbox products.")
        return owner
