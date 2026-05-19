"""Model Mapping management views (admin-only HTMX CRUD)."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.views.decorators.http import require_POST
from django.db.models import Q

from gateway.models import ModelMapping, Provider
from gateway.forms import ModelMappingForm


@login_required
def mapping_list(request):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")

    mappings = ModelMapping.objects.select_related("provider").all()

    search = request.GET.get("search", "")
    provider_id = request.GET.get("provider", "")
    active_filter = request.GET.get("active", "")

    if search:
        mappings = mappings.filter(
            Q(platform_model__icontains=search) | Q(provider_model__icontains=search)
        )
    if provider_id:
        mappings = mappings.filter(provider_id=provider_id)
    if active_filter == "true":
        mappings = mappings.filter(is_active=True)
    elif active_filter == "false":
        mappings = mappings.filter(is_active=False)

    total = mappings.count()
    active = mappings.filter(is_active=True).count()
    providers = Provider.objects.filter(is_enabled=True).order_by("name")

    if request.htmx:
        return render(request, "gateway/mappings/partials/table.html", {"mappings": mappings})

    return render(request, "gateway/mappings/list.html", {
        "mappings": mappings,
        "stats": {"total": total, "active": active},
        "providers": providers,
        "search": search,
        "provider_filter": provider_id,
        "active_filter": active_filter,
    })


@login_required
@require_POST
def mapping_create(request):
    """Create a new model mapping (HTMX POST)."""
    if request.user.role != "admin":
        return HttpResponse("Forbidden", status=403)

    provider_id = request.POST.get("provider")
    platform_model = request.POST.get("platform_model", "").lower().strip()
    provider_model = request.POST.get("provider_model", "").strip()

    if not provider_id or not platform_model or not provider_model:
        return HttpResponse("Missing fields", status=400)

    provider = get_object_or_404(Provider, pk=provider_id)
    mapping, created = ModelMapping.objects.get_or_create(
        platform_model=platform_model,
        provider=provider,
        defaults={"provider_model": provider_model, "is_active": True},
    )
    if not created:
        mapping.provider_model = provider_model
        mapping.save(update_fields=["provider_model"])

    mappings = ModelMapping.objects.select_related("provider").all()
    return render(request, "gateway/mappings/partials/table.html", {"mappings": mappings})


@login_required
@require_POST
def mapping_toggle(request, pk):
    mapping = get_object_or_404(ModelMapping, pk=pk)
    if request.user.role != "admin":
        return HttpResponse("Forbidden", status=403)
    mapping.is_active = not mapping.is_active
    mapping.save(update_fields=["is_active"])
    if request.htmx:
        mappings = ModelMapping.objects.select_related("provider").all()
        return render(request, "gateway/mappings/partials/table.html", {"mappings": mappings})
    return redirect("gateway:mapping_list")


@login_required
@require_POST
def mapping_delete(request, pk):
    mapping = get_object_or_404(ModelMapping, pk=pk)
    if request.user.role != "admin":
        return HttpResponse("Forbidden", status=403)
    mapping.delete()
    if request.htmx:
        mappings = ModelMapping.objects.select_related("provider").all()
        return render(request, "gateway/mappings/partials/table.html", {"mappings": mappings})
    return redirect("gateway:mapping_list")
