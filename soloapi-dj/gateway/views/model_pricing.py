from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.views.decorators.http import require_POST
from django.db.models import Q

from gateway.models import ModelPricing
from gateway.forms import ModelPricingForm


@login_required
def model_pricing_list(request):
    if request.user.role != "admin":
        return redirect("gateway:user_models")

    pricing = ModelPricing.objects.all()
    search = request.GET.get("search", "")
    if search:
        pricing = pricing.filter(Q(model_id__icontains=search) | Q(display_name__icontains=search))

    total = pricing.count()
    active = pricing.filter(is_active=True).count()

    if request.htmx:
        return render(request, "gateway/pricing/partials/table.html", {"pricing": pricing})

    return render(request, "gateway/pricing/list.html", {
        "pricing": pricing,
        "stats": {"total": total, "active": active},
        "search": search,
    })


@login_required
def model_pricing_edit(request, model_id):
    pricing = get_object_or_404(ModelPricing, model_id=model_id)
    if request.method == "POST":
        form = ModelPricingForm(request.POST, instance=pricing)
        if form.is_valid():
            form.save()
            return redirect("gateway:model_pricing_list")
    else:
        form = ModelPricingForm(instance=pricing)

    return render(request, "gateway/pricing/form.html", {"form": form, "pricing": pricing})


@login_required
@require_POST
def model_pricing_sync(request):
    from gateway.models import Provider
    providers = Provider.objects.filter(is_enabled=True)
    count = 0
    for provider in providers:
        if provider.supported_models:
            for model_name in provider.supported_models:
                model_id = model_name.lower().strip()
                _, created = ModelPricing.objects.get_or_create(
                    model_id=model_id,
                    defaults={"display_name": model_name, "is_active": True},
                )
                if created:
                    count += 1
    if request.htmx:
        return HttpResponse(f"Synced {count} new pricing entries", status=200)
    return redirect("gateway:model_pricing_list")


@login_required
@require_POST
def model_pricing_delete(request, model_id):
    pricing = get_object_or_404(ModelPricing, model_id=model_id)
    pricing.delete()
    if request.htmx:
        return HttpResponse("", status=200)
    return redirect("gateway:model_pricing_list")
