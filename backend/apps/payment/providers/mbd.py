from __future__ import annotations

import hashlib
import hmac
import logging
from decimal import Decimal

import httpx

from .base import BasePaymentProvider, CheckoutResult

logger = logging.getLogger(__name__)

WX_PREPAY_URL = "https://newapi.mbd.pub/release/wx/prepay"
ALIPAY_URL = "https://newapi.mbd.pub/release/alipay/pay"


class MbdPayProvider(BasePaymentProvider):
    def __init__(self, app_id: str, app_key: str):
        self.app_id = app_id
        self.app_key = app_key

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
    def sign(params: dict, app_key: str) -> str:
        """Sort params by ASCII key, join as key=value, append &key=app_key, MD5."""
        filtered = {k: v for k, v in params.items() if v is not None and v != ""}
        sorted_keys = sorted(filtered.keys())
        raw = "&".join(f"{k}={filtered[k]}" for k in sorted_keys)
        raw += f"&key={app_key}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _post_json(url: str, params: dict) -> dict:
        try:
            resp = httpx.post(url, json=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise ValueError("MBD payment request failed") from exc
        except ValueError as exc:
            raise ValueError("MBD payment response is not valid JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("MBD payment response is not an object")
        if data.get("error"):
            raise ValueError(f"MBD payment error: {data['error']}")
        code = str(data.get("code") or "").strip()
        if code and code not in {"0", "SUCCESS", "OK"}:
            message = str(data.get("message") or data.get("msg") or code)
            raise ValueError(f"MBD payment error: {message}")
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
    ) -> CheckoutResult:
        if payway not in {"wx", "alipay"}:
            raise ValueError("Unsupported payment method")

        amount_total = self.amount_to_cents(amount)

        if payway == "alipay":
            params: dict[str, object] = {
                "app_id": self.app_id,
                "description": description,
                "amount_total": amount_total,
                "out_trade_no": order_no,
                "url": return_url,
            }
            params["sign"] = self.sign(params, self.app_key)
            data = self._post_json(ALIPAY_URL, params)
            body = data.get("body", "")
            if not body:
                logger.error("MBD alipay response missing body: %s", data)
                raise ValueError("MBD alipay response missing body")
            return CheckoutResult(pay_html=body)

        # Default: WeChat H5
        params = {
            "channel": "h5",
            "app_id": self.app_id,
            "description": description,
            "amount_total": amount_total,
            "out_trade_no": order_no,
        }
        params["sign"] = self.sign(params, self.app_key)
        data = self._post_json(WX_PREPAY_URL, params)
        h5_url = data.get("h5_url", "")
        if not h5_url:
            logger.error("MBD wx prepay missing h5_url: %s", data)
            raise ValueError("MBD wx prepay response missing h5_url")
        return CheckoutResult(pay_url=h5_url)

    def verify_webhook(self, data: dict) -> bool:
        sign_value = data.get("sign", "")
        if not sign_value:
            return True
        params = {k: v for k, v in data.items() if k != "sign"}
        expected = self.sign(params, self.app_key)
        return hmac.compare_digest(expected, str(sign_value))

    def parse_webhook(self, data: dict) -> dict:
        payway_raw = data.get("payway", "")
        payway = "wx" if str(payway_raw) == "1" else "alipay"
        return {
            "order_no": data.get("out_trade_no", ""),
            "trade_no": data.get("charge_id", ""),
            "amount_total": data.get("amount"),
            "payway": payway,
            "provider": "mbd",
        }
