from __future__ import annotations

import io
import ipaddress
import json
import logging
from html import escape
from urllib.parse import urlencode

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, HttpResponseRedirect, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.billing.models import CreditRechargeOrder
from apps.payment.services import PaymentService

logger = logging.getLogger(__name__)


def _ip_matches(ip: str, allowed_ranges: list[str]) -> bool:
    if "*" in allowed_ranges:
        return True
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False

    for item in allowed_ranges:
        try:
            if "/" in item:
                if address in ipaddress.ip_network(item, strict=False):
                    return True
            elif address == ipaddress.ip_address(item):
                return True
        except ValueError:
            continue
    return False


def _client_ip(request) -> str:
    remote_addr = request.META.get("REMOTE_ADDR", "")
    trusted_proxies = getattr(settings, "MBD_WEBHOOK_TRUSTED_PROXY_IPS", [])
    forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded_for and _ip_matches(remote_addr, trusted_proxies):
        return forwarded_for.split(",", 1)[0].strip()
    return remote_addr


def _mbd_webhook_ip_allowed(request) -> bool:
    allowed_ips = getattr(settings, "MBD_WEBHOOK_ALLOWED_IPS", [])
    return _ip_matches(_client_ip(request), allowed_ips)


def _qr_svg(url: str) -> str:
    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(url)
    qr.make(fit=True)
    image = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    output = io.BytesIO()
    image.save(output)
    svg = output.getvalue().decode("utf-8")
    if svg.startswith("<?xml"):
        svg = svg.split("\n", 1)[1]
    return svg


def _safe_return_url(request) -> str:
    return_url = request.GET.get("return_url", "")
    default_return_url = PaymentService.build_public_url(request, "/user/credits")
    public_base_url = default_return_url.removesuffix("/user/credits").rstrip("/")
    if return_url and return_url.startswith(f"{public_base_url}/"):
        return return_url
    return default_return_url


def _load_checkout_order(
    order_id: str, token: str, *, require_pending: bool = True
) -> CreditRechargeOrder | HttpResponse:
    try:
        order = CreditRechargeOrder.objects.get(pk=order_id)
    except (CreditRechargeOrder.DoesNotExist, ValueError):
        return HttpResponseBadRequest("Invalid order")

    if require_pending and order.status != "pending":
        return HttpResponseBadRequest("Order is not pending")
    if not PaymentService.checkout_token_matches(order, token):
        return HttpResponseForbidden("Invalid checkout token")
    return order


def _mobile_checkout_url(request, payway: str) -> str:
    params = request.GET.copy()
    params["payway"] = payway
    params["mobile"] = "1"
    params.pop("openid", None)
    return PaymentService.build_public_url(request, f"{request.path}?{params.urlencode()}")


def _checkout_status_url(order: CreditRechargeOrder, token: str) -> str:
    return "/api/mbd/checkout-status?" + urlencode({"order_id": str(order.id), "token": token})


def _qr_payment_url(payway: str, mobile_url: str) -> str:
    if payway == "alipay":
        return "alipays://platformapi/startapp?" + urlencode({"appId": "20000067", "url": mobile_url})
    return mobile_url


