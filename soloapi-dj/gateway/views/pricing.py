"""API views for pricing management and OpenRouter sync."""
from __future__ import annotations

import asyncio
from decimal import Decimal

from asgiref.sync import async_to_sync
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from gateway.models import ModelPricing, Provider
from gateway.services.cost import CostService
from gateway.services.openrouter_pricing import OpenRouterPricingClient, OpenRouterPricingSync


@require_GET
def pricing_list(request):
    """List all model pricing entries.

    Query params:
        - active_only: true/false (default: true)
        - provider: filter by provider type (e.g., 'openai', 'anthropic')
        - search: search in model_id or display_name
    """
    active_only = request.GET.get("active_only", "true").lower() == "true"
    provider = request.GET.get("provider", "").strip().lower()
    search = request.GET.get("search", "").strip().lower()

    queryset = ModelPricing.objects.all()

    if active_only:
        queryset = queryset.filter(is_active=True)

    if search:
        queryset = queryset.filter(
            model_id__icontains=search
        ) | queryset.filter(
            display_name__icontains=search
        )

    # Filter by provider prefix if specified
    if provider:
        queryset = queryset.filter(model_id__startswith=f"{provider}/")

    data = []
    for p in queryset.order_by("model_id"):
        data.append({
            "model_id": p.model_id,
            "display_name": p.display_name,
            "pricing": {
                "input_per_million": str(p.input_cost_per_million),
                "output_per_million": str(p.output_cost_per_million),
                "cache_read_per_million": str(p.cache_read_cost_per_million),
                "cache_creation_per_million": str(p.cache_creation_cost_per_million),
            },
            "capabilities": {
                "context_length": p.context_length,
                "max_output_tokens": p.max_output_tokens,
                "streaming": p.supports_streaming,
                "vision": p.supports_vision,
                "function_calling": p.supports_function_calling,
                "json_mode": p.supports_json_mode,
            },
            "is_active": p.is_active,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        })

    return JsonResponse({
        "count": len(data),
        "data": data,
    })


@require_GET
def pricing_detail(request, model_id: str):
    """Get pricing for a specific model."""
    try:
        p = ModelPricing.objects.get(model_id__iexact=model_id)
    except ModelPricing.DoesNotExist:
        return JsonResponse({"error": "Model not found"}, status=404)

    return JsonResponse({
        "model_id": p.model_id,
        "display_name": p.display_name,
        "pricing": {
            "input_per_million": str(p.input_cost_per_million),
            "output_per_million": str(p.output_cost_per_million),
            "cache_read_per_million": str(p.cache_read_cost_per_million),
            "cache_creation_per_million": str(p.cache_creation_cost_per_million),
        },
        "capabilities": {
            "context_length": p.context_length,
            "max_output_tokens": p.max_output_tokens,
            "streaming": p.supports_streaming,
            "vision": p.supports_vision,
            "function_calling": p.supports_function_calling,
            "json_mode": p.supports_json_mode,
        },
        "is_active": p.is_active,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    })


@require_GET
def pricing_calculate(request):
    """Calculate estimated cost for a request.

    Query params:
        - model: model ID
        - input_tokens: number of input tokens
        - output_tokens: number of output tokens
        - cache_read_tokens: number of cache read tokens (optional)
        - cache_creation_tokens: number of cache creation tokens (optional)
    """
    model = request.GET.get("model", "").strip()
    try:
        input_tokens = int(request.GET.get("input_tokens", 0))
        output_tokens = int(request.GET.get("output_tokens", 0))
        cache_read_tokens = int(request.GET.get("cache_read_tokens", 0))
        cache_creation_tokens = int(request.GET.get("cache_creation_tokens", 0))
    except ValueError:
        return JsonResponse({"error": "Invalid token counts"}, status=400)

    if not model:
        return JsonResponse({"error": "Model is required"}, status=400)

    # Get pricing from database
    try:
        pricing = ModelPricing.objects.get(model_id__iexact=model, is_active=True)
    except ModelPricing.DoesNotExist:
        # Try to calculate with CostService (which has fallback)
        result = CostService.calculate(
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
        )
        return JsonResponse({
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_creation_tokens": cache_creation_tokens,
            "costs": {
                "input_usd": str(result["input_cost_usd"]),
                "output_usd": str(result["output_cost_usd"]),
                "cache_read_usd": str(result["cache_read_cost_usd"]),
                "cache_creation_usd": str(result["cache_creation_cost_usd"]),
                "total_usd": str(result["total_cost_usd"]),
            },
            "note": "Pricing not found in database, using default",
        })

    # Calculate manually for transparency
    input_cost = pricing.input_cost_per_million * Decimal(input_tokens) / Decimal("1000000")
    output_cost = pricing.output_cost_per_million * Decimal(output_tokens) / Decimal("1000000")
    cache_read_cost = pricing.cache_read_cost_per_million * Decimal(cache_read_tokens) / Decimal("1000000")
    cache_creation_cost = pricing.cache_creation_cost_per_million * Decimal(cache_creation_tokens) / Decimal("1000000")
    total = input_cost + output_cost + cache_read_cost + cache_creation_cost

    return JsonResponse({
        "model": model,
        "display_name": pricing.display_name,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_creation_tokens": cache_creation_tokens,
        "costs": {
            "input_usd": str(input_cost.quantize(Decimal("0.000001"))),
            "output_usd": str(output_cost.quantize(Decimal("0.000001"))),
            "cache_read_usd": str(cache_read_cost.quantize(Decimal("0.000001"))),
            "cache_creation_usd": str(cache_creation_cost.quantize(Decimal("0.000001"))),
            "total_usd": str(total.quantize(Decimal("0.000001"))),
        },
        "pricing_source": "openrouter" if "openrouter" in pricing.model_id else "local",
    })


