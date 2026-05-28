from datetime import datetime

from django.db.models import Q
from django.utils import timezone
from ninja import Router

from gateway.api.deps import _log_to_dict, _require_admin
from gateway.models import RequestLog


router = Router(tags=["Admin"])


@router.get("/admin/request-logs")
@_require_admin
def list_request_logs(
    request,
    page: int = 1,
    page_size: int = 20,
    provider_id: str = "",
    provider_name: str = "",
    model: str = "",
    user_id: str = "",
    app_type: str = "",
    status_code: int = 0,
    is_streaming: bool | None = None,
    key_name: str = "",
    sort: str = "desc",
    start_time: int = 0,
    end_time: int = 0,
):
    logs = RequestLog.objects.all()

    if model:
        logs = logs.filter(
            Q(model__icontains=model)
            | Q(request_model__icontains=model)
            | Q(requested_model__icontains=model)
            | Q(resolved_model__icontains=model)
        )
    if provider_name:
        logs = logs.filter(provider__name__icontains=provider_name)
    if provider_id:
        logs = logs.filter(provider_id=provider_id)
    if user_id:
        logs = logs.filter(user_id=user_id)
    if app_type:
        logs = logs.filter(app_type=app_type)
    if status_code:
        if status_code < 400:
            logs = logs.filter(status_code__gte=200, status_code__lt=400)
        else:
            logs = logs.filter(status_code__gte=400)
    if is_streaming is not None:
        logs = logs.filter(is_streaming=is_streaming)
    if key_name:
        logs = logs.filter(api_key__name__icontains=key_name)
    if start_time:
        logs = logs.filter(created_at__gte=datetime.fromtimestamp(start_time, tz=timezone.get_current_timezone()))
    if end_time:
        logs = logs.filter(created_at__lte=datetime.fromtimestamp(end_time, tz=timezone.get_current_timezone()))

    if sort == "asc":
        logs = logs.order_by("created_at")
    else:
        logs = logs.order_by("-created_at")

    total = logs.count()
    start = (page - 1) * page_size
    page_logs = logs.select_related("provider", "api_key", "user")[start : start + page_size]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_log_to_dict(log) for log in page_logs],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN MODEL PRICING
# ═══════════════════════════════════════════════════════════════════════════════

