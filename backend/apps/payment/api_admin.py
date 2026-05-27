from gateway.api.deps import _require_admin
from ninja import Router

from apps.payment.models import PaymentSettings
from apps.payment.schemas import PaymentSettingsIn, PaymentSettingsOut

router = Router(tags=["Admin"])


def payment_settings_to_dict(settings: PaymentSettings) -> dict:
    return {
        "mbd_enabled": settings.mbd_enabled,
        "mbd_app_id": settings.mbd_app_id or "",
        "mbd_app_key": ("****" + settings.mbd_app_key[-4:]) if settings.mbd_app_key else "",
        "updated_at": settings.updated_at.isoformat() if settings.updated_at else "",
    }


@router.get("/admin/payment-settings", response=PaymentSettingsOut)
@_require_admin
def get_payment_settings(request):
    return payment_settings_to_dict(PaymentSettings.load_with_gateway_fallback())


@router.put("/admin/payment-settings", response=PaymentSettingsOut)
@_require_admin
def update_payment_settings(request, payload: PaymentSettingsIn):
    settings = PaymentSettings.load()
    data = payload.dict(exclude_unset=True)
    app_key = data.get("mbd_app_key")
    if isinstance(app_key, str) and app_key.startswith("****"):
        del data["mbd_app_key"]
    for key, value in data.items():
        setattr(settings, key, value)
    settings.save()
    return payment_settings_to_dict(settings)
