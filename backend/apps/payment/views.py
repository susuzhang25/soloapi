from __future__ import annotations

import json
import logging
from urllib.parse import urlencode

from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, HttpResponseRedirect, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.billing.models import CreditRechargeOrder
from apps.payment.services import PaymentService

logger = logging.getLogger(__name__)


def _safe_return_url(request) -> str:
    return_url = request.GET.get("return_url", "")
    default_return_url = PaymentService.build_public_url(request, "/user/credits")
    public_base_url = default_return_url.removesuffix("/user/credits").rstrip("/")
    if return_url and return_url.startswith(f"{public_base_url}/"):
        return return_url
    return default_return_url


@csrf_exempt
@require_POST
def mbd_payment_callback(request):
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
        logger.warning("MBD webhook error: %s", exc)
        return JsonResponse({"status": "error", "message": str(exc)}, status=400)
    except Exception:
        logger.exception("MBD webhook processing error")
        return JsonResponse({"status": "error", "message": "server error"}, status=500)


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
