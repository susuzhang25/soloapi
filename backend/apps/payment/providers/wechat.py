from __future__ import annotations

import base64
import json
import time
from decimal import Decimal
from html import escape
from typing import Any

import httpx
import qrcode
import qrcode.image.svg
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .base import BasePaymentProvider, CheckoutResult

NATIVE_TRANSACTIONS_URL = "https://api.mch.weixin.qq.com/v3/pay/transactions/native"


class WechatPayProvider(BasePaymentProvider):
    def __init__(
        self,
        *,
        app_id: str,
        mch_id: str,
        api_v3_key: str,
        cert_serial_no: str,
        private_key: str,
        platform_public_key: str = "",
        platform_public_key_id: str = "",
    ):
        self.app_id = app_id
        self.mch_id = mch_id
        self.api_v3_key = api_v3_key
        self.cert_serial_no = cert_serial_no
        self.private_key = private_key
        self.platform_public_key = platform_public_key
        self.platform_public_key_id = platform_public_key_id

    @staticmethod
    def amount_to_cents(amount: str | Decimal) -> int:
        cents = Decimal(str(amount)) * Decimal("100")
        if cents != cents.to_integral_value():
            raise ValueError("Payment amount must be in whole cents")
        value = int(cents)
        if value <= 0:
            raise ValueError("Payment amount must be greater than zero")
        return value

    @staticmethod
    def _pem(value: str, marker: str) -> str:
        text = (value or "").strip()
        if not text:
            return ""
        if "-----BEGIN" in text:
            return text
        lines = "\n".join(text[i : i + 64] for i in range(0, len(text), 64))
        return f"-----BEGIN {marker}-----\n{lines}\n-----END {marker}-----"

    @staticmethod
    def _qr_svg(url: str) -> str:
        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(url)
        qr.make(fit=True)
        image = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
        output = __import__("io").BytesIO()
        image.save(output)
        svg = output.getvalue().decode("utf-8")
        if svg.startswith("<?xml"):
            svg = svg.split("\n", 1)[1]
        return svg

    def _sign(self, message: str) -> str:
        private_key = serialization.load_pem_private_key(
            self._pem(self.private_key, "PRIVATE KEY").encode("utf-8"),
            password=None,
        )
        signature = private_key.sign(message.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
        return base64.b64encode(signature).decode("ascii")

    def _authorization(self, method: str, url_path: str, body: str) -> str:
        timestamp = str(int(time.time()))
        nonce = base64.urlsafe_b64encode(__import__("os").urandom(16)).decode("ascii").rstrip("=")
        message = f"{method}\n{url_path}\n{timestamp}\n{nonce}\n{body}\n"
        signature = self._sign(message)
        return (
            'WECHATPAY2-SHA256-RSA2048 '
            f'mchid="{self.mch_id}",nonce_str="{nonce}",signature="{signature}",'
            f'timestamp="{timestamp}",serial_no="{self.cert_serial_no}"'
        )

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
        if payway != "wx":
            raise ValueError("Unsupported payment method")
        payload = {
            "appid": self.app_id,
            "mchid": self.mch_id,
            "description": description[:127],
            "out_trade_no": order_no,
            "notify_url": notify_url,
            "amount": {"total": self.amount_to_cents(amount), "currency": currency or "CNY"},
        }
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": self._authorization("POST", "/v3/pay/transactions/native", body),
        }
        try:
            response = httpx.post(NATIVE_TRANSACTIONS_URL, content=body.encode("utf-8"), headers=headers, timeout=15)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            raise ValueError("WeChat Pay request failed") from exc
        except ValueError as exc:
            raise ValueError("WeChat Pay response is not valid JSON") from exc
        code_url = str(data.get("code_url") or "")
        if not code_url:
            raise ValueError("WeChat Pay response missing code_url")
        qr_svg = self._qr_svg(code_url)
        return_url_js = json.dumps(return_url or "", ensure_ascii=False)
        return CheckoutResult(
            pay_html=f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>SoloAPI WeChat Pay</title>
<style>body{{font-family:system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;background:#f8fafc;color:#0f172a}}main{{width:min(360px,calc(100vw - 40px));text-align:center}}.qr{{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:18px}}svg{{width:260px;height:260px}}p{{color:#64748b;line-height:1.6}}</style>
</head><body><main><h1>SoloAPI WeChat Pay</h1><div class="qr">{qr_svg}</div><p>Use WeChat to scan and pay {escape(str(amount))} {escape(currency)}.</p><p>After payment completes, this window can be closed.</p><script>const returnUrl={return_url_js};</script></main></body></html>"""
        )

    def verify_webhook(self, data: dict) -> bool:
        if not self.platform_public_key:
            return False
        raw_body = data.get("_raw_body", b"")
        timestamp = str(data.get("_timestamp") or "")
        nonce = str(data.get("_nonce") or "")
        signature = str(data.get("_signature") or "")
        if not isinstance(raw_body, bytes) or not timestamp or not nonce or not signature:
            return False
        public_key = serialization.load_pem_public_key(
            self._pem(self.platform_public_key, "PUBLIC KEY").encode("utf-8")
        )
        try:
            public_key.verify(
                base64.b64decode(signature),
                f"{timestamp}\n{nonce}\n{raw_body.decode('utf-8')}\n".encode(),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            return True
        except Exception:
            return False

    def parse_webhook(self, data: dict) -> dict:
        payload = data.get("payload") if "payload" in data else data
        resource: dict[str, Any] = payload.get("resource") or {}
        associated_data = str(resource.get("associated_data") or "").encode("utf-8")
        nonce = str(resource.get("nonce") or "").encode("utf-8")
        ciphertext = base64.b64decode(str(resource.get("ciphertext") or ""))
        decrypted = AESGCM(self.api_v3_key.encode("utf-8")).decrypt(nonce, ciphertext, associated_data)
        transaction = json.loads(decrypted.decode("utf-8"))
        amount = transaction.get("amount") or {}
        return {
            "event_name": str(payload.get("event_type") or ""),
            "order_no": str(transaction.get("out_trade_no") or ""),
            "trade_no": str(transaction.get("transaction_id") or ""),
            "amount_total": amount.get("total"),
            "currency": str(amount.get("currency") or "CNY").upper(),
            "provider": "wechat_pay",
        }
