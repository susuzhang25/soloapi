from __future__ import annotations

import hashlib
import hmac
import re
import time
from dataclasses import dataclass
from datetime import UTC
from decimal import Decimal
from typing import Any

import httpx
from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.utils import dateparse, timezone

from apps.billing.models import (
    CreditPackage,
    CreditRechargeOrder,
    PaymentEvent,
    PaymentPriceMapping,
    Plan,
    Subscription,
)
from apps.billing.services import PackageGrantService, SubscriptionPurchaseService
from apps.payment.models import PaymentSettings
from apps.products.models import WorkspaceProduct
from apps.products.services import (
    ProductInstallationService,
    effective_plan_monthly_credits,
    product_subscription_credit_multiplier,
)
from apps.users.models import User
from apps.wallet.ledger import CreditAccountLedgerService
from apps.workspaces.models import Workspace

PADDLE_API_URL = "https://api.paddle.com"
PADDLE_SANDBOX_API_URL = "https://sandbox-api.paddle.com"
PADDLE_MINIMUM_MINOR_UNITS = {
    "USD": 70,
}


@dataclass(frozen=True)
class PaddleCheckoutPayload:
    price_id: str
    transaction_id: str
    custom_data: dict
    client_token: str
    environment: str


class PaddleBillingService:
    SIGNATURE_TOLERANCE_SECONDS = 300

    @staticmethod
    def product_display_name(workspace_product: WorkspaceProduct | None) -> str:
        if not workspace_product:
            return "SoloAPI"
        name = str(workspace_product.instance_name or "").strip()
        if not name and getattr(workspace_product, "product_definition", None):
            name = str(workspace_product.product_definition.name or "").strip()
        return name or "SoloAPI"

    @staticmethod
    def api_base_url(*, sandbox: bool) -> str:
        return PADDLE_SANDBOX_API_URL if sandbox else PADDLE_API_URL

    @classmethod
    def create_product(cls, *, api_key: str, sandbox: bool, payload: dict) -> dict:
        return cls._post(api_key=api_key, sandbox=sandbox, path="/products", payload=payload)

    @classmethod
    def create_price(cls, *, api_key: str, sandbox: bool, payload: dict) -> dict:
        return cls._post(api_key=api_key, sandbox=sandbox, path="/prices", payload=payload)

    @classmethod
    def create_transaction(cls, *, api_key: str, sandbox: bool, payload: dict) -> dict:
        return cls._post(api_key=api_key, sandbox=sandbox, path="/transactions", payload=payload)

    @classmethod
    def create_client_token(cls, *, api_key: str, sandbox: bool, name: str, description: str = "") -> dict:
        payload = {"name": name}
        if description:
            payload["description"] = description
        return cls._post(api_key=api_key, sandbox=sandbox, path="/client-tokens", payload=payload)

    @classmethod
    def create_customer(cls, *, api_key: str, sandbox: bool, email: str, name: str = "") -> dict:
        payload = {"email": email}
        if name:
            payload["name"] = name
        try:
            return cls._post(api_key=api_key, sandbox=sandbox, path="/customers", payload=payload)
        except ValueError as exc:
            match = re.search(r"ctm_[a-z0-9]{26}", str(exc))
            if match:
                return {"data": {"id": match.group(0), "email": email}}
            raise

    @classmethod
    def create_address(cls, *, api_key: str, sandbox: bool, customer_id: str, country_code: str) -> dict:
        return cls._post(
            api_key=api_key,
            sandbox=sandbox,
            path=f"/customers/{customer_id}/addresses",
            payload={"country_code": country_code},
        )

    @classmethod
    def create_notification_setting(cls, *, api_key: str, sandbox: bool, payload: dict) -> dict:
        return cls._post(api_key=api_key, sandbox=sandbox, path="/notification-settings", payload=payload)

    @classmethod
    def get_price(cls, *, api_key: str, sandbox: bool, price_id: str) -> dict:
        return cls._get(api_key=api_key, sandbox=sandbox, path=f"/prices/{price_id}")

    @classmethod
    def get_transaction(cls, *, api_key: str, sandbox: bool, transaction_id: str) -> dict:
        return cls._get(api_key=api_key, sandbox=sandbox, path=f"/transactions/{transaction_id}")

    @classmethod
    def get_transaction_invoice_url(
        cls,
        *,
        api_key: str,
        sandbox: bool,
        transaction_id: str,
        disposition: str = "attachment",
    ) -> str:
        payload = cls._get(
            api_key=api_key,
            sandbox=sandbox,
            path=f"/transactions/{transaction_id}/invoice?disposition={disposition}",
        )
        data = payload.get("data") if isinstance(payload, dict) else {}
        url = str((data or {}).get("url") or "")
        if not url:
            raise ValueError("Paddle invoice URL is not available")
        return url

    @classmethod
    def _get(cls, *, api_key: str, sandbox: bool, path: str) -> dict:
        response = httpx.get(
            f"{cls.api_base_url(sandbox=sandbox)}{path}",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            timeout=20,
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ValueError(f"Paddle API request failed: {exc.response.text}") from exc
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Paddle API response is not an object")
        return data

    @classmethod
    def _post(cls, *, api_key: str, sandbox: bool, path: str, payload: dict) -> dict:
        response = httpx.post(
            f"{cls.api_base_url(sandbox=sandbox)}{path}",
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            json=payload,
            timeout=20,
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ValueError(f"Paddle API request failed: {exc.response.text}") from exc
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Paddle API response is not an object")
        return data

    @staticmethod
    def amount_to_minor_units(amount: Decimal, currency: str) -> str:
        currency_code = currency.upper()
        cents = Decimal(str(amount)) * Decimal("100")
        if cents != cents.to_integral_value():
            raise ValueError("Paddle price amount must be in whole cents")
        value = int(cents)
        if value <= 0:
            raise ValueError("Paddle price amount must be greater than zero")
        minimum = PADDLE_MINIMUM_MINOR_UNITS.get(currency_code)
        if minimum is not None and value < minimum:
            raise ValueError(
                f"Paddle minimum payment amount for {currency_code} is "
                f"{Decimal(minimum) / Decimal('100'):.2f} {currency_code}"
            )
        return str(value)

    @staticmethod
    def minor_units_to_amount(amount: str | int | Decimal, currency: str) -> Decimal:
        currency_code = currency.upper()
        value = Decimal(str(amount or "0"))
        if currency_code in {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"}:
            return value.quantize(Decimal("1"))
        return (value / Decimal("100")).quantize(Decimal("0.01"))

    @classmethod
    def ensure_credit_pack_price_mapping(
        cls,
        *,
        credit_pack: CreditPackage,
        workspace_product: WorkspaceProduct | None,
    ) -> PaymentPriceMapping:
        settings = PaymentSettings.load()
        if not (settings.paddle_enabled and settings.paddle_api_key and settings.paddle_client_token):
            raise ValueError("Paddle checkout is not configured")
        expected_amount = cls.amount_to_minor_units(Decimal(credit_pack.price_amount), credit_pack.price_currency)
        expected_currency = credit_pack.price_currency.upper()
        product_name = cls.product_display_name(workspace_product)
        existing_mappings = list(
            PaymentPriceMapping.objects.filter(
                provider="paddle",
                item_type="credit_pack",
                credit_pack=credit_pack,
                workspace_product=workspace_product,
                is_active=True,
            ).order_by("-created_at")
        )
        for mapping in existing_mappings:
            try:
                price = cls.get_price(
                    api_key=settings.paddle_api_key,
                    sandbox=settings.paddle_sandbox,
                    price_id=mapping.price_id,
                )["data"]
            except ValueError:
                continue
            unit_price = price.get("unit_price") or {}
            if (
                price.get("status") == "active"
                and str(unit_price.get("amount") or "") == expected_amount
                and str(unit_price.get("currency_code") or "").upper() == expected_currency
                and str((mapping.metadata or {}).get("paddle_product_name") or "") == product_name
            ):
                return mapping

        product = cls.create_product(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            payload={
                "name": product_name,
                "description": credit_pack.description or f"{product_name} credit pack {credit_pack.pk}",
                "tax_category": "saas",
                "custom_data": {
                    "soloapi_item_type": "credit_pack",
                    "soloapi_credit_pack_id": str(credit_pack.pk),
                    "soloapi_workspace_product_id": str(workspace_product.pk) if workspace_product else "",
                },
            },
        )["data"]
        price = cls.create_price(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            payload={
                "product_id": product["id"],
                "name": credit_pack.name or "Credit Pack",
                "description": credit_pack.description or f"{product_name} credit pack {credit_pack.pk}",
                "unit_price": {"amount": expected_amount, "currency_code": expected_currency},
                "quantity": {"minimum": 1, "maximum": 1},
                "custom_data": {
                    "soloapi_item_type": "credit_pack",
                    "soloapi_credit_pack_id": str(credit_pack.pk),
                    "soloapi_workspace_product_id": str(workspace_product.pk) if workspace_product else "",
                },
            },
        )["data"]
        with db_transaction.atomic():
            PaymentPriceMapping.objects.filter(
                provider="paddle",
                item_type="credit_pack",
                credit_pack=credit_pack,
                workspace_product=workspace_product,
                is_active=True,
            ).update(is_active=False, updated_at=timezone.now())
            mapping, _ = PaymentPriceMapping.objects.update_or_create(
                provider="paddle",
                price_id=price["id"],
                defaults={
                    "item_type": "credit_pack",
                    "workspace_product": workspace_product,
                    "plan": None,
                    "credit_pack": credit_pack,
                    "is_active": True,
                    "metadata": {
                        "paddle_product_id": product["id"],
                        "paddle_product_name": product_name,
                        "synced_amount": expected_amount,
                        "synced_currency": expected_currency,
                    },
                },
            )
        return mapping

    @classmethod
    def ensure_subscription_price_mapping(cls, *, mapping: PaymentPriceMapping) -> PaymentPriceMapping:
        settings = PaymentSettings.load()
        if not (settings.paddle_enabled and settings.paddle_api_key and settings.paddle_client_token):
            raise ValueError("Paddle checkout is not configured")
        if mapping.item_type != "subscription" or not mapping.plan_id:
            raise ValueError("Paddle price is not mapped to a subscription plan")
        desired_currency = str((mapping.metadata or {}).get("desired_currency") or "USD").upper()
        desired_amount = str((mapping.metadata or {}).get("desired_amount") or "")
        product_name = cls.product_display_name(mapping.workspace_product or mapping.plan.workspace_product)
        try:
            current_price = cls.get_price(
                api_key=settings.paddle_api_key,
                sandbox=settings.paddle_sandbox,
                price_id=mapping.price_id,
            )["data"]
            unit_price = current_price.get("unit_price") or {}
            currency_code = str(unit_price.get("currency_code") or "USD").upper()
            amount = int(str(unit_price.get("amount") or "0"))
            minimum = PADDLE_MINIMUM_MINOR_UNITS.get(currency_code)
            amount_matches = not desired_amount or str(amount) == desired_amount
            currency_matches = not desired_currency or currency_code == desired_currency
            product_name_matches = str((mapping.metadata or {}).get("paddle_product_name") or "") == product_name
            if current_price.get("status") == "active" and amount_matches and currency_matches and product_name_matches and (
                minimum is None or amount >= minimum
            ):
                return mapping
        except (ValueError, TypeError):
            current_price = {}
            unit_price = {}
            currency_code = desired_currency or "USD"

        minimum_amount = PADDLE_MINIMUM_MINOR_UNITS.get(currency_code, 70)
        price_amount = desired_amount or str(minimum_amount)
        product = cls.create_product(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            payload={
                "name": product_name,
                "description": mapping.plan.description or f"{product_name} subscription plan {mapping.plan.slug}",
                "tax_category": "saas",
                "custom_data": {
                    "soloapi_item_type": "subscription",
                    "soloapi_plan_id": str(mapping.plan_id),
                },
            },
        )["data"]
        product_id = product["id"]
        price = cls.create_price(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            payload={
                "product_id": product_id,
                "name": mapping.plan.name,
                "description": mapping.plan.description or f"{product_name} subscription plan {mapping.plan.slug}",
                "billing_cycle": {"interval": mapping.plan.billing_interval, "frequency": 1},
                "unit_price": {"amount": price_amount, "currency_code": currency_code},
                "quantity": {"minimum": 1, "maximum": 1},
                "custom_data": {
                    "soloapi_item_type": "subscription",
                    "soloapi_plan_id": str(mapping.plan_id),
                },
            },
        )["data"]
        with db_transaction.atomic():
            mapping.is_active = False
            mapping.save(update_fields=["is_active", "updated_at"])
            new_mapping, _ = PaymentPriceMapping.objects.update_or_create(
                provider="paddle",
                price_id=price["id"],
                defaults={
                    "item_type": "subscription",
                    "workspace_product": mapping.workspace_product,
                    "plan": mapping.plan,
                    "credit_pack": None,
                    "is_active": True,
                    "metadata": {
                        "paddle_product_id": product_id,
                        "paddle_product_name": product_name,
                        "synced_amount": price_amount,
                        "synced_currency": currency_code,
                    },
                },
            )
        return new_mapping

    @classmethod
    def create_one_time_subscription_price_mapping(
        cls,
        *,
        base_mapping: PaymentPriceMapping,
        amount: Decimal,
        currency: str,
        metadata: dict,
    ) -> PaymentPriceMapping:
        settings = PaymentSettings.load()
        if not (settings.paddle_enabled and settings.paddle_api_key and settings.paddle_client_token):
            raise ValueError("Paddle checkout is not configured")
        if base_mapping.item_type != "subscription" or not base_mapping.plan_id:
            raise ValueError("Paddle price is not mapped to a subscription plan")
        minor_amount = cls.amount_to_minor_units(Decimal(amount), currency)
        product_name = cls.product_display_name(base_mapping.workspace_product or base_mapping.plan.workspace_product)
        product = cls.create_product(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            payload={
                "name": product_name,
                "description": base_mapping.plan.description or f"{product_name} membership purchase {base_mapping.plan.slug}",
                "tax_category": "saas",
                "custom_data": {
                    "soloapi_item_type": "subscription",
                    "soloapi_plan_id": str(base_mapping.plan_id),
                    "soloapi_purchase_action": str(metadata.get("purchase_action") or ""),
                },
            },
        )["data"]
        price = cls.create_price(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            payload={
                "product_id": product["id"],
                "name": f"{base_mapping.plan.name} {metadata.get('purchase_action') or 'purchase'}",
                "description": base_mapping.plan.description or f"{product_name} membership purchase {base_mapping.plan.slug}",
                "unit_price": {"amount": minor_amount, "currency_code": currency.upper()},
                "quantity": {"minimum": 1, "maximum": 1},
                "custom_data": {
                    "soloapi_item_type": "subscription",
                    "soloapi_plan_id": str(base_mapping.plan_id),
                    "soloapi_base_price_mapping_id": str(base_mapping.pk),
                },
            },
        )["data"]
        return PaymentPriceMapping.objects.create(
            provider="paddle",
            price_id=price["id"],
            item_type="subscription",
            workspace_product=base_mapping.workspace_product,
            plan=base_mapping.plan,
            credit_pack=None,
            is_active=True,
            metadata={
                **metadata,
                "paddle_product_id": product["id"],
                "paddle_product_name": product_name,
                "base_price_mapping_id": str(base_mapping.pk),
                "temporary_checkout_price": True,
                "synced_amount": minor_amount,
                "synced_currency": currency.upper(),
            },
        )

    @classmethod
    def verify_signature(
        cls,
        *,
        raw_body: bytes,
        signature_header: str,
        webhook_secret: str,
        tolerance: int | None = None,
    ) -> bool:
        if not raw_body or not signature_header or not webhook_secret:
            return False
        parts: dict[str, list[str]] = {}
        for item in signature_header.split(";"):
            key, _, value = item.partition("=")
            if key and value:
                parts.setdefault(key.strip(), []).append(value.strip())
        timestamp = (parts.get("ts") or [""])[0]
        signatures = parts.get("h1") or []
        if not timestamp or not signatures:
            return False
        try:
            signed_at = int(timestamp)
        except ValueError:
            return False
        max_age = cls.SIGNATURE_TOLERANCE_SECONDS if tolerance is None else tolerance
        if abs(int(time.time()) - signed_at) > max_age:
            return False
        signed_payload = f"{timestamp}:".encode() + raw_body
        expected = hmac.new(webhook_secret.encode(), signed_payload, hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, signature) for signature in signatures)

    @classmethod
    def checkout_payload(
        cls,
        *,
        account: User,
        mapping: PaymentPriceMapping,
        order: CreditRechargeOrder | None = None,
        workspace_product: WorkspaceProduct | None = None,
    ) -> PaddleCheckoutPayload:
        settings = PaymentSettings.load()
        if not (settings.paddle_enabled and settings.paddle_client_token):
            raise ValueError("Paddle checkout is not configured")
        product_context = None
        if workspace_product is None:
            product_context = ProductInstallationService.bootstrap_account(account)
            workspace_product = product_context.workspace_product
        workspace_product = mapping.workspace_product or workspace_product
        if mapping.workspace_product_id and mapping.workspace_product_id != workspace_product.pk:
            raise ValueError("Paddle price is not available for this workspace product")
        if order is None:
            order = cls._order_for_checkout(
                account=account,
                mapping=mapping,
                workspace_product=workspace_product,
                settings=settings,
            )
            effective_mapping_id = str((order.metadata or {}).get("paddle_price_mapping_id") or "")
            if effective_mapping_id and effective_mapping_id != str(mapping.pk):
                effective_mapping = PaymentPriceMapping.objects.select_related("plan", "credit_pack", "workspace_product").filter(
                    pk=effective_mapping_id,
                    provider="paddle",
                    item_type=mapping.item_type,
                ).first()
                if effective_mapping:
                    mapping = effective_mapping
        else:
            cls._prepare_existing_order_for_checkout(
                order=order,
                account=account,
                mapping=mapping,
                workspace_product=workspace_product,
            )
        custom_data = {
            "soloapi_account_id": str(account.pk),
            "soloapi_workspace_id": str(workspace_product.workspace_id),
            "soloapi_workspace_product_id": str(workspace_product.pk),
            "soloapi_price_mapping_id": str(mapping.pk),
            "soloapi_order_id": str(order.pk),
            "soloapi_order_no": order.order_no,
        }
        transaction_id = ""
        if settings.paddle_api_key:
            customer = cls.create_customer(
                api_key=settings.paddle_api_key,
                sandbox=settings.paddle_sandbox,
                email=cls._checkout_email(account),
                name=account.display_name or account.username or "",
            )["data"]
            address = cls.create_address(
                api_key=settings.paddle_api_key,
                sandbox=settings.paddle_sandbox,
                customer_id=customer["id"],
                country_code="CN",
            )["data"]
            transaction = cls.create_transaction(
                api_key=settings.paddle_api_key,
                sandbox=settings.paddle_sandbox,
                payload={
                    "customer_id": customer["id"],
                    "address_id": address["id"],
                    "items": [{"price_id": mapping.price_id, "quantity": 1}],
                    "custom_data": custom_data,
                },
            )["data"]
            transaction_id = str(transaction.get("id") or "")
            if transaction_id:
                order_metadata = dict(order.metadata or {})
                order_metadata["paddle_transaction_id"] = transaction_id
                order_metadata["paddle_customer_id"] = customer["id"]
                order_metadata["paddle_address_id"] = address["id"]
                order.metadata = order_metadata
                order.save(update_fields=["metadata", "updated_at"])
        return PaddleCheckoutPayload(
            price_id=mapping.price_id,
            transaction_id=transaction_id,
            custom_data=custom_data,
            client_token=settings.paddle_client_token,
            environment="sandbox" if settings.paddle_sandbox else "production",
        )

    @classmethod
    def _order_for_checkout(
        cls,
        *,
        account: User,
        mapping: PaymentPriceMapping,
        workspace_product: WorkspaceProduct,
        settings: PaymentSettings,
    ) -> CreditRechargeOrder:
        PackageGrantService.expire_pending_orders(user_id=str(account.pk))
        pending_filters = {
            "user": account,
            "status": "pending",
            "payment_provider": "paddle",
            "metadata__workspace_product_id": str(workspace_product.pk),
        }
        if mapping.item_type == "subscription" and mapping.plan_id:
            pending_filters["package_type"] = "subscription"
            pending_filters["metadata__plan_id"] = str(mapping.plan_id)
        else:
            pending_filters["metadata__paddle_price_mapping_id"] = str(mapping.pk)
        pending = CreditRechargeOrder.objects.filter(**pending_filters).order_by("-created_at").first()
        if pending:
            return pending

        metadata = {
            "payment_provider": "paddle",
            "paddle_price_id": mapping.price_id,
            "paddle_price_mapping_id": str(mapping.pk),
            "paddle_item_type": mapping.item_type,
        }
        if mapping.item_type == "credit_pack":
            if not mapping.credit_pack_id:
                raise ValueError("Paddle price is not mapped to a credit pack")
            return PackageGrantService.create_order(
                user=account,
                package=mapping.credit_pack,
                payment_provider="paddle",
                metadata={
                    **metadata,
                    "credit_pack_id": str(mapping.credit_pack_id),
                    "workspace_product_id": str(workspace_product.pk),
                },
            )

        if mapping.item_type == "subscription":
            if not mapping.plan_id:
                raise ValueError("Paddle price is not mapped to a subscription plan")
            amount_minor = str((mapping.metadata or {}).get("synced_amount") or "")
            currency = str((mapping.metadata or {}).get("synced_currency") or "").upper()
            if (not amount_minor or not currency) and settings.paddle_api_key:
                price = cls.get_price(
                    api_key=settings.paddle_api_key,
                    sandbox=settings.paddle_sandbox,
                    price_id=mapping.price_id,
                )["data"]
                unit_price = price.get("unit_price") or {}
                amount_minor = str(unit_price.get("amount") or "")
                currency = str(unit_price.get("currency_code") or "").upper()
            if not amount_minor or not currency:
                raise ValueError("Paddle subscription price amount is missing")
            original_amount = cls.minor_units_to_amount(amount_minor, currency)
            purchase = SubscriptionPurchaseService.prepare_purchase(
                account=account,
                plan=mapping.plan,
                workspace_product=workspace_product,
                price_amount=original_amount,
                price_currency=currency,
            )
            checkout_mapping = mapping
            payable_amount = Decimal(str(purchase["subscription_payable_amount"]))
            if purchase["purchase_action"] == "upgrade" and payable_amount != original_amount:
                checkout_mapping = cls.create_one_time_subscription_price_mapping(
                    base_mapping=mapping,
                    amount=payable_amount,
                    currency=currency,
                    metadata=purchase,
                )
            effective_monthly_credits = effective_plan_monthly_credits(mapping.plan, workspace_product)
            credit_multiplier = (
                product_subscription_credit_multiplier(workspace_product)
                if not mapping.plan.workspace_product_id
                else Decimal("1")
            )
            return PackageGrantService.create_subscription_order(
                user=account,
                plan=checkout_mapping.plan,
                workspace_product=workspace_product,
                price_amount=payable_amount,
                price_currency=currency,
                credit_amount=effective_monthly_credits,
                payment_provider="paddle",
                metadata={
                    **metadata,
                    **purchase,
                    "plan_id": str(checkout_mapping.plan_id),
                    "base_plan_id": str(mapping.plan_id),
                    "base_monthly_credits": str(mapping.plan.monthly_credits),
                    "subscription_credit_multiplier": str(credit_multiplier),
                    "effective_monthly_credits": str(effective_monthly_credits),
                    "workspace_product_id": str(workspace_product.pk),
                    "paddle_price_id": checkout_mapping.price_id,
                    "paddle_price_mapping_id": str(checkout_mapping.pk),
                    "base_paddle_price_mapping_id": str(mapping.pk),
                },
            )

        raise ValueError("Unsupported Paddle item type")

    @staticmethod
    def _checkout_email(account: User) -> str:
        email = str(account.email or "").strip()
        if re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email) and not email.lower().endswith(".local"):
            return email
        local_part = re.sub(r"[^a-z0-9._-]+", "-", str(account.username or account.pk).lower()).strip("-")
        return f"{local_part or account.pk}@soloapi.cloud"

    @staticmethod
    def _prepare_existing_order_for_checkout(
        *,
        order: CreditRechargeOrder,
        account: User,
        mapping: PaymentPriceMapping,
        workspace_product: WorkspaceProduct,
    ) -> None:
        if order.user_id != account.pk:
            raise ValueError("Order is not owned by this account")
        if order.status != "pending":
            raise ValueError("Order is not pending")
        if order.package_id and mapping.credit_pack_id and order.package_id != mapping.credit_pack_id:
            raise ValueError("Paddle price does not match this order")
        if mapping.item_type == "subscription" and order.package_type != "subscription":
            raise ValueError("Paddle price does not match this order")
        if order.workspace_product_id and order.workspace_product_id != workspace_product.pk:
            raise ValueError("Order is not available for this workspace product")
        metadata = dict(order.metadata or {})
        metadata.update(
            {
                "payment_provider": "paddle",
                "paddle_price_id": mapping.price_id,
                "paddle_price_mapping_id": str(mapping.pk),
                "paddle_item_type": mapping.item_type,
                "workspace_product_id": str(workspace_product.pk),
            }
        )
        if mapping.credit_pack_id:
            metadata["credit_pack_id"] = str(mapping.credit_pack_id)
        if mapping.plan_id:
            metadata["plan_id"] = str(mapping.plan_id)
        update_fields = ["metadata", "updated_at"]
        order.metadata = metadata
        if order.payment_provider != "paddle":
            order.payment_provider = "paddle"
            update_fields.append("payment_provider")
        order.save(update_fields=update_fields)

    @classmethod
    def process_webhook(cls, *, payload: dict) -> PaymentEvent:
        event_id = str(payload.get("event_id") or payload.get("id") or "")
        event_type = str(payload.get("event_type") or payload.get("type") or "")
        if not event_id:
            raise ValueError("Missing Paddle event_id")
        if not event_type:
            raise ValueError("Missing Paddle event_type")
        try:
            with db_transaction.atomic():
                event = PaymentEvent.objects.create(
                    provider="paddle",
                    provider_event_id=event_id,
                    event_type=event_type,
                    payload=payload,
                )
                cls._process_locked_event(event)
                return event
        except IntegrityError:
            return PaymentEvent.objects.get(provider="paddle", provider_event_id=event_id)

    @classmethod
    def sync_order_transaction(cls, *, order: CreditRechargeOrder) -> CreditRechargeOrder:
        if order.status == "paid" and order.payment_provider == "paddle" and order.package_type == "subscription":
            return cls.grant_paid_subscription_order(order=order)
        if order.status != "pending" or order.payment_provider != "paddle":
            return order
        transaction_id = str((order.metadata or {}).get("paddle_transaction_id") or "")
        if not transaction_id:
            return order
        settings = PaymentSettings.load()
        if not (settings.paddle_enabled and settings.paddle_api_key):
            return order
        transaction = cls.get_transaction(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            transaction_id=transaction_id,
        ).get("data") or {}
        status = str(transaction.get("status") or "").strip().lower()
        if status not in {"completed", "paid"}:
            return order
        event = cls.process_webhook(
            payload={
                "event_id": f"paddle_sync_{transaction_id}_{status}",
                "event_type": "transaction.completed",
                "data": transaction,
            }
        )
        if event.status == "failed":
            raise ValueError(event.error or "Paddle transaction sync failed")
        order.refresh_from_db()
        return order

    @classmethod
    def grant_paid_subscription_order(cls, *, order: CreditRechargeOrder) -> CreditRechargeOrder:
        order.refresh_from_db()
        if order.status != "paid" or order.payment_provider != "paddle" or order.package_type != "subscription":
            return order
        metadata = dict(order.metadata or {})
        mapping_id = str(metadata.get("paddle_price_mapping_id") or "")
        mapping = PaymentPriceMapping.objects.select_related("plan", "workspace_product").filter(
            pk=mapping_id,
            provider="paddle",
            item_type="subscription",
        ).first()
        if not mapping:
            return order
        transaction_id = str(metadata.get("paddle_transaction_id") or order.payment_trade_no or order.pk)
        event, _created = PaymentEvent.objects.get_or_create(
            provider="paddle",
            provider_event_id=f"paddle_subscription_grant_{transaction_id}",
            defaults={
                "event_type": "subscription.grant",
                "payload": {
                    "data": {
                        "id": transaction_id,
                        "custom_data": {
                            "soloapi_order_id": str(order.pk),
                            "soloapi_order_no": order.order_no,
                            "soloapi_account_id": str(order.account_id or order.user_id),
                            "soloapi_workspace_id": str(order.workspace_product.workspace_id)
                            if order.workspace_product_id
                            else "",
                            "soloapi_workspace_product_id": str(order.workspace_product_id or ""),
                            "soloapi_price_mapping_id": str(mapping.pk),
                        },
                    }
                },
            },
        )
        try:
            cls._activate_subscription_from_transaction(event, mapping, event.payload.get("data") or {}, order)
            event.status = "processed"
            event.processed_at = timezone.now()
            event.error = ""
            event.save(update_fields=["status", "processed_at", "error"])
        except Exception as exc:
            event.status = "failed"
            event.error = str(exc)
            event.processed_at = timezone.now()
            event.save(update_fields=["status", "error", "processed_at"])
            raise
        order.refresh_from_db()
        return order

    @classmethod
    def _process_locked_event(cls, event: PaymentEvent) -> None:
        try:
            if event.event_type == "transaction.completed":
                cls._handle_transaction_completed(event)
            elif event.event_type in {"subscription.created", "subscription.activated"}:
                cls._handle_subscription_upsert(event, activate_plan=True)
            elif event.event_type == "subscription.canceled":
                cls._handle_subscription_canceled(event)
            else:
                event.status = "ignored"
                event.processed_at = timezone.now()
                event.save(update_fields=["status", "processed_at"])
                return
            event.status = "processed"
            event.processed_at = timezone.now()
            event.error = ""
            event.save(update_fields=["status", "processed_at", "error"])
        except Exception as exc:
            event.status = "failed"
            event.error = str(exc)
            event.processed_at = timezone.now()
            event.save(update_fields=["status", "error", "processed_at"])
            raise

    @classmethod
    def _handle_transaction_completed(cls, event: PaymentEvent) -> None:
        data = event.payload.get("data") or {}
        mapping = cls._mapping_from_payload_data(data)
        order = cls._order_from_data(data)
        transaction_id = str(data.get("id") or event.provider_event_id)
        if mapping.item_type == "subscription":
            cls._record_subscription_payment(event, mapping, data)
            if order:
                PackageGrantService.mark_paid_without_grant(
                    order_id=str(order.pk),
                    payment_provider="paddle",
                    payment_trade_no=transaction_id,
                )
                order.refresh_from_db()
                cls._activate_subscription_from_transaction(event, mapping, data, order)
            return
        if mapping.item_type != "credit_pack" or not mapping.credit_pack_id:
            raise ValueError("Paddle price is not mapped to a credit pack")
        if order:
            PackageGrantService.mark_paid(
                order_id=str(order.pk),
                payment_provider="paddle",
                payment_trade_no=transaction_id,
            )
            return

        credit_pack = mapping.credit_pack
        workspace_product = mapping.workspace_product or credit_pack.workspace_product or cls._workspace_product_from_data(data)
        account = cls._account_from_data(data)
        product_user = ProductInstallationService.ensure_product_user(
            workspace_product=workspace_product,
            account=account,
            source="paddle",
        )
        credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
        CreditAccountLedgerService.apply_credit_change(
            credit_account_id=str(credit_account.pk),
            amount=Decimal(credit_pack.credit_amount),
            reason="paddle_credit_pack",
            source_type="paddle_transaction",
            source_id=transaction_id,
            idempotency_key=f"paddle_credit_pack:{transaction_id}",
            metadata={
                "payment_event_id": str(event.pk),
                "price_id": mapping.price_id,
                "credit_pack_id": str(credit_pack.pk),
                "workspace_product_id": str(workspace_product.pk),
            },
        )

    @classmethod
    def _handle_subscription_upsert(cls, event: PaymentEvent, *, activate_plan: bool) -> None:
        data = event.payload.get("data") or {}
        mapping = cls._mapping_from_payload_data(data)
        if mapping.item_type != "subscription" or not mapping.plan_id:
            raise ValueError("Paddle price is not mapped to a subscription plan")
        plan = mapping.plan
        workspace = cls._workspace_from_data(data)
        workspace_product = mapping.workspace_product or cls._workspace_product_from_data(data)
        period = data.get("current_billing_period") or {}
        subscription, _ = Subscription.objects.update_or_create(
            provider="paddle",
            provider_subscription_id=str(data.get("id") or ""),
            defaults={
                "workspace": workspace,
                "workspace_product": workspace_product,
                "plan": plan,
                "status": cls._normalize_subscription_status(data.get("status") or "active"),
                "current_period_starts_at": cls._parse_dt(period.get("starts_at")),
                "current_period_ends_at": cls._parse_dt(period.get("ends_at")),
                "metadata": data,
            },
        )
        if activate_plan:
            cls._set_workspace_plan(workspace, plan)
            cls._grant_subscription_period_credits(event, subscription)
            order = cls._order_from_data(data)
            if order:
                PackageGrantService.mark_granted(order_id=str(order.pk))

    @classmethod
    def _activate_subscription_from_transaction(
        cls,
        event: PaymentEvent,
        mapping: PaymentPriceMapping,
        data: dict,
        order: CreditRechargeOrder,
    ) -> Subscription:
        if mapping.item_type != "subscription" or not mapping.plan_id:
            raise ValueError("Paddle price is not mapped to a subscription plan")
        if not order.workspace_product_id:
            raise ValueError("Subscription order has no workspace product")
        workspace_product = order.workspace_product or mapping.workspace_product or cls._workspace_product_from_data(data)
        workspace = workspace_product.workspace
        subscription_id = str(data.get("subscription_id") or "").strip()
        transaction_id = str(data.get("id") or order.payment_trade_no or order.pk)
        provider_subscription_id = subscription_id or f"txn_{transaction_id}"
        period = data.get("billing_period") or data.get("current_billing_period") or {}
        order_metadata = dict(order.metadata or {})
        purchase_action = str(order_metadata.get("purchase_action") or "new")
        existing_subscription = None
        active_subscription_id = str(order_metadata.get("active_subscription_id") or "")
        if active_subscription_id:
            existing_subscription = Subscription.objects.filter(pk=active_subscription_id).first()
        starts_at = cls._parse_dt(period.get("starts_at")) or order.paid_at or timezone.now()
        ends_at = cls._parse_dt(period.get("ends_at"))
        if existing_subscription and purchase_action == "renew":
            starts_at = existing_subscription.current_period_starts_at or starts_at
            stack_from = existing_subscription.current_period_ends_at
            if not stack_from or stack_from < timezone.now():
                stack_from = timezone.now()
            ends_at = stack_from + SubscriptionPurchaseService.period_delta(mapping.plan.billing_interval)
            provider_subscription_id = existing_subscription.provider_subscription_id
        elif existing_subscription and purchase_action == "upgrade":
            starts_at = timezone.now()
            ends_at = ends_at or cls._default_period_end(starts_at, mapping.plan.billing_interval)
            provider_subscription_id = existing_subscription.provider_subscription_id
        else:
            ends_at = ends_at or cls._default_period_end(starts_at, mapping.plan.billing_interval)
        subscription_metadata = {
            **data,
            **order_metadata,
            "soloapi_account_id": str(order.account_id or order.user_id),
            "soloapi_order_id": str(order.pk),
            "purchase_action": purchase_action,
            "last_payment_transaction_id": transaction_id,
        }
        subscription, _ = Subscription.objects.update_or_create(
            provider="paddle",
            provider_subscription_id=provider_subscription_id,
            defaults={
                "workspace": workspace,
                "workspace_product": workspace_product,
                "plan": mapping.plan,
                "status": "active",
                "current_period_starts_at": starts_at,
                "current_period_ends_at": ends_at,
                "metadata": subscription_metadata,
            },
        )
        cls._set_workspace_plan(workspace, mapping.plan)
        cls._grant_subscription_order_credits(event, subscription, order)
        PackageGrantService.mark_granted(order_id=str(order.pk))
        return subscription

    @classmethod
    def _handle_subscription_canceled(cls, event: PaymentEvent) -> None:
        data = event.payload.get("data") or {}
        provider_subscription_id = str(data.get("id") or "")
        subscription = Subscription.objects.select_related("workspace").filter(
            provider="paddle",
            provider_subscription_id=provider_subscription_id,
        ).first()
        if not subscription:
            mapping = cls._mapping_from_payload_data(data)
            workspace = cls._workspace_from_data(data)
            workspace_product = mapping.workspace_product or cls._workspace_product_from_data(data)
            subscription = Subscription.objects.create(
                provider="paddle",
                provider_subscription_id=provider_subscription_id,
                workspace=workspace,
                workspace_product=workspace_product,
                plan=mapping.plan,
                status="canceled",
                canceled_at=timezone.now(),
                metadata=data,
            )
        else:
            subscription.status = "canceled"
            subscription.canceled_at = timezone.now()
            subscription.metadata = data
            subscription.save(update_fields=["status", "canceled_at", "metadata", "updated_at"])
        cls._set_workspace_free(subscription.workspace)

    @staticmethod
    def _record_subscription_payment(event: PaymentEvent, mapping: PaymentPriceMapping, data: dict) -> None:
        metadata = dict(mapping.metadata or {})
        metadata["last_transaction_id"] = str(data.get("id") or "")
        metadata["last_payment_event_id"] = str(event.pk)
        mapping.metadata = metadata
        mapping.save(update_fields=["metadata", "updated_at"])

    @classmethod
    def _grant_subscription_period_credits(cls, event: PaymentEvent, subscription: Subscription) -> None:
        metadata = dict(subscription.metadata or {})
        amount = Decimal(str(metadata.get("effective_monthly_credits") or subscription.plan.monthly_credits))
        if amount <= 0:
            return
        custom = metadata.get("custom_data") if isinstance(metadata.get("custom_data"), dict) else {}
        account_id = str(metadata.get("soloapi_account_id") or custom.get("soloapi_account_id") or "")
        account = User.objects.filter(pk=account_id).first() if account_id else None
        account = account or subscription.workspace.owner_account
        if not account:
            raise ValueError("Workspace has no owner account for subscription credits")
        product_user = ProductInstallationService.ensure_product_user(
            workspace_product=subscription.workspace_product,
            account=account,
            source="paddle_subscription",
        )
        credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
        period_key = (
            subscription.current_period_starts_at.isoformat()
            if subscription.current_period_starts_at
            else event.provider_event_id
        )
        CreditAccountLedgerService.apply_credit_change(
            credit_account_id=str(credit_account.pk),
            amount=amount,
            reason="paddle_subscription_period",
            source_type="paddle_subscription",
            source_id=subscription.provider_subscription_id,
            idempotency_key=f"paddle_subscription:{subscription.provider_subscription_id}:{period_key}",
            metadata={
                "payment_event_id": str(event.pk),
                "plan_id": str(subscription.plan_id),
                "workspace_id": str(subscription.workspace_id),
                "workspace_product_id": str(subscription.workspace_product_id),
            },
        )

    @classmethod
    def _grant_subscription_order_credits(
        cls,
        event: PaymentEvent,
        subscription: Subscription,
        order: CreditRechargeOrder,
    ) -> None:
        amount = Decimal(order.credit_amount or subscription.plan.monthly_credits)
        if amount <= 0:
            return
        account = order.account or order.user or subscription.workspace.owner_account
        if not account:
            raise ValueError("Subscription order has no account for credits")
        product_user = order.product_user or ProductInstallationService.ensure_product_user(
            workspace_product=subscription.workspace_product,
            account=account,
            source="paddle_subscription",
        )
        credit_account = order.credit_account or ProductInstallationService.ensure_credit_account(product_user=product_user)
        CreditAccountLedgerService.apply_credit_change(
            credit_account_id=str(credit_account.pk),
            amount=amount,
            reason="paddle_subscription_period",
            source_type="paddle_subscription_order",
            source_id=str(order.pk),
            idempotency_key=f"paddle_subscription_order:{order.pk}",
            metadata={
                "payment_event_id": str(event.pk),
                "subscription_id": str(subscription.pk),
                "provider_subscription_id": subscription.provider_subscription_id,
                "plan_id": str(subscription.plan_id),
                "workspace_id": str(subscription.workspace_id),
                "workspace_product_id": str(subscription.workspace_product_id),
                "order_no": order.order_no,
                "purchase_action": str((order.metadata or {}).get("purchase_action") or ""),
            },
        )

    @classmethod
    def _mapping_from_payload_data(cls, data: dict) -> PaymentPriceMapping:
        price_id = cls._price_id_from_data(data)
        if not price_id:
            raise ValueError("Missing Paddle price_id")
        mapping = (
            PaymentPriceMapping.objects.select_related("plan", "credit_pack", "workspace_product")
            .filter(provider="paddle", price_id=price_id, is_active=True)
            .first()
        )
        if not mapping:
            raise ValueError(f"Paddle price is not mapped: {price_id}")
        return mapping

    @staticmethod
    def _price_id_from_data(data: dict) -> str:
        custom_data = data.get("custom_data") or {}
        mapping_id = custom_data.get("soloapi_price_mapping_id")
        if mapping_id:
            mapping = PaymentPriceMapping.objects.filter(pk=mapping_id, provider="paddle").first()
            if mapping:
                return mapping.price_id
        items = data.get("items") or []
        if items:
            item = items[0] or {}
            price = item.get("price") or {}
            return str(item.get("price_id") or price.get("id") or "")
        return ""

    @staticmethod
    def _custom_data(data: dict) -> dict:
        custom = data.get("custom_data") or {}
        if not custom and data.get("subscription_id"):
            custom = data.get("subscription", {}).get("custom_data") or {}
        return custom

    @classmethod
    def _order_from_data(cls, data: dict) -> CreditRechargeOrder | None:
        custom = cls._custom_data(data)
        order_id = str(custom.get("soloapi_order_id") or "")
        if not order_id:
            return None
        return CreditRechargeOrder.objects.filter(pk=order_id).first()

    @classmethod
    def _workspace_from_data(cls, data: dict) -> Workspace:
        custom = cls._custom_data(data)
        workspace_id = str(custom.get("soloapi_workspace_id") or "")
        workspace = Workspace.objects.filter(pk=workspace_id).first()
        if not workspace:
            raise ValueError("Workspace not found for Paddle event")
        return workspace

    @classmethod
    def _workspace_product_from_data(cls, data: dict) -> WorkspaceProduct:
        custom = cls._custom_data(data)
        workspace_product_id = str(custom.get("soloapi_workspace_product_id") or "")
        workspace_product = WorkspaceProduct.objects.filter(pk=workspace_product_id).first()
        if not workspace_product:
            raise ValueError("Workspace product not found for Paddle event")
        return workspace_product

    @classmethod
    def _account_from_data(cls, data: dict) -> User:
        custom = cls._custom_data(data)
        account_id = str(custom.get("soloapi_account_id") or "")
        account = User.objects.filter(pk=account_id).first()
        if not account:
            workspace = cls._workspace_from_data(data)
            account = workspace.owner_account
        if not account:
            raise ValueError("Account not found for Paddle event")
        return account

    @staticmethod
    def _set_workspace_plan(workspace: Workspace, plan: Plan) -> None:
        settings = dict(workspace.settings or {})
        settings["billing_plan"] = {
            "slug": plan.slug,
            "name": plan.name,
            "plan_id": str(plan.pk),
            "status": "active",
            "provider": "paddle",
        }
        workspace.settings = settings
        workspace.save(update_fields=["settings", "updated_at"])

    @staticmethod
    def _set_workspace_free(workspace: Workspace) -> None:
        settings = dict(workspace.settings or {})
        settings["billing_plan"] = {
            "slug": "free",
            "name": "Free",
            "status": "free",
            "provider": "paddle",
        }
        workspace.settings = settings
        workspace.save(update_fields=["settings", "updated_at"])

    @staticmethod
    def _normalize_subscription_status(status: str) -> str:
        value = str(status or "active").lower()
        if value in {"active", "trialing", "past_due", "paused", "canceled"}:
            return value
        return "active"

    @staticmethod
    def _parse_dt(value: Any):
        if not value:
            return None
        parsed = dateparse.parse_datetime(str(value))
        if parsed and timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone=UTC)
        return parsed

    @staticmethod
    def _default_period_end(starts_at, interval: str):
        if str(interval or "").lower() == "year":
            return starts_at + timezone.timedelta(days=365)
        return starts_at + timezone.timedelta(days=30)
