from __future__ import annotations

import io
import ipaddress
import json
import logging
from html import escape
from urllib.parse import urlencode

# 临时mock qrcode模块（缺少依赖）
try:
    import qrcode
    import qrcode.image.svg
    QRCODE_AVAILABLE = True
except ImportError:
    QRCODE_AVAILABLE = False
    logger = logging.getLogger(__name__)
    logger.warning("qrcode module not available, QR code generation will be disabled")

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
        # Only honor proxy headers from explicitly trusted proxy hops.
        return forwarded_for.split(",", 1)[0].strip()
    return remote_addr


def _mbd_webhook_ip_allowed(request) -> bool:
    allowed_ips = getattr(settings, "MBD_WEBHOOK_ALLOWED_IPS", [])
    return _ip_matches(_client_ip(request), allowed_ips)


def _qr_svg(url: str) -> str:
    if not QRCODE_AVAILABLE:
        return f'<svg><text x="10" y="20">QR Code: {url[:50]}</text></svg>'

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


QR_EXPIRES_SECONDS = 60


def _mobile_checkout_url(
    request, payway: str, *, refresh_nonce: str = "", checkout_path: str = "/api/mbd/checkout"
) -> str:
    params = request.GET.copy()
    params["payway"] = payway
    params["mobile"] = "1"
    params.pop("openid", None)
    params.pop("refresh", None)
    if refresh_nonce:
        params["qr_refresh"] = refresh_nonce
    else:
        params.pop("qr_refresh", None)
    return PaymentService.build_public_url(request, f"{checkout_path}?{params.urlencode()}")


def _checkout_status_url(order: CreditRechargeOrder, token: str) -> str:
    return "/api/mbd/checkout-status?" + urlencode({"order_id": str(order.id), "token": token})


def _checkout_qr_url(order: CreditRechargeOrder, token: str, return_url: str) -> str:
    return "/api/mbd/checkout-qr?" + urlencode(
        {
            "order_id": str(order.id),
            "token": token,
            "return_url": return_url,
        }
    )


def _qr_payment_url(payway: str, mobile_url: str) -> str:
    if payway == "alipay":
        return "alipays://platformapi/startapp?" + urlencode({"appId": "20000067", "url": mobile_url})
    return mobile_url


def _wx_openid_url(target_url: str) -> str:
    provider = PaymentService.get_provider()
    app_id = provider.app_id if provider else ""
    return "https://p.mbd.pub/openid?" + urlencode({"app_id": app_id, "target_url": target_url})


def _cashier_qr_payload(request, *, payway: str, refresh_nonce: str = "") -> dict:
    mobile_url = _mobile_checkout_url(request, payway, refresh_nonce=refresh_nonce)
    open_url = _wx_openid_url(mobile_url) if payway == "wx" else mobile_url
    return {
        "payway": payway,
        "mobile_url": open_url,
        "target_url": mobile_url,
        "qr_svg": _qr_svg(_qr_payment_url(payway, open_url)),
        "expires_in": QR_EXPIRES_SECONDS,
    }


