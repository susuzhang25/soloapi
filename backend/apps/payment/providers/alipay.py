from __future__ import annotations

import base64
import json
from decimal import Decimal
from html import escape

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from .base import BasePaymentProvider, CheckoutResult

DEFAULT_GATEWAY_URL = "https://openapi.alipay.com/gateway.do"


class AlipayProvider(BasePaymentProvider):
    def __init__(self, *, app_id: str, private_key: str, alipay_public_key: str, gateway_url: str = ""):
        self.app_id = app_id
        self.private_key = private_key
        self.alipay_public_key = alipay_public_key
        self.gateway_url = gateway_url or DEFAULT_GATEWAY_URL

    @staticmethod
    def amount_to_decimal(amount: str | Decimal) -> Decimal:
        value = Decimal(str(amount)).quantize(Decimal("0.01"))
        if value <= 0:
            raise ValueError("Payment amount must be greater than zero")
        return value

    @classmethod
    def amount_to_cents(cls, amount: str | Decimal) -> int:
        return int(cls.amount_to_decimal(amount) * Decimal("100"))

    @staticmethod
    def _pem(value: str, marker: str) -> str:
        text = (value or "").strip()
        if not text:
            return ""
        if "-----BEGIN" in text:
            return text
        lines = "\n".join(text[i : i + 64] for i in range(0, len(text), 64))
        return f"-----BEGIN {marker}-----\n{lines}\n-----END {marker}-----"

    def sign(self, params: dict[str, str]) -> str:
        private_key = serialization.load_pem_private_key(
            self._pem(self.private_key, "PRIVATE KEY").encode("utf-8"),
            password=None,
        )
        raw = self.signing_content(params).encode("utf-8")
        signature = private_key.sign(raw, padding.PKCS1v15(), hashes.SHA256())
        return base64.b64encode(signature).decode("ascii")

    @staticmethod
    def signing_content(params: dict[str, str]) -> str:
        filtered = {key: value for key, value in params.items() if key != "sign" and value not in {"", None}}
        return "&".join(f"{key}={filtered[key]}" for key in sorted(filtered.keys()))

    def verify_webhook(self, data: dict) -> bool:
        sign = str(data.get("sign") or "")
        if not sign:
            return False
        public_key = serialization.load_pem_public_key(
            self._pem(self.alipay_public_key, "PUBLIC KEY").encode("utf-8")
        )
        try:
            public_key.verify(
                base64.b64decode(sign),
                self.signing_content({key: str(value) for key, value in data.items()}).encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            return True
        except Exception:
            return False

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
        notify_url: str = "",
    ) -> CheckoutResult:
        if payway != "alipay":
            raise ValueError("Unsupported payment method")
        biz_content = {
            "out_trade_no": order_no,
            "total_amount": str(self.amount_to_decimal(amount)),
            "subject": description,
            "product_code": "FAST_INSTANT_TRADE_PAY",
        }
        params = {
            "app_id": self.app_id,
            "method": "alipay.trade.page.pay",
            "charset": "utf-8",
            "sign_type": "RSA2",
            "timestamp": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "version": "1.0",
            "biz_content": json.dumps(biz_content, ensure_ascii=False, separators=(",", ":")),
        }
        if return_url:
            params["return_url"] = return_url
        if notify_url:
            params["notify_url"] = notify_url
        params["sign"] = self.sign(params)
        inputs = "\n".join(
            f'<input type="hidden" name="{escape(key, quote=True)}" value="{escape(str(value), quote=True)}">'
            for key, value in params.items()
        )
        return CheckoutResult(
            pay_html=f"""<!doctype html>
<html><head><meta charset="utf-8"><title>SoloAPI Alipay</title></head>
<body>
<form id="alipayForm" method="post" action="{self.gateway_url}">{inputs}</form>
<script>document.getElementById('alipayForm').submit()</script>
</body></html>"""
        )

    def parse_webhook(self, data: dict) -> dict:
        status = str(data.get("trade_status") or "")
        return {
            "event_name": status,
            "order_no": str(data.get("out_trade_no") or ""),
            "trade_no": str(data.get("trade_no") or ""),
            "amount_total": int(self.amount_to_decimal(str(data.get("total_amount") or "0")) * Decimal("100")),
            "currency": "CNY",
            "provider": "alipay",
        }
