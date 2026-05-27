from __future__ import annotations

import json
import logging

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.payment.services import PaymentService

logger = logging.getLogger(__name__)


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
