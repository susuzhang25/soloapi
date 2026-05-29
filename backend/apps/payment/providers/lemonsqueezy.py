from __future__ import annotations

import hashlib
import hmac
import logging
from decimal import Decimal
from typing import Any

import httpx

from .base import BasePaymentProvider, CheckoutResult

logger = logging.getLogger(__name__)

CHECKOUTS_URL = "https://api.lemonsqueezy.com/v1/checkouts"


class LemonSqueezyProvider(BasePaymentProvider):
    def __init__(
        self,
        *,
        api_key: str,
        signing_secret: str,
        store_id: str,
        variant_id: str,
        test_mode: bool = False,
    ):
        self.api_key = api_key
        self.signing_secret = signing_secret
        self.store_id = store_id
        self.variant_id = variant_id
        self.test_mode = test_mode

    @staticmethod
    def amount_to_cents(amount: str | Decimal) -> int:
        cents = Decimal(str(amount)) * Decimal("100")
        if cents != cents.to_integral_value():
            raise ValueError("Payment amount must be in whole cents")
        amount_total = int(cents)
        if amount_total <= 0:
            raise ValueError("Payment amount must be greater than zero")
        return amount_total

    @staticmethod
    def verify_signature(raw_body: bytes, signature: str, signing_secret: str) -> bool:
        if not signature or not signing_secret:
            return False
        digest = hmac.new(signing_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(digest, signature)

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/vnd.api+json",
            "Content-Type": "application/vnd.api+json",
            "Authorization": f"Bearer {self.api_key}",
        }

    @staticmethod
    def _post_json(url: str, *, headers: dict[str, str], payload: dict[str, Any]) -> dict:
        try:
            resp = httpx.post(url, headers=headers, json=payload, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as exc:
            logger.warning("Lemon Squeezy checkout error response: %s", exc.response.text)
            raise ValueError("Lemon Squeezy checkout request failed") from exc
        except httpx.HTTPError as exc:
            raise ValueError("Lemon Squeezy checkout request failed") from exc
        except ValueError as exc:
            raise ValueError("Lemon Squeezy checkout response is not valid JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("Lemon Squeezy checkout response is not an object")
        return data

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
        if payway != "lemonsqueezy":
            raise ValueError("Unsupported payment method")

        custom_data = {
            "soloapi_order_id": order_id,
            "soloapi_order_no": order_no,
            "soloapi_user_id": user_id,
        }
        payload: dict[str, Any] = {
            "data": {
                "type": "checkouts",
                "attributes": {
                    "custom_price": self.amount_to_cents(amount),
                    "product_options": {
                        "name": description,
                        "description": f"SoloAPI recharge order {order_no}",
                        "redirect_url": return_url,
                    },
                    "checkout_data": {
                        "email": user_email,
                        "custom": {key: value for key, value in custom_data.items() if value},
                    },
                    "test_mode": self.test_mode,
                },
                "relationships": {
                    "store": {"data": {"type": "stores", "id": str(self.store_id)}},
                    "variant": {"data": {"type": "variants", "id": str(self.variant_id)}},
                },
            }
        }
        if not user_email:
            payload["data"]["attributes"]["checkout_data"].pop("email", None)

        data = self._post_json(CHECKOUTS_URL, headers=self._headers(), payload=payload)
        pay_url = str(((data.get("data") or {}).get("attributes") or {}).get("url") or "")
        if not pay_url:
            logger.error("Lemon Squeezy checkout response missing url: %s", data)
            raise ValueError("Lemon Squeezy checkout response missing url")
        return CheckoutResult(pay_url=pay_url)

    def verify_webhook(self, data: dict) -> bool:
        raw_body = data.get("_raw_body", b"")
        signature = str(data.get("_signature") or "")
        return isinstance(raw_body, bytes) and self.verify_signature(raw_body, signature, self.signing_secret)

    def parse_webhook(self, data: dict) -> dict:
        payload = data.get("payload") if "payload" in data else data
        if not isinstance(payload, dict):
            raise ValueError("Invalid Lemon Squeezy webhook payload")
        event_name = str(data.get("_event_name") or (payload.get("meta") or {}).get("event_name") or "")
        meta = payload.get("meta") or {}
        custom = meta.get("custom_data") or {}
        attributes = (payload.get("data") or {}).get("attributes") or {}
        order_no = str(custom.get("soloapi_order_no") or custom.get("order_no") or "")
        order_id = str(custom.get("soloapi_order_id") or custom.get("order_id") or "")
        return {
            "event_name": event_name,
            "order_id": order_id,
            "order_no": order_no,
            "trade_no": str((payload.get("data") or {}).get("id") or attributes.get("identifier") or ""),
            "amount_total": attributes.get("total"),
            "currency": str(attributes.get("currency") or "").upper(),
            "provider": "lemonsqueezy",
        }
