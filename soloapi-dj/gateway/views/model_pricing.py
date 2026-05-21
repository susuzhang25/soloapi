from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.views.decorators.http import require_POST
from django.db.models import Q
from asgiref.sync import async_to_sync
from urllib.parse import quote_plus

from gateway.models import ModelPricing
from gateway.forms import ModelPricingForm
from gateway.services.openrouter_pricing import OpenRouterPricingClient, OpenRouterPricingSync


def _gateway_base_url(request) -> str:
    return request.build_absolute_uri("/").rstrip("/")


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
    gateway_base_url = _gateway_base_url(request)

    if request.htmx:
        return render(
            request,
            "gateway/pricing/partials/table.html",
            {
                "pricing": pricing,
                "gateway_base_url": gateway_base_url,
            },
        )

    return render(request, "gateway/pricing/list.html", {
        "pricing": pricing,
        "stats": {"total": total, "active": active},
        "search": search,
        "gateway_base_url": gateway_base_url,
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

    openrouter_query = pricing.model_id or pricing.display_name or ""
    openrouter_lookup_url = f"https://openrouter.ai/models?q={quote_plus(openrouter_query)}"

    return render(
        request,
        "gateway/pricing/form.html",
        {
            "form": form,
            "pricing": pricing,
            "openrouter_lookup_url": openrouter_lookup_url,
        },
    )


@login_required
def model_pricing_market_compare(request, model_id):
    if request.user.role != "admin":
        return HttpResponse(status=403)

    pricing = get_object_or_404(ModelPricing, model_id=model_id)
    client = OpenRouterPricingClient()
    sync = OpenRouterPricingSync(client)

    try:
        matches = async_to_sync(sync.find_matches)(pricing.model_id)
    except Exception as exc:
        context = {"pricing": pricing, "compare_error": str(exc)}
        return render(request, "gateway/pricing/partials/market_compare.html", context, status=500)

    best_match = matches[0] if matches else None

    def _build_delta(local_value, market_value):
        diff = market_value - local_value
        direction = "same"
        if diff > 0:
            direction = "higher"
        elif diff < 0:
            direction = "lower"
        return {
            "local": local_value,
            "market": market_value,
            "diff": abs(diff),
            "direction": direction,
        }

    comparison = None
    if best_match:
        comparison = {
            "input": _build_delta(pricing.input_cost_per_million, best_match["input_cost_per_million"]),
            "output": _build_delta(pricing.output_cost_per_million, best_match["output_cost_per_million"]),
            "cache_read": _build_delta(pricing.cache_read_cost_per_million, best_match["cache_read_cost_per_million"]),
            "cache_creation": _build_delta(pricing.cache_creation_cost_per_million, best_match["cache_creation_cost_per_million"]),
        }

    context = {
        "pricing": pricing,
        "best_match": best_match,
        "matches": matches,
        "comparison": comparison,
        "openrouter_lookup_url": f"https://openrouter.ai/models?q={quote_plus(pricing.model_id)}",
    }
    return render(request, "gateway/pricing/partials/market_compare.html", context)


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
