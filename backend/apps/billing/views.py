from __future__ import annotations

import json
import logging

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.billing.paddle import PaddleBillingService
from apps.payment.models import PaymentSettings

logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def paddle_webhook(request):
    if (request.content_type or "").split(";", 1)[0].strip().lower() != "application/json":
        return JsonResponse({"status": "error", "message": "content type must be application/json"}, status=415)
    settings = PaymentSettings.load()
    if not (settings.paddle_enabled and settings.paddle_webhook_secret):
        return JsonResponse({"status": "error", "message": "Paddle webhook is not configured"}, status=400)
    signature = request.META.get("HTTP_PADDLE_SIGNATURE", "")
    if not PaddleBillingService.verify_signature(
        raw_body=request.body,
        signature_header=signature,
        webhook_secret=settings.paddle_webhook_secret,
    ):
        return JsonResponse({"status": "error", "message": "invalid signature"}, status=400)
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"status": "error", "message": "invalid json"}, status=400)
    try:
        event = PaddleBillingService.process_webhook(payload=payload)
    except ValueError as exc:
        logger.warning("Paddle webhook rejected: %s", exc)
        return JsonResponse({"status": "error", "message": "webhook validation failed"}, status=400)
    except Exception:
        logger.exception("Paddle webhook processing error")
        return JsonResponse({"status": "error", "message": "server error"}, status=500)
    return JsonResponse({"status": event.status, "event_id": event.provider_event_id})