def _render_qr_cashier(
    order: CreditRechargeOrder,
    *,
    payway: str,
    mobile_url: str,
    status_url: str,
    return_url: str,
) -> str:
    qr_svg = _qr_svg(_qr_payment_url(payway, mobile_url))
    method_label = "支付宝" if payway == "alipay" else "微信"
    scan_label = "请用支付宝扫码支付" if payway == "alipay" else "请用微信扫码支付"
    escaped_order_no = escape(order.order_no)
    escaped_amount = escape(f"{order.price_amount} {order.price_currency}")
    escaped_package = escape(order.package_name)
    escaped_method = escape(method_label)
    escaped_scan_label = escape(scan_label)
    escaped_mobile_url = escape(mobile_url, quote=True)
    escaped_return_url = escape(return_url, quote=True)
    status_url_json = json.dumps(status_url, ensure_ascii=False)
    return_url_json = json.dumps(return_url, ensure_ascii=False)
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>SoloAPI {escaped_method}扫码支付</title>
  <style>
    body{{font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;background:#f8fafc;color:#0f172a}}
    main{{width:min(420px,calc(100vw - 40px));background:white;border:1px solid #e2e8f0;border-radius:14px;padding:28px;box-shadow:0 20px 45px rgba(15,23,42,.08);text-align:center}}
    h1{{font-size:22px;margin:0 0 6px}}
    p{{color:#64748b;font-size:14px;line-height:1.6;margin:6px 0}}
    .qr{{display:grid;place-items:center;margin:22px auto 16px;width:260px;height:260px;border:1px solid #e2e8f0;border-radius:12px;background:white}}
    .qr svg{{width:232px;height:232px}}
    dl{{display:grid;grid-template-columns:72px 1fr;gap:8px 12px;margin:18px 0 0;text-align:left;font-size:13px}}
    dt{{color:#64748b}}
    dd{{margin:0;word-break:break-all}}
    a.button{{display:block;margin-top:18px;border-radius:8px;background:#2563eb;color:white;text-decoration:none;font-weight:600;padding:12px 14px}}
    a.link{{display:block;margin-top:12px;color:#64748b;font-size:13px}}
  </style>
</head>
<body>
  <main>
    <h1>{escaped_method}扫码支付</h1>
    <p>{escaped_scan_label}</p>
    <div class="qr">{qr_svg}</div>
    <p id="statusText">等待支付结果，支付完成后会自动返回。</p>
    <dl>
      <dt>订单号</dt><dd>{escaped_order_no}</dd>
      <dt>套餐</dt><dd>{escaped_package}</dd>
      <dt>金额</dt><dd>{escaped_amount}</dd>
    </dl>
    <a class="button" href="{escaped_mobile_url}">在本机继续支付</a>
    <a class="link" href="{escaped_return_url}">返回 SoloAPI</a>
  </main>
  <script>
    const statusUrl = {status_url_json};
    const returnUrl = {return_url_json};
    const statusText = document.getElementById('statusText');
    let redirecting = false;

    function setStatus(message) {{
      if (statusText) statusText.textContent = message;
    }}

    function returnToSoloApi() {{
      if (redirecting) return;
      redirecting = true;
      try {{
        if (window.opener && !window.opener.closed) {{
          window.opener.postMessage({{ type: 'soloapi-payment-complete' }}, '*');
        }}
      }} catch (error) {{}}
      if (returnUrl) {{
        window.location.href = returnUrl;
      }} else {{
        window.close();
      }}
    }}

    async function pollOrderStatus() {{
      if (redirecting) return;
      try {{
        const response = await fetch(statusUrl, {{ cache: 'no-store' }});
        if (!response.ok) return;
        const data = await response.json();
        if (data.status === 'granted' || data.status === 'paid') {{
          setStatus('支付成功，正在返回 SoloAPI...');
          window.setTimeout(returnToSoloApi, 800);
          return;
        }}
        if (data.status === 'cancelled' || data.status === 'expired' || data.status === 'refunded') {{
          setStatus('订单已关闭，请返回 SoloAPI 重新下单。');
          redirecting = true;
        }}
      }} catch (error) {{}}
    }}

    pollOrderStatus();
    window.setInterval(pollOrderStatus, 2000);
    document.addEventListener('visibilitychange', function () {{
      if (!document.hidden) pollOrderStatus();
    }});
  </script>
</body>
</html>"""


@csrf_exempt
@require_POST
def mbd_payment_callback(request):
    if not _mbd_webhook_ip_allowed(request):
        logger.warning("Rejected MBD webhook from unauthorized IP: %s", _client_ip(request))
        return HttpResponseForbidden("Forbidden")
    if (request.content_type or "").split(";", 1)[0].strip().lower() != "application/json":
        return JsonResponse({"status": "error", "message": "content type must be application/json"}, status=415)

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"status": "error", "message": "invalid json"}, status=400)

    if payload.get("type") != "charge_succeeded":
        return JsonResponse({"status": "ok"})

    data = payload.get("data", {})
    try:
        PaymentService.handle_webhook(data)
        return JsonResponse({"status": "ok"})
    except ValueError as exc:
        logger.warning("MBD webhook error for out_trade_no=%s: %s", data.get("out_trade_no", ""), exc)
        return JsonResponse({"status": "error", "message": str(exc)}, status=400)
    except Exception:
        logger.exception("MBD webhook processing error")
        return JsonResponse({"status": "error", "message": "server error"}, status=500)


@require_GET
def mbd_checkout(request):
    payway = request.GET.get("payway", "alipay")
    if payway not in {"wx", "alipay"}:
        return HttpResponseBadRequest("Unsupported payment method")

    loaded = _load_checkout_order(request.GET.get("order_id", ""), request.GET.get("token", ""))
    if isinstance(loaded, HttpResponse):
        return loaded
    order = loaded

    if not PaymentService.get_provider():
        return HttpResponseBadRequest("Payment not configured")

    return_url = _safe_return_url(request)
    if request.GET.get("mobile") != "1":
        mobile_url = _mobile_checkout_url(request, payway)
        status_url = _checkout_status_url(order, request.GET.get("token", ""))
        return HttpResponse(
            _render_qr_cashier(
                order,
                payway=payway,
                mobile_url=mobile_url,
                status_url=status_url,
                return_url=return_url,
            ),
            content_type="text/html; charset=utf-8",
        )

    openid = request.GET.get("openid", "")
    if payway == "wx" and not openid:
        provider = PaymentService.get_provider()
        if not provider:
            return HttpResponseBadRequest("Payment not configured")
        target_url = _mobile_checkout_url(request, payway)
        openid_url = "https://p.mbd.pub/openid?" + urlencode({"app_id": provider.app_id, "target_url": target_url})
        return HttpResponseRedirect(openid_url)

    try:
        result = PaymentService.create_checkout(
            order=order,
            payway=payway,
            return_url=return_url,
            openid=openid or None,
        )
    except ValueError as exc:
        logger.warning("MBD checkout error: %s", exc)
        return HttpResponseBadRequest(str(exc))

    if result.pay_html:
        return HttpResponse(result.pay_html, content_type="text/html; charset=utf-8")
    if result.pay_url:
        return HttpResponseRedirect(result.pay_url)
    return HttpResponseBadRequest("MBD checkout did not return payment content")


@require_GET
def mbd_checkout_status(request):
    loaded = _load_checkout_order(
        request.GET.get("order_id", ""),
        request.GET.get("token", ""),
        require_pending=False,
    )
    if isinstance(loaded, HttpResponse):
        return loaded

    order = loaded
    return JsonResponse(
        {
            "id": str(order.id),
            "order_no": order.order_no,
            "status": order.status,
            "paid": order.status in {"paid", "granted"},
        }
    )


@require_GET
def mbd_wx_checkout(request):
    order_id = request.GET.get("order_id", "")
    token = request.GET.get("token", "")
    openid = request.GET.get("openid", "")

    try:
        order = CreditRechargeOrder.objects.get(pk=order_id)
    except (CreditRechargeOrder.DoesNotExist, ValueError):
        return HttpResponseBadRequest("Invalid order")

    if order.status != "pending":
        return HttpResponseBadRequest("Order is not pending")
    if not PaymentService.checkout_token_matches(order, token):
        return HttpResponseForbidden("Invalid checkout token")

    provider = PaymentService.get_provider()
    if not provider:
        return HttpResponseBadRequest("Payment not configured")

    return_url = _safe_return_url(request)
    if not openid:
        params = request.GET.copy()
        params.pop("openid", None)
        target_path = request.path
        query_string = params.urlencode()
        if query_string:
            target_path = f"{target_path}?{query_string}"
        target_url = PaymentService.build_public_url(request, target_path)
        openid_url = "https://p.mbd.pub/openid?" + urlencode({"app_id": provider.app_id, "target_url": target_url})
        return HttpResponseRedirect(openid_url)

    try:
        result = PaymentService.create_checkout(order=order, payway="wx", return_url=return_url, openid=openid)
    except ValueError as exc:
        logger.warning("MBD wx checkout error: %s", exc)
        return HttpResponseBadRequest(str(exc))

    if not result.pay_html:
        return HttpResponseBadRequest("MBD wx checkout did not return payment html")
    return HttpResponse(result.pay_html, content_type="text/html; charset=utf-8")
