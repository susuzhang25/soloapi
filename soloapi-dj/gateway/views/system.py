"""System-level API views: health, stats, circuit-breaker reset, cache reload."""
import json
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from gateway.services.health import HealthService
from gateway.services.model_mapping import ModelMappingService
from gateway.models import ProviderHealth, Provider


def _admin_required(view_fn):
    """Decorator: login + admin role."""
    from functools import wraps

    @wraps(view_fn)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if request.user.role != "admin":
            return JsonResponse({"error": "Forbidden"}, status=403)
        return view_fn(request, *args, **kwargs)

    return _wrapped


@_admin_required
def health_json(request):
    """GET /api/admin/health/ — JSON provider health summary."""
    providers = Provider.objects.filter(is_enabled=True)
    health_map = {h.provider_id: h for h in ProviderHealth.objects.all()}  # type: ignore[attr-defined]
    result = []
    for p in providers:
        record = health_map.get(p.id)
        state = "unknown"
        latency = None
        fail_count = 0
        if record:
            state = "open" if not record.is_healthy else "closed"
            latency = float(record.avg_response_time_ms) if record.avg_response_time_ms is not None else None
            fail_count = record.consecutive_failures or 0
        result.append({
            "id": str(p.id),
            "name": p.name,
            "provider_type": p.provider_type,
            "is_enabled": p.is_enabled,
            "circuit_state": state,
            "avg_latency_ms": latency,
            "consecutive_failures": fail_count,
        })
    return JsonResponse({"providers": result, "total": len(result)})


@_admin_required
def stats_json(request):
    """GET /api/admin/stats/?hours=24 — rolling stats."""
    from django.db.models import Sum, Count, Avg
    from django.utils import timezone
    from datetime import timedelta
    from gateway.models import RequestLog

    try:
        hours = int(request.GET.get("hours", 24))
        hours = max(1, min(hours, 720))
    except (ValueError, TypeError):
        hours = 24

    since = timezone.now() - timedelta(hours=hours)
    logs = RequestLog.objects.filter(created_at__gte=since)
    agg = logs.aggregate(
        total_cost=Sum("total_cost_usd"),
        total_input=Sum("input_tokens"),
        total_output=Sum("output_tokens"),
        avg_latency=Avg("latency_ms"),
        total_requests=Count("id"),
    )
    return JsonResponse({
        "hours": hours,
        "total_requests": agg["total_requests"] or 0,
        "total_cost": float(agg["total_cost"] or 0),
        "total_input_tokens": agg["total_input"] or 0,
        "total_output_tokens": agg["total_output"] or 0,
        "avg_latency_ms": round(float(agg["avg_latency"] or 0), 1),
    })


@_admin_required
@require_POST
def reload_providers(request):
    """POST /api/admin/reload/ — flush in-memory caches so next request re-reads DB."""
    from gateway.services import key_pool as _kp
    ModelMappingService.reload()
    # Clear KeyPool cache for all providers
    _kp._key_cache.clear()
    return JsonResponse({"status": "ok", "message": "Provider caches reloaded"})


@_admin_required
@require_POST
def reset_circuit_breakers(request):
    """POST /api/admin/circuit-breakers/reset/ — reset all CB states to healthy."""
    provider_ids = []
    if request.body:
        try:
            provider_ids = json.loads(request.body).get("provider_ids", [])
        except (json.JSONDecodeError, AttributeError):
            pass
    qs = ProviderHealth.objects.all()
    if provider_ids:
        qs = qs.filter(provider_id__in=provider_ids)
    updated = qs.update(is_healthy=True, status="healthy", consecutive_failures=0)
    return JsonResponse({"status": "ok", "reset_count": updated})
