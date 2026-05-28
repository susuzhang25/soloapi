from __future__ import annotations

import hashlib
import hmac
import json
import logging
from decimal import Decimal

import httpx

from .base import BasePaymentProvider, CheckoutResult

logger = logging.getLogger(__name__)

WX_JSAPI_URL = "https://newapi.mbd.pub/release/wx"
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

    @staticmethod
    def _build_wx_jsapi_html(pay_params: dict, return_url: str = "") -> str:
        payload = {
            "appId": str(pay_params["appId"]),
            "timeStamp": str(pay_params["timeStamp"]),
            "nonceStr": str(pay_params["nonceStr"]),
            "package": str(pay_params["package"]),
            "signType": str(pay_params["signType"]),
            "paySign": str(pay_params["paySign"]),
        }
        payload_json = json.dumps(payload, ensure_ascii=False)
        return_url_json = json.dumps(return_url or "", ensure_ascii=False)
        return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>SoloAPI WeChat Pay</title>
  <style>
    body{{font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;background:#f8fafc;color:#0f172a}}
    main{{width:min(360px,calc(100vw - 40px));text-align:center}}
    button{{width:100%;border:0;border-radius:8px;background:#16a34a;color:white;font-size:16px;font-weight:600;padding:13px 16px}}
    p{{color:#64748b;font-size:14px;line-height:1.6}}
  </style>
</head>
<body>
  <main>
    <h1>SoloAPI Payment</h1>
    <p id="message">Preparing WeChat payment...</p>
    <button id="payBtn" type="button">Pay with WeChat</button>
  </main>
  <script>
    const payParams = {payload_json};
    const returnUrl = {return_url_json};
    const messageEl = document.getElementById('message');
    function setMessage(value) {{ messageEl.textContent = value; }}
    function goBack() {{
      if (returnUrl) window.location.href = returnUrl;
      else window.close();
    }}
    function invokePay() {{
      if (typeof WeixinJSBridge === 'undefined') {{
        setMessage('Please open this page inside WeChat, then tap the payment button.');
        return;
      }}
      WeixinJSBridge.invoke('getBrandWCPayRequest', payParams, function (res) {{
        const msg = res && res.err_msg ? res.err_msg : '';
        if (msg === 'get_brand_wcpay_request:ok') {{
          setMessage('Payment submitted. Returning...');
          goBack();
          return;
        }}
        setMessage(msg || 'Payment was not completed. You can tap the button to try again.');
      }});
    }}
    document.getElementById('payBtn').addEventListener('click', invokePay);
    if (typeof WeixinJSBridge !== 'undefined') {{
      invokePay();
    }} else if (document.addEventListener) {{
      document.addEventListener('WeixinJSBridgeReady', invokePay, false);
    }}
  </script>
</body>
</html>"""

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
                "callback_url": return_url,
            }
            params["sign"] = self.sign(params, self.app_key)
            data = self._post_json(ALIPAY_URL, params)
            body = data.get("body", "")
            if not body:
                logger.error("MBD alipay response missing body: %s", data)
                raise ValueError("MBD alipay response missing body")
            return CheckoutResult(pay_html=body)

        if not openid:
            raise ValueError("WeChat JSAPI payment requires openid")
        params = {
            "openid": openid,
            "app_id": self.app_id,
            "description": description,
            "amount_total": amount_total,
            "out_trade_no": order_no,
            "callback_url": return_url,
        }
        params["sign"] = self.sign(params, self.app_key)
        data = self._post_json(WX_JSAPI_URL, params)
        missing = [
            key for key in ("appId", "timeStamp", "nonceStr", "package", "signType", "paySign") if not data.get(key)
        ]
        if missing:
            logger.error("MBD wx jsapi response missing %s: %s", ",".join(missing), data)
            raise ValueError("MBD wx jsapi response missing payment parameters")
        return CheckoutResult(pay_html=self._build_wx_jsapi_html(data, return_url))

    def verify_webhook(self, data: dict) -> bool:
        sign_value = data.get("sign", "")
        if not sign_value:
            # MBD's charge_succeeded webhook body is unsigned in the official docs.
            # The callback endpoint authenticates these requests with the MBD IP allowlist.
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
