import hashlib
import secrets
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.http import HttpResponse
from django.views.decorators.http import require_POST
from django.db.models import Q, Sum
from django.utils import timezone

from gateway.models import ApiKey, RequestLog, ModelPricing, User
from gateway.forms import ApiKeyForm, ChangePasswordForm


@login_required
def user_keys(request):
    keys = request.user.api_keys.all()

    if request.method == "POST":
        form = ApiKeyForm(request.POST)
        if form.is_valid():
            api_key = form.save(commit=False)
            raw = f"sk-solo-{secrets.token_hex(24)}"
            key_hash = hashlib.sha256(raw.encode()).hexdigest()
            prefix = raw[:16]
            api_key.key_hash = key_hash
            api_key.key_value = raw
            api_key.key_prefix = prefix
            api_key.user = request.user
            api_key.save()
            return render(request, "user/key_created.html", {"api_key": api_key, "raw_key": raw})
    else:
        form = ApiKeyForm()

    return render(request, "user/keys.html", {"keys": keys, "form": form})


@login_required
@require_POST
def user_key_delete(request, pk):
    key = ApiKey.objects.filter(pk=pk, user=request.user).first()
    if key:
        key.delete()
    if request.htmx:
        return HttpResponse("")
    return redirect("gateway:user_keys")


@login_required
def user_models(request):
    pricing = ModelPricing.objects.filter(is_active=True)
    search = request.GET.get("search", "")
    if search:
        pricing = pricing.filter(Q(model_id__icontains=search) | Q(display_name__icontains=search))

    if request.htmx:
        return render(request, "user/partials/models_table.html", {"pricing": pricing})

    return render(request, "user/models.html", {"pricing": pricing, "search": search})


@login_required
def user_logs(request):
    logs = RequestLog.objects.filter(user=request.user)
    search = request.GET.get("search", "")
    if search:
        logs = logs.filter(Q(model__icontains=search) | Q(request_model__icontains=search))

    page = int(request.GET.get("page", 1))
    page_size = 20
    total = logs.count()
    start = (page - 1) * page_size
    end = start + page_size
    logs_page = logs[start:end]

    today_logs = RequestLog.objects.filter(
        user=request.user,
        created_at__date=timezone.now().date(),
    )
    today_cost = today_logs.aggregate(total=Sum("total_cost_usd"))["total"] or 0
    today_requests = today_logs.count()

    total_cost = logs.aggregate(total=Sum("total_cost_usd"))["total"] or 0
    active_keys = ApiKey.objects.filter(user=request.user, is_active=True).count()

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
            "balance": request.user.balance,
            "today_cost": today_cost,
            "today_requests": today_requests,
            "total_cost": total_cost,
            "total_requests": total,
            "active_keys": active_keys,
        },
        "page": page,
        "page_size": page_size,
        "total_count": total,
        "total_pages": total_pages,
        "page_numbers": page_numbers,
        "show_start": show_start,
        "show_end": show_end,
        "has_next": total > end,
        "has_prev": page > 1,
        "search": search,
    }

    if request.htmx:
        return render(request, "user/partials/logs_table.html", context)
    return render(request, "user/logs.html", context)


@login_required
def user_account(request):
    if request.method == "POST":
        form = ChangePasswordForm(request.POST)
        if form.is_valid():
            if request.user.check_password(form.cleaned_data["old_password"]):
                request.user.set_password(form.cleaned_data["new_password"])
                request.user.save()
                from django.contrib.auth import update_session_auth_hash
                update_session_auth_hash(request, request.user)
                return render(request, "user/account.html", {
                    "user_obj": request.user,
                    "form": ChangePasswordForm(),
                    "success": "Password changed successfully",
                })
            else:
                form.add_error("old_password", "Incorrect password")
    else:
        form = ChangePasswordForm()

    return render(request, "user/account.html", {"user_obj": request.user, "form": form})