@login_required
@require_POST
def openrouter_sync(request):
    """Preview OpenRouter pricing fetch (admin only).

    POST params:
        - dry_run: true/false (default: false)
        - only_new: true/false (default: false)
        - provider: filter by provider prefix (optional)
    """
    if request.user.role != "admin":
        return JsonResponse({"error": "Admin access required"}, status=403)

    dry_run = request.POST.get("dry_run", "false").lower() == "true"
    only_new = request.POST.get("only_new", "false").lower() == "true"
    provider = request.POST.get("provider", "").strip() or None

    try:
        client = OpenRouterPricingClient()
        sync = OpenRouterPricingSync(client)

        preview = async_to_sync(sync.preview_all)(provider_filter=provider)

        return JsonResponse({
            "success": True,
            "dry_run": True,
            "stats": {
                "fetched": preview["fetched"],
            },
            "details": preview["details"][:50] if preview["details"] else [],
            "note": "OpenRouter prices are preview-only and are not persisted.",
        })

    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": str(e),
        }, status=500)


@login_required
@require_GET
def openrouter_preview(request):
    """Preview OpenRouter pricing data without syncing (admin only).

    Query params:
        - provider: filter by provider prefix (optional)
    """
    if request.user.role != "admin":
        return JsonResponse({"error": "Admin access required"}, status=403)

    provider = request.GET.get("provider", "").strip() or None

    try:
        client = OpenRouterPricingClient()

        async def fetch_preview():
            async with client:
                return await client.fetch_models()

        models = async_to_sync(fetch_preview)()

        # Transform and filter
        sync = OpenRouterPricingSync()
        preview_data = []

        for model_data in models:
            model_id = model_data.get("id", "")

            if provider and not model_id.lower().startswith(provider.lower()):
                continue

            transformed = sync.transform_model(model_data)
            if transformed:
                # Check if exists in DB
                preview_data.append({
                    "openrouter_id": model_id,
                    "source_model_id": transformed["source_model_id"],
                    "normalized_name": transformed["normalized_name"],
                    "display_name": transformed["display_name"],
                    "pricing": {
                        "input_per_million": str(transformed["input_cost_per_million"]),
                        "output_per_million": str(transformed["output_cost_per_million"]),
                    },
                    "capabilities": {
                        "context_length": transformed["context_length"],
                        "supports_vision": transformed["supports_vision"],
                    },
                })

        return JsonResponse({
            "count": len(preview_data),
            "data": preview_data[:100],  # Limit to first 100
            "note": "This is a preview. Call POST /pricing/openrouter-sync to sync." if not provider else None,
        })

    except Exception as e:
        return JsonResponse({
            "error": str(e),
        }, status=500)


@require_GET
def provider_pricing_summary(request):
    """Get pricing summary grouped by provider.

    Useful for comparing prices across providers for the same model.
    """
    from collections import defaultdict

    queryset = ModelPricing.objects.filter(is_active=True)

    # Group by provider prefix
    by_provider = defaultdict(list)
    for p in queryset:
        provider = p.model_id.split("/")[0] if "/" in p.model_id else "unknown"
        by_provider[provider].append({
            "model_id": p.model_id,
            "display_name": p.display_name,
            "input_per_million": str(p.input_cost_per_million),
            "output_per_million": str(p.output_cost_per_million),
            "context_length": p.context_length,
        })

    # Sort each provider's models by input cost
    for provider in by_provider:
        by_provider[provider].sort(key=lambda x: Decimal(x["input_per_million"]))

    return JsonResponse({
        "providers": list(by_provider.keys()),
        "data": dict(by_provider),
        "total_models": sum(len(v) for v in by_provider.values()),
    })
