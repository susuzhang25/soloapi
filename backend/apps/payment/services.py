from __future__ import annotations

import logging
import secrets
import uuid

from django.conf import settings
from django.db import transaction as db_transaction

from apps.billing.models import CreditRechargeOrder
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.payment.providers.base import CheckoutResult
from apps.payment.providers.mbd import MbdPayProvider

logger = logging.getLogger(__name__)


class PaymentService:
    MBD_OUT_TRADE_NO_KEY = "mbd_out_trade_no"
    MBD_CHECKOUT_TOKEN_KEY = "mbd_checkout_token"
    MBD_ORDER_NO_MAX_LENGTH = 32

    @staticmethod
    def build_public_url(request, path: str) -> str:
        public_base_url = getattr(settings, "PUBLIC_BASE_URL", "").rstrip("/")
        if public_base_url:
            return f"{public_base_url}{path}"
        return request.build_absolute_uri(path)

    @staticmethod
    def get_provider() -> MbdPayProvider | None:
        gs = PaymentSettings.load_with_gateway_fallback()
        if not gs.mbd_enabled or not gs.mbd_app_id or not gs.mbd_app_key:
            return None
        return MbdPayProvider(app_id=gs.mbd_app_id, app_key=gs.mbd_app_key)

    @classmethod
    def _get_mbd_out_trade_no(cls, order: CreditRechargeOrder) -> str:
        metadata = dict(order.metadata or {})
        existing = str(metadata.get(cls.MBD_OUT_TRADE_NO_KEY) or "")
        if existing:
            return existing

        out_trade_no = order.order_no
        if not cls.is_mbd_order_no_compatible(out_trade_no):
            out_trade_no = order.id.hex
        metadata[cls.MBD_OUT_TRADE_NO_KEY] = out_trade_no
        order.metadata = metadata
        order.save(update_fields=["metadata", "updated_at"])
        return out_trade_no

    @classmethod
    def is_mbd_order_no_compatible(cls, order_no: str) -> bool:
        return bool(order_no and len(order_no) <= cls.MBD_ORDER_NO_MAX_LENGTH and order_no.isalnum())

    @classmethod
    def ensure_checkout_token(cls, order: CreditRechargeOrder) -> str:
        metadata = dict(order.metadata or {})
        token = str(metadata.get(cls.MBD_CHECKOUT_TOKEN_KEY) or "")
        if token:
            return token

        token = secrets.token_urlsafe(32)
        metadata[cls.MBD_CHECKOUT_TOKEN_KEY] = token
        order.metadata = metadata
        order.save(update_fields=["metadata", "updated_at"])
        return token

    @classmethod
    def checkout_token_matches(cls, order: CreditRechargeOrder, token: str) -> bool:
        expected = str((order.metadata or {}).get(cls.MBD_CHECKOUT_TOKEN_KEY) or "")
        return bool(expected and token and secrets.compare_digest(expected, token))

    @classmethod
    def _find_order_by_mbd_out_trade_no(
        cls,
        out_trade_no: str,
        *,
        for_update: bool = False,
    ) -> CreditRechargeOrder | None:
        orders = CreditRechargeOrder.objects
        if for_update:
            orders = orders.select_for_update()

        order = orders.filter(order_no=out_trade_no).first()
        if order:
            return order
        order = orders.filter(metadata__mbd_out_trade_no=out_trade_no).first()
        if order:
            return order
        try:
            return orders.filter(pk=uuid.UUID(out_trade_no)).first()
        except (TypeError, ValueError, AttributeError):
            return None

    @staticmethod
    def _parse_webhook_amount_total(amount_total) -> int:
        if isinstance(amount_total, bool) or not isinstance(amount_total, int):
            raise ValueError("Invalid payment amount in webhook data")
        if amount_total <= 0:
            raise ValueError("Invalid payment amount in webhook data")
        return amount_total

    @classmethod
    def create_checkout(
        cls,
        *,
        order,
        payway: str,
        return_url: str = "",
        openid: str | None = None,
    ) -> CheckoutResult:
        provider = cls.get_provider()
        if not provider:
            raise ValueError("Payment not configured")
        order_no = order.order_no
        if isinstance(provider, MbdPayProvider):
            order_no = cls._get_mbd_out_trade_no(order)
        return provider.create_checkout(
            order_no=order_no,
            amount=str(order.price_amount),
            currency=order.price_currency,
            description=order.package_name,
            payway=payway,
            return_url=return_url,
            openid=openid,
        )

    @classmethod
    def handle_webhook(cls, payload: dict) -> dict:
        provider = cls.get_provider()
        if not provider:
            raise ValueError("Payment not configured")
        if not provider.verify_webhook(payload):
            raise ValueError("Signature verification failed")
        parsed = provider.parse_webhook(payload)
        order_no = parsed["order_no"]
        if not order_no:
            raise ValueError("Missing order_no in webhook data")
        paid_amount = cls._parse_webhook_amount_total(parsed.get("amount_total"))
        with db_transaction.atomic():
            order = cls._find_order_by_mbd_out_trade_no(order_no, for_update=True)
            if not order:
                raise ValueError(f"Order not found: {order_no}")
            if order.status in ("granted", "paid"):
                return parsed  # idempotent
            expected_amount = MbdPayProvider.amount_to_cents(order.price_amount)
            if paid_amount != expected_amount:
                raise ValueError("Payment amount does not match order amount")
            PackageGrantService.mark_paid(
                order_id=str(order.id),
                payment_provider=parsed["provider"],
                payment_trade_no=parsed["trade_no"],
            )
        return parsed

    @classmethod
    def available_methods(cls) -> list[str]:
        if cls.get_provider():
            return ["wx", "alipay"]
        return []
