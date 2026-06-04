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
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.products.models import WorkspaceProduct
from apps.products.services import ProductInstallationService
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
            ):
                return mapping

        product = cls.create_product(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            payload={
                "name": f"SoloAPI {credit_pack.name or 'Credit Pack'}",
                "description": credit_pack.description or f"SoloAPI credit pack {credit_pack.pk}",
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
                "description": credit_pack.description or f"SoloAPI credit pack {credit_pack.pk}",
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
            if current_price.get("status") == "active" and amount_matches and currency_matches and (
                minimum is None or amount >= minimum
            ):
                return mapping
        except (ValueError, TypeError):
            current_price = {}
            unit_price = {}
            currency_code = desired_currency or "USD"

        minimum_amount = PADDLE_MINIMUM_MINOR_UNITS.get(currency_code, 70)
        price_amount = desired_amount or str(minimum_amount)
        product_id = str(current_price.get("product_id") or (mapping.metadata or {}).get("paddle_product_id") or "")
        if not product_id:
            product = cls.create_product(
                api_key=settings.paddle_api_key,
                sandbox=settings.paddle_sandbox,
                payload={
                    "name": f"SoloAPI {mapping.plan.name}",
                    "description": mapping.plan.description or f"SoloAPI subscription plan {mapping.plan.slug}",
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
                "description": mapping.plan.description or f"SoloAPI subscription plan {mapping.plan.slug}",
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
                        "synced_amount": price_amount,
                        "synced_currency": currency_code,
                    },
                },
            )
        return new_mapping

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
        pending = (
            CreditRechargeOrder.objects.filter(
                user=account,
                status="pending",
                payment_provider="paddle",
                metadata__paddle_price_mapping_id=str(mapping.pk),
                metadata__workspace_product_id=str(workspace_product.pk),
            )
            .order_by("-created_at")
            .first()
        )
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
            return PackageGrantService.create_subscription_order(
                user=account,
                plan=mapping.plan,
                workspace_product=workspace_product,
                price_amount=cls.minor_units_to_amount(amount_minor, currency),
                price_currency=currency,
                payment_provider="paddle",
                metadata={
                    **metadata,
                    "plan_id": str(mapping.plan_id),
                    "workspace_product_id": str(workspace_product.pk),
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
        amount = Decimal(subscription.plan.monthly_credits)
        if amount <= 0:
            return
        account = subscription.workspace.owner_account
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
