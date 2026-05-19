from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.db.models import Sum, Count, Avg
from django.utils import timezone
from datetime import timedelta

from gateway.models import User, Provider, ApiKey, RequestLog


@login_required
def dashboard(request):
    if request.user.role != "admin":
        from django.shortcuts import redirect
        return redirect("gateway:user_keys")

    today = timezone.now().date()
    today_start = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.min.time()))

    total_users = User.objects.count()
    admin_users = User.objects.filter(role="admin").count()
    active_keys = ApiKey.objects.filter(is_active=True).count()
    active_providers = Provider.objects.filter(is_enabled=True).count()
    total_balance = User.objects.aggregate(total=Sum("balance"))["total"] or 0

    today_logs = RequestLog.objects.filter(created_at__gte=today_start)
    today_requests = today_logs.count()
    today_success = today_logs.filter(status_code__gte=200, status_code__lt=400).count()
    today_errors = today_logs.filter(status_code__gte=400).count()
    today_cost = today_logs.aggregate(total=Sum("total_cost_usd"))["total"] or 0
    today_input_tokens = today_logs.aggregate(total=Sum("input_tokens"))["total"] or 0
    today_output_tokens = today_logs.aggregate(total=Sum("output_tokens"))["total"] or 0

    total_logs = RequestLog.objects.all()
    total_request_count = total_logs.count()
    total_cost = total_logs.aggregate(total=Sum("total_cost_usd"))["total"] or 0
    avg_latency = total_logs.aggregate(avg=Avg("latency_ms"))

    stats = {
        "total_users": total_users,
        "admin_users": admin_users,
        "active_keys": active_keys,
        "active_providers": active_providers,
        "total_balance": total_balance,
        "today_requests": today_requests,
        "today_success": today_success,
        "today_errors": today_errors,
        "today_cost": today_cost,
        "today_input_tokens": today_input_tokens,
        "today_output_tokens": today_output_tokens,
        "total_requests": total_request_count,
        "total_cost": total_cost,
        "avg_latency": avg_latency.get("avg") or 0,
    }

    return render(request, "gateway/dashboard.html", {"stats": stats})