def _render_qr_cashier(
    order: CreditRechargeOrder,
    *,
    payway: str,
    qr_payload: dict,
    qr_endpoint: str,
    status_url: str,
    return_url: str,
) -> str:
    escaped_order_no = escape(order.order_no)
    escaped_amount = escape(f"{order.price_amount} {order.price_currency}")
    escaped_package = escape(order.package_name)
    escaped_return_url = escape(return_url, quote=True)
    initial_qr_json = json.dumps(qr_payload, ensure_ascii=False)
    config_json = json.dumps(
        {
            "initialPayway": payway,
            "initialQr": qr_payload,
            "qrEndpoint": qr_endpoint,
            "statusUrl": status_url,
            "returnUrl": return_url,
            "payways": {
                "alipay": {
                    "label": "支付宝",
                    "mark": "支",
                    "title": "支付宝扫码支付",
                    "instruction": "请使用支付宝扫一扫，确认金额后完成支付。",
                    "accent": "#1677ff",
                    "soft": "#e8f2ff",
                },
                "wx": {
                    "label": "微信支付",
                    "mark": "微",
                    "title": "微信扫码支付",
                    "instruction": "请使用微信扫一扫，确认金额后完成支付。",
                    "accent": "#07c160",
                    "soft": "#e9f8ef",
                },
            },
        },
        ensure_ascii=False,
    )
    status_url_json = json.dumps(status_url, ensure_ascii=False)
    return_url_json = json.dumps(return_url, ensure_ascii=False)
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>SoloAPI 收银台</title>
  <style>
    :root{{--accent:#1677ff;--soft:#e8f2ff}}
    *{{box-sizing:border-box}}
    body{{margin:0;min-height:100vh;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:#eef2f7;color:#0f172a}}
    body::before{{content:"";position:fixed;inset:0;background:linear-gradient(135deg,#f8fafc 0%,#eef6ff 44%,#edf8f2 100%);z-index:-1}}
    .shell{{min-height:100vh;display:grid;place-items:center;padding:32px 18px}}
    .cashier{{width:min(920px,100%);display:grid;grid-template-columns:320px 1fr;background:#fff;border:1px solid #dbe3ee;border-radius:18px;box-shadow:0 24px 70px rgba(15,23,42,.16);overflow:hidden}}
    .summary{{background:#111827;color:#fff;padding:32px 28px;display:flex;flex-direction:column;justify-content:space-between;gap:28px}}
    .brand{{font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:#cbd5e1}}
    .summary h1{{font-size:26px;line-height:1.15;margin:12px 0 8px;letter-spacing:0}}
    .summary p{{margin:0;color:#cbd5e1;font-size:14px;line-height:1.7}}
    .amount{{margin-top:28px}}
    .amount .label{{font-size:13px;color:#94a3b8}}
    .amount .value{{margin-top:8px;font-size:34px;font-weight:750;letter-spacing:0}}
    .detail{{display:grid;gap:12px;margin:0}}
    .detail div{{min-width:0}}
    .detail dt{{font-size:12px;color:#94a3b8;margin-bottom:4px}}
    .detail dd{{margin:0;font-size:14px;line-height:1.45;word-break:break-all;color:#e5e7eb}}
    .panel{{padding:28px;display:grid;gap:18px}}
    .panel-head{{display:flex;align-items:flex-start;justify-content:space-between;gap:16px}}
    .panel-head h2{{font-size:22px;line-height:1.2;margin:0 0 8px;letter-spacing:0}}
    .panel-head p{{margin:0;color:#64748b;font-size:14px;line-height:1.6}}
    .secure{{display:inline-flex;align-items:center;gap:8px;white-space:nowrap;border:1px solid #dbe3ee;border-radius:999px;padding:8px 12px;color:#475569;font-size:13px;background:#f8fafc}}
    .secure::before{{content:"";width:8px;height:8px;border-radius:50%;background:#22c55e;box-shadow:0 0 0 4px rgba(34,197,94,.14)}}
    .tabs{{display:grid;grid-template-columns:1fr 1fr;gap:10px;padding:6px;border:1px solid #dbe3ee;border-radius:14px;background:#f8fafc}}
    .tab{{appearance:none;border:0;border-radius:10px;background:transparent;color:#475569;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:9px;font-size:15px;font-weight:700;padding:12px 14px;transition:background .18s,color .18s,box-shadow .18s}}
    .tab-mark{{display:grid;place-items:center;width:24px;height:24px;border-radius:7px;background:#e2e8f0;color:#334155;font-size:13px}}
    .tab[aria-selected="true"]{{background:#fff;color:#0f172a;box-shadow:0 8px 24px rgba(15,23,42,.08)}}
    .tab[aria-selected="true"] .tab-mark{{background:var(--soft);color:var(--accent)}}
    .pay-area{{display:grid;grid-template-columns:300px 1fr;gap:24px;align-items:center}}
    .qr-wrap{{position:relative;display:grid;place-items:center;width:300px;height:300px;border-radius:18px;background:linear-gradient(180deg,#ffffff,#f8fafc);border:1px solid #dbe3ee;box-shadow:inset 0 0 0 8px #fff}}
    .qr{{display:grid;place-items:center;width:244px;height:244px;background:#fff;transition:opacity .15s,filter .15s}}
    .qr.is-loading{{opacity:.42;filter:blur(1px)}}
    .qr svg{{width:244px;height:244px;display:block}}
    .expired{{position:absolute;inset:18px;border-radius:16px;background:rgba(248,250,252,.92);display:grid;place-items:center;text-align:center;padding:24px;color:#334155;font-weight:700;line-height:1.6;backdrop-filter:blur(4px)}}
    [hidden]{{display:none!important}}
    .pay-copy{{min-width:0}}
    .pay-copy h3{{font-size:20px;margin:0 0 8px;letter-spacing:0}}
    .pay-copy p{{margin:0;color:#64748b;font-size:14px;line-height:1.7}}
    .countdown{{display:inline-flex;margin-top:16px;border-radius:999px;background:var(--soft);color:var(--accent);font-size:13px;font-weight:750;padding:8px 12px}}
    .actions{{display:flex;flex-wrap:wrap;gap:10px;margin-top:18px}}
    .button{{border:0;border-radius:10px;background:var(--accent);color:#fff;text-decoration:none;font-weight:750;padding:12px 16px;font-size:14px;cursor:pointer;box-shadow:0 12px 24px color-mix(in srgb,var(--accent) 24%,transparent)}}
    button.button.secondary{{background:#fff;color:#0f172a;border:1px solid #dbe3ee;box-shadow:none}}
    .button:disabled{{opacity:.6;cursor:not-allowed}}
    .notice{{border:1px solid #fde68a;background:#fffbeb;color:#854d0e;border-radius:12px;padding:12px 14px;font-size:13px;line-height:1.6}}
    .status{{color:#475569;font-size:13px;line-height:1.6;margin:0}}
    .return{{color:#64748b;text-decoration:none;font-size:13px;display:inline-flex;width:max-content}}
    @media (max-width:760px){{
      .shell{{padding:18px 12px}}
      .cashier{{grid-template-columns:1fr;border-radius:14px}}
      .summary{{padding:24px}}
      .panel{{padding:22px}}
      .panel-head{{display:grid}}
      .pay-area{{grid-template-columns:1fr;justify-items:center;text-align:center}}
      .qr-wrap{{width:min(300px,100%);height:auto;aspect-ratio:1}}
      .actions{{justify-content:center}}
    }}
  </style>
</head>
<body>
  <div class="shell">
    <main class="cashier">
      <section class="summary">
        <div>
          <div class="brand">SoloAPI Checkout</div>
          <h1>确认订单并扫码支付</h1>
          <p>支付完成后页面会自动同步状态并返回 SoloAPI。</p>
          <div class="amount">
            <div class="label">应付金额</div>
            <div class="value">{escaped_amount}</div>
          </div>
        </div>
        <dl class="detail">
          <div><dt>套餐</dt><dd>{escaped_package}</dd></div>
          <div><dt>订单号</dt><dd>{escaped_order_no}</dd></div>
        </dl>
      </section>
      <section class="panel">
        <div class="panel-head">
          <div>
            <h2>选择支付方式</h2>
            <p>切换方式会重新生成二维码。二维码 1 分钟后过期，过期后请手动刷新。</p>
          </div>
          <div class="secure">安全收银台</div>
        </div>
        <div class="tabs" role="tablist" aria-label="支付方式">
          <button class="tab" type="button" role="tab" data-payway="alipay" aria-selected="false"><span class="tab-mark">支</span>支付宝</button>
          <button class="tab" type="button" role="tab" data-payway="wx" aria-selected="false"><span class="tab-mark">微</span>微信支付</button>
        </div>
        <div class="pay-area">
          <div class="qr-wrap">
            <div id="qrFrame" class="qr" aria-live="polite">{qr_payload["qr_svg"]}</div>
            <div id="expiredOverlay" class="expired" hidden>二维码已过期<br>请点击刷新二维码</div>
          </div>
          <div class="pay-copy">
            <h3 id="methodTitle">扫码支付</h3>
            <p id="methodInstruction">请使用手机扫码完成支付。</p>
            <span id="countdownText" class="countdown">二维码 60s 后过期</span>
            <div class="actions">
              <button id="refreshBtn" class="button secondary" type="button">刷新二维码</button>
              <a id="mobileLink" class="button" href="{escape(qr_payload["mobile_url"], quote=True)}">在当前设备打开支付</a>
            </div>
          </div>
        </div>
        <div class="notice">如果支付宝或微信提示将跳转第三方页面，请点击继续。</div>
        <p id="statusText" class="status">等待支付结果，支付完成后会自动返回 SoloAPI。</p>
        <a class="return" href="{escaped_return_url}">返回 SoloAPI</a>
      </section>
    </main>
  </div>
  <script>
    const checkoutConfig = {config_json};
    const initialQr = {initial_qr_json};
    const statusUrl = {status_url_json};
    const returnUrl = {return_url_json};
    const statusText = document.getElementById('statusText');
    const qrFrame = document.getElementById('qrFrame');
    const expiredOverlay = document.getElementById('expiredOverlay');
    const countdownText = document.getElementById('countdownText');
    const refreshBtn = document.getElementById('refreshBtn');
    const mobileLink = document.getElementById('mobileLink');
    const methodTitle = document.getElementById('methodTitle');
    const methodInstruction = document.getElementById('methodInstruction');
    const tabButtons = Array.from(document.querySelectorAll('[data-payway]'));
    let redirecting = false;
    let activePayway = checkoutConfig.initialPayway;
    let expiresAt = 0;

    function setStatus(message) {{
      if (statusText) statusText.textContent = message;
    }}

    function setActiveTab(payway) {{
      activePayway = payway;
      const meta = checkoutConfig.payways[payway];
      document.documentElement.style.setProperty('--accent', meta.accent);
      document.documentElement.style.setProperty('--soft', meta.soft);
      methodTitle.textContent = meta.title;
      methodInstruction.textContent = meta.instruction;
      tabButtons.forEach(function (button) {{
        button.setAttribute('aria-selected', button.dataset.payway === payway ? 'true' : 'false');
      }});
    }}

    function tickCountdown() {{
      const remaining = Math.max(0, Math.ceil((expiresAt - Date.now()) / 1000));
      if (remaining > 0) {{
        countdownText.textContent = '二维码 ' + remaining + 's 后过期';
        expiredOverlay.hidden = true;
        return;
      }}
      countdownText.textContent = '二维码已过期';
      expiredOverlay.hidden = false;
    }}

    function renderQr(payload) {{
      setActiveTab(payload.payway);
      qrFrame.innerHTML = payload.qr_svg;
      mobileLink.href = payload.mobile_url;
      expiresAt = Date.now() + Number(payload.expires_in || 60) * 1000;
      qrFrame.classList.remove('is-loading');
      refreshBtn.disabled = false;
      setStatus('等待支付结果，支付完成后会自动返回 SoloAPI。');
      tickCountdown();
    }}

    async function loadQr(payway) {{
      qrFrame.classList.add('is-loading');
      refreshBtn.disabled = true;
      try {{
        const url = new URL(checkoutConfig.qrEndpoint, window.location.origin);
        url.searchParams.set('payway', payway);
        url.searchParams.set('refresh', Date.now().toString());
        const response = await fetch(url.toString(), {{ cache: 'no-store' }});
        if (!response.ok) throw new Error('qr request failed');
        renderQr(await response.json());
      }} catch (error) {{
        qrFrame.classList.remove('is-loading');
        refreshBtn.disabled = false;
        setStatus('二维码刷新失败，请稍后重试。');
      }}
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

    tabButtons.forEach(function (button) {{
      button.addEventListener('click', function () {{
        loadQr(button.dataset.payway);
      }});
    }});
    refreshBtn.addEventListener('click', function () {{
      loadQr(activePayway);
    }});
    renderQr(initialQr);
    pollOrderStatus();
    window.setInterval(tickCountdown, 1000);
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


@csrf_exempt
@require_POST
def lemonsqueezy_payment_callback(request):
    if (request.content_type or "").split(";", 1)[0].strip().lower() != "application/json":
        return JsonResponse({"status": "error", "message": "content type must be application/json"}, status=415)

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"status": "error", "message": "invalid json"}, status=400)

    try:
        PaymentService.handle_lemonsqueezy_webhook(
            payload=payload,
            raw_body=request.body,
            signature=request.META.get("HTTP_X_SIGNATURE", ""),
            event_name=request.META.get("HTTP_X_EVENT_NAME", ""),
        )
        return JsonResponse({"status": "ok"})
    except ValueError as exc:
        logger.warning("Lemon Squeezy webhook error: %s", exc)
        return JsonResponse({"status": "error", "message": str(exc)}, status=400)
    except Exception:
        logger.exception("Lemon Squeezy webhook processing error")
        return JsonResponse({"status": "error", "message": "server error"}, status=500)


@csrf_exempt
@require_POST
def stripe_payment_callback(request):
    if (request.content_type or "").split(";", 1)[0].strip().lower() != "application/json":
        return JsonResponse({"status": "error", "message": "content type must be application/json"}, status=415)
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"status": "error", "message": "invalid json"}, status=400)
    try:
        PaymentService.handle_stripe_webhook(
            payload=payload,
            raw_body=request.body,
            signature=request.META.get("HTTP_STRIPE_SIGNATURE", ""),
        )
        return JsonResponse({"status": "ok"})
    except ValueError as exc:
        logger.warning("Stripe webhook error: %s", exc)
        return JsonResponse({"status": "error", "message": str(exc)}, status=400)
    except Exception:
        logger.exception("Stripe webhook processing error")
        return JsonResponse({"status": "error", "message": "server error"}, status=500)


@csrf_exempt
@require_POST
def alipay_payment_callback(request):
    payload = {key: value for key, value in request.POST.items()}
    if not payload:
        return JsonResponse({"status": "error", "message": "missing form payload"}, status=400)
    try:
        PaymentService.handle_alipay_webhook(payload)
        return HttpResponse("success", content_type="text/plain; charset=utf-8")
    except ValueError as exc:
        logger.warning("Alipay webhook error: %s", exc)
        return HttpResponse("fail", status=400, content_type="text/plain; charset=utf-8")
    except Exception:
        logger.exception("Alipay webhook processing error")
        return HttpResponse("fail", status=500, content_type="text/plain; charset=utf-8")


@csrf_exempt
@require_POST
def wechat_pay_payment_callback(request):
    if (request.content_type or "").split(";", 1)[0].strip().lower() != "application/json":
        return JsonResponse({"code": "FAIL", "message": "content type must be application/json"}, status=415)
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"code": "FAIL", "message": "invalid json"}, status=400)
    try:
        PaymentService.handle_wechat_pay_webhook(
            payload=payload,
            raw_body=request.body,
            signature=request.META.get("HTTP_WECHATPAY_SIGNATURE", ""),
            timestamp=request.META.get("HTTP_WECHATPAY_TIMESTAMP", ""),
            nonce=request.META.get("HTTP_WECHATPAY_NONCE", ""),
        )
        return JsonResponse({"code": "SUCCESS", "message": "success"})
    except ValueError as exc:
        logger.warning("WeChat Pay webhook error: %s", exc)
        return JsonResponse({"code": "FAIL", "message": str(exc)}, status=400)
    except Exception:
        logger.exception("WeChat Pay webhook processing error")
        return JsonResponse({"code": "FAIL", "message": "server error"}, status=500)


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
        token = request.GET.get("token", "")
        status_url = _checkout_status_url(order, request.GET.get("token", ""))
        return HttpResponse(
            _render_qr_cashier(
                order,
                payway=payway,
                qr_payload=_cashier_qr_payload(request, payway=payway),
                qr_endpoint=_checkout_qr_url(order, token, return_url),
                status_url=status_url,
                return_url=return_url,
            ),
            content_type="text/html; charset=utf-8",
        )

    openid = request.GET.get("openid", "")
    if payway == "wx" and not openid:
        target_url = _mobile_checkout_url(request, payway)
        return HttpResponseRedirect(_wx_openid_url(target_url))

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
def mbd_checkout_qr(request):
    payway = request.GET.get("payway", "alipay")
    if payway not in {"wx", "alipay"}:
        return HttpResponseBadRequest("Unsupported payment method")

    loaded = _load_checkout_order(request.GET.get("order_id", ""), request.GET.get("token", ""))
    if isinstance(loaded, HttpResponse):
        return loaded

    if not PaymentService.get_provider():
        return HttpResponseBadRequest("Payment not configured")

    _safe_return_url(request)
    return JsonResponse(
        _cashier_qr_payload(
            request,
            payway=payway,
            refresh_nonce=request.GET.get("refresh", ""),
        )
    )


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
