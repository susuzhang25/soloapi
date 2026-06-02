from __future__ import annotations

import hashlib
import hmac
import time
from decimal import Decimal
from typing import Any

import httpx

from .base import BasePaymentProvider, CheckoutResult

CHECKOUT_SESSIONS_URL = "https://api.stripe.com/v1/checkout/sessions"


class StripeProvider(BasePaymentProvider):
    def __init__(self, *, secret_key: str, webhook_secret: str = "", currency: str = "USD"):
        self.secret_key = secret_key
        self.webhook_secret = webhook_secret
        self.currency = (currency or "USD").lower()

    @staticmethod
    def amount_to_minor_units(amount: str | Decimal) -> int:
        value = Decimal(str(amount)) * Decimal("100")
        if value != value.to_integral_value():
            raise ValueError("Payment amount must be in whole cents")
        units = int(value)
        if units <= 0:
            raise ValueError("Payment amount must be greater than zero")
        return units

    amount_to_cents = amount_to_minor_units

    @staticmethod
    def verify_signature(raw_body: bytes, signature_header: str, webhook_secret: str, tolerance: int = 300) -> bool:
        if not raw_body or not signature_header or not webhook_secret:
            return False
        parts = {}
        for item in signature_header.split(","):
            key, _, value = item.partition("=")
            if key and value:
                parts.setdefault(key, []).append(value)
        timestamp = (parts.get("t") or [""])[0]
        signatures = parts.get("v1") or []
        if not timestamp or not signatures:
            return False
        try:
            signed_at = int(timestamp)
        except ValueError:
            return False
        if abs(int(time.time()) - signed_at) > tolerance:
            return False
        payload = f"{timestamp}.".encode() + raw_body
        expected = hmac.new(webhook_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, signature) for signature in signatures)

    def create_checkout(
        self,
        *,
        order_no: str,
        amount: str,
        currency: str,
        description: str,
        payway: str,
        return_url: str = "",
        openid: str | None = None,
        order_id: str = "",
        user_id: str = "",
        user_email: str = "",
    ) -> CheckoutResult:
        if payway != "stripe":
            raise ValueError("Unsupported payment method")
        success_url = return_url or ""
        cancel_url = return_url or ""
        data = {
            "mode": "payment",
            "success_url": success_url,
            "cancel_url": cancel_url,
            "client_reference_id": order_id or order_no,
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": (currency or self.currency).lower(),
            "line_items[0][price_data][unit_amount]": str(self.amount_to_minor_units(amount)),
            "line_items[0][price_data][product_data][name]": description,
            "metadata[soloapi_order_id]": order_id,
            "metadata[soloapi_order_no]": order_no,
            "metadata[soloapi_user_id]": user_id,
        }
        if user_email:
            data["customer_email"] = user_email
        try:
            response = httpx.post(
                CHECKOUT_SESSIONS_URL,
                data=data,
                auth=(self.secret_key, ""),
                timeout=15,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise ValueError("Stripe checkout request failed") from exc
        except ValueError as exc:
            raise ValueError("Stripe checkout response is not valid JSON") from exc
        pay_url = str(payload.get("url") or "")
        if not pay_url:
            raise ValueError("Stripe checkout response missing url")
        return CheckoutResult(pay_url=pay_url)

    def verify_webhook(self, data: dict) -> bool:
        raw_body = data.get("_raw_body", b"")
        signature = str(data.get("_signature") or "")
        return isinstance(raw_body, bytes) and self.verify_signature(raw_body, signature, self.webhook_secret)

    def parse_webhook(self, data: dict) -> dict:
        payload = data.get("payload") if "payload" in data else data
        if not isinstance(payload, dict):
            raise ValueError("Invalid Stripe webhook payload")
        event_type = str(payload.get("type") or "")
        obj: dict[str, Any] = ((payload.get("data") or {}).get("object") or {})
        metadata = obj.get("metadata") or {}
        return {
            "event_name": event_type,
            "order_id": str(metadata.get("soloapi_order_id") or obj.get("client_reference_id") or ""),
            "order_no": str(metadata.get("soloapi_order_no") or ""),
            "trade_no": str(obj.get("payment_intent") or obj.get("id") or ""),
            "amount_total": obj.get("amount_total"),
            "currency": str(obj.get("currency") or "").upper(),
            "provider": "stripe",
        }
