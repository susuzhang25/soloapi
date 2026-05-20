from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.db.models import Q, Sum, Avg

from gateway.models import RequestLog


@login_required
def admin_request_logs(request):
    if request.user.role != "admin":
        return redirect("gateway:user_logs")

    logs = RequestLog.objects.all().select_related("provider", "api_key", "user")

    search = request.GET.get("search", "")
    provider_name = request.GET.get("provider", "")
    app_type = request.GET.get("app_type", "")
    status_filter = request.GET.get("status", "")
    streaming = request.GET.get("streaming", "")
    page = int(request.GET.get("page", 1))
    page_size = int(request.GET.get("page_size", 20))

    if search:
        logs = logs.filter(Q(model__icontains=search) | Q(request_model__icontains=search))
    if provider_name:
        logs = logs.filter(provider__name__icontains=provider_name)
    if app_type:
        logs = logs.filter(app_type=app_type)
    if status_filter == "success":
        logs = logs.filter(status_code__gte=200, status_code__lt=400)
    elif status_filter == "error":
        logs = logs.filter(status_code__gte=400)
    if streaming == "true":
        logs = logs.filter(is_streaming=True)
    elif streaming == "false":
        logs = logs.filter(is_streaming=False)

    total = logs.count()
    success_count = logs.filter(status_code__gte=200, status_code__lt=400).count()
    total_cost = logs.aggregate(total=Sum("total_cost_usd"))["total"] or 0
    avg_latency = logs.aggregate(avg=Avg("latency_ms"))

    start = (page - 1) * page_size
    end = start + page_size
    logs_page = logs[start:end]
    has_next = total > end
    has_prev = page > 1

    total_pages = (total + page_size - 1) // page_size if total else 1

    page_numbers = []
    if total_pages <= 7:
        page_numbers = list(range(1, total_pages + 1))
    else:
        page_numbers = [1]
        if page > 3:
            page_numbers.append("...")
        for i in range(max(2, page - 1), min(total_pages, page + 2)):
            page_numbers.append(i)
        if page < total_pages - 2:
            page_numbers.append("...")
        if total_pages not in page_numbers:
            page_numbers.append(total_pages)

    show_start = start + 1 if total else 0
    show_end = min(end, total)

    context = {
        "logs": logs_page,
        "stats": {
            "total": total,
            "success": success_count,
            "cost": total_cost,
            "avg_latency": avg_latency.get("avg") or 0,
        },
        "filters": {
            "search": search,
            "provider": provider_name,
            "app_type": app_type,
            "status": status_filter,
            "streaming": streaming,
        },
        "page": page,
        "page_size": page_size,
        "total_count": total,
        "total_pages": total_pages,
        "page_numbers": page_numbers,
        "show_start": show_start,
        "show_end": show_end,
        "has_next": has_next,
        "has_prev": has_prev,
    }

    if request.htmx:
        return render(request, "gateway/logs/partials/table.html", context)
    return render(request, "gateway/logs/list.html", context)
