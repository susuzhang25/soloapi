import hashlib
import secrets
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST
from django.db.models import Q

from gateway.models import ApiKey
from gateway.forms import ApiKeyForm


def _generate_api_key():
    raw = f"sk-solo-{secrets.token_hex(24)}"
    key_hash = hashlib.sha256(raw.encode()).hexdigest()
    prefix = raw[:16]
    return raw, key_hash, prefix


@login_required
def admin_key_list(request):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")

    keys = ApiKey.objects.all().select_related("user", "provider")
    search = request.GET.get("search", "")
    user_id = request.GET.get("user_id", "")
    if search:
        keys = keys.filter(Q(name__icontains=search) | Q(key_prefix__icontains=search))
    if user_id:
        keys = keys.filter(user_id=user_id)

    if request.htmx:
        return render(request, "gateway/keys/partials/table.html", {"keys": keys})

    return render(request, "gateway/keys/list.html", {"keys": keys, "search": search})


@login_required
def admin_key_create(request):
    if request.method == "POST":
        form = ApiKeyForm(request.POST)
        if form.is_valid():
            api_key = form.save(commit=False)
            raw, key_hash, prefix = _generate_api_key()
            api_key.key_hash = key_hash
            api_key.key_value = raw
            api_key.key_prefix = prefix
            if request.user.role == "admin" and "user" in request.POST:
                from gateway.models import User
                try:
                    api_key.user = User.objects.get(pk=request.POST["user"])
                except (User.DoesNotExist, ValueError):
                    api_key.user = request.user
            else:
                api_key.user = request.user
            api_key.save()
            return render(request, "gateway/keys/created.html", {"api_key": api_key, "raw_key": raw})
    else:
        form = ApiKeyForm()

    from gateway.models import User
    users = User.objects.all() if request.user.role == "admin" else []
    return render(request, "gateway/keys/form.html", {"form": form, "users": users})


@login_required
@require_POST
def admin_key_revoke(request, pk):
    key = get_object_or_404(ApiKey, pk=pk)
    key.is_active = False
    key.save(update_fields=["is_active"])
    if request.htmx:
        return render(request, "gateway/keys/partials/row.html", {"key": key})
    return redirect("gateway:admin_key_list")


@login_required
@require_POST
def admin_key_enable(request, pk):
    key = get_object_or_404(ApiKey, pk=pk)
    key.is_active = True
    key.save(update_fields=["is_active"])
    if request.htmx:
        return render(request, "gateway/keys/partials/row.html", {"key": key})
    return redirect("gateway:admin_key_list")


@login_required
@require_POST
def admin_key_delete(request, pk):
    key = get_object_or_404(ApiKey, pk=pk)
    key.delete()
    if request.htmx:
        return HttpResponse("", status=200)
    return redirect("gateway:admin_key_list")
