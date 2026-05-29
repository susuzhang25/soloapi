from decimal import Decimal

from gateway.api.deps import _append_soloapi_provider_refs, _pricing_to_dict, _require_admin
from gateway.models import ModelMapping, Provider, VirtualModel
from ninja import Router
from ninja.errors import HttpError

from apps.billing.calculators import CostService
from apps.products.models import ModelPricing
from apps.products.schemas import BatchStatusResult, ModelPricingBatchStatusIn, ModelPricingUpdateIn, SyncResult

router = Router(tags=["Admin"])


@router.get("/admin/model-pricing")
@_require_admin
def list_model_pricing(request, provider_id: str = ""):
    pricing = ModelPricing.objects.all()
    mappings = ModelMapping.objects.select_related("provider").all()
    provider_map: dict[str, list[dict]] = {}
    for mapping in mappings:
        provider_map.setdefault(mapping.platform_model, []).append(
            {"id": str(mapping.provider.id), "name": mapping.provider.name}
        )
    if provider_id:
        model_ids = {mapping.platform_model for mapping in mappings if str(mapping.provider_id) == provider_id}
        pricing = pricing.filter(model_id__in=model_ids)
    pricing_rows = list(pricing)
    if not provider_id:
        virtual_model_ids = set(
            VirtualModel.objects.filter(model_id__in=[mp.model_id for mp in pricing_rows]).values_list(
                "model_id", flat=True
            )
        )
        _append_soloapi_provider_refs(provider_map, virtual_model_ids)
    return [_pricing_to_dict(mp, provider_map.get(mp.model_id)) for mp in pricing_rows]


@router.post("/admin/model-pricing/sync", response=SyncResult)
@_require_admin
def sync_model_pricing(request):
    providers = Provider.objects.filter(is_enabled=True)
    count = 0
    for provider in providers:
        if provider.supported_models:
            for model_name in provider.supported_models:
                model_id = model_name.lower().strip()
                _, created = ModelPricing.objects.get_or_create(
                    model_id=model_id,
                    defaults={"display_name": model_name, "is_active": False},
                )
                if created:
                    count += 1
    return {"message": f"已同步 {count} 条新定价记录", "created": count}


@router.post("/admin/model-pricing/batch-status", response=BatchStatusResult)
@_require_admin
def batch_update_model_pricing_status(request, payload: ModelPricingBatchStatusIn):
    model_ids = sorted({model_id.strip().lower() for model_id in payload.model_ids if model_id.strip()})
    if not model_ids:
        raise HttpError(400, "model_ids is required")

    updated = ModelPricing.objects.filter(model_id__in=model_ids).update(is_active=payload.is_active)
    for model_id in model_ids:
        CostService.invalidate(model_id)
    return {"updated": updated}


@router.put("/admin/model-pricing/{model_id}")
@_require_admin
def update_model_pricing(request, model_id: str, payload: ModelPricingUpdateIn):
    try:
        mp = ModelPricing.objects.get(pk=model_id)
    except ModelPricing.DoesNotExist:
        raise HttpError(404, "定价不存在")

    for field, value in payload.model_dump(exclude_unset=True).items():
        if field in (
            "input_cost_per_million",
            "output_cost_per_million",
            "cache_read_cost_per_million",
            "cache_creation_cost_per_million",
            "fixed_request_cost_usd",
            "usd_cny_rate",
            "cost_buffer",
            "markup",
            "credits_per_cny",
            "min_charge_credits",
        ):
            value = Decimal(str(value))
        setattr(mp, field, value)
    mp.save()
    CostService.invalidate(mp.model_id)

    mappings = ModelMapping.objects.select_related("provider").filter(platform_model=mp.model_id)
    providers = [{"id": str(mapping.provider.id), "name": mapping.provider.name} for mapping in mappings]
    return _pricing_to_dict(mp, providers)


@router.delete("/admin/model-pricing/{model_id}")
@_require_admin
def delete_model_pricing(request, model_id: str):
    try:
        mp = ModelPricing.objects.get(pk=model_id)
    except ModelPricing.DoesNotExist:
        raise HttpError(404, "定价不存在")
    mp.delete()
    CostService.invalidate(model_id)
    return {"detail": "已删除"}
