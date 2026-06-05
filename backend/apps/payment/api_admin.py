from django.conf import settings as django_settings
from gateway.api.deps import _require_admin
from ninja import Router
from ninja.errors import HttpError

from apps.payment.models import PaymentSettings
from apps.payment.schemas import (
    LoginSettingsIn,
    LoginSettingsOut,
    LoginSettingsTestEmailIn,
    PaymentSettingsIn,
    PaymentSettingsOut,
)
from apps.users.email_auth import generate_code, send_verification_email

router = Router(tags=["Admin"])


def payment_settings_to_dict(settings: PaymentSettings) -> dict:
    return {
        "mbd_enabled": settings.mbd_enabled,
        "mbd_app_id": settings.mbd_app_id or "",
        "mbd_app_key": ("****" + settings.mbd_app_key[-4:]) if settings.mbd_app_key else "",
        "paddle_enabled": settings.paddle_enabled,
        "paddle_api_key": mask_secret(settings.paddle_api_key),
        "paddle_client_token": settings.paddle_client_token or "",
        "paddle_webhook_secret": mask_secret(settings.paddle_webhook_secret),
        "paddle_sandbox": settings.paddle_sandbox,
        "stripe_enabled": settings.stripe_enabled,
        "stripe_secret_key": mask_secret(settings.stripe_secret_key),
        "stripe_webhook_secret": mask_secret(settings.stripe_webhook_secret),
        "stripe_price_currency": settings.stripe_price_currency or "USD",
        "alipay_enabled": settings.alipay_enabled,
        "alipay_app_id": settings.alipay_app_id or "",
        "alipay_private_key": mask_secret(settings.alipay_private_key),
        "alipay_public_key": mask_secret(settings.alipay_public_key),
        "alipay_gateway_url": settings.alipay_gateway_url or "https://openapi.alipay.com/gateway.do",
        "wechat_pay_enabled": settings.wechat_pay_enabled,
        "wechat_pay_app_id": settings.wechat_pay_app_id or "",
        "wechat_pay_mch_id": settings.wechat_pay_mch_id or "",
        "wechat_pay_api_v3_key": mask_secret(settings.wechat_pay_api_v3_key),
        "wechat_pay_cert_serial_no": settings.wechat_pay_cert_serial_no or "",
        "wechat_pay_private_key": mask_secret(settings.wechat_pay_private_key),
        "wechat_pay_platform_public_key": mask_secret(settings.wechat_pay_platform_public_key),
        "wechat_pay_platform_public_key_id": settings.wechat_pay_platform_public_key_id or "",
        "updated_at": settings.updated_at.isoformat() if settings.updated_at else "",
    }


def _request_origin(request) -> str:
    scheme = "https" if request.is_secure() else "http"
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip()
    if forwarded_proto in {"http", "https"}:
        scheme = forwarded_proto
    host = request.headers.get("x-soloapi-entry-host") or request.get_host()
    return f"{scheme}://{host}"


def _auth_origin(request) -> str:
    return (getattr(django_settings, "PUBLIC_BASE_URL", "") or _request_origin(request)).rstrip("/")


def login_settings_to_dict(settings: PaymentSettings, request=None) -> dict:
    auth_origin = _auth_origin(request) if request is not None else getattr(django_settings, "PUBLIC_BASE_URL", "")
    return {
        "email_login_enabled": settings.email_login_enabled,
        "email_registration_enabled": settings.email_registration_enabled,
        "email_code_login_enabled": settings.email_code_login_enabled,
        "resend_enabled": settings.resend_enabled,
        "resend_api_key": mask_secret(settings.resend_api_key),
        "resend_from_email": settings.resend_from_email or "",
        "resend_from_name": settings.resend_from_name or "SoloAPI",
        "google_login_enabled": settings.google_login_enabled,
        "google_client_ids": settings.google_client_ids or "",
        "google_client_secret": mask_secret(settings.google_client_secret),
        "github_login_enabled": settings.github_login_enabled,
        "github_client_id": settings.github_client_id or "",
        "github_client_secret": mask_secret(settings.github_client_secret),
        "google_redirect_uri": f"{auth_origin}/auth/google-callback" if auth_origin else "",
        "github_redirect_uri": f"{auth_origin}/auth/github-callback" if auth_origin else "",
        "updated_at": settings.updated_at.isoformat() if settings.updated_at else "",
    }


def mask_secret(value: str) -> str:
    return ("****" + value[-4:]) if value else ""


def preserve_masked_secret(data: dict, key: str, current_value: str):
    value = data.get(key)
    if not isinstance(value, str):
        return
    stripped = value.strip()
    if current_value and not stripped:
        data.pop(key, None)
    elif stripped.startswith("****") or (stripped and set(stripped) <= {"*", "•", "●"}):
        data.pop(key, None)


@router.get("/admin/payment-settings", response=PaymentSettingsOut)
@_require_admin
def get_payment_settings(request):
    return payment_settings_to_dict(PaymentSettings.load_with_gateway_fallback())


@router.put("/admin/payment-settings", response=PaymentSettingsOut)
@_require_admin
def update_payment_settings(request, payload: PaymentSettingsIn):
    settings = PaymentSettings.load()
    effective_settings = PaymentSettings.load_with_gateway_fallback()
    data = payload.dict(exclude_unset=True)
    app_key = data.get("mbd_app_key")
    if isinstance(app_key, str) and app_key.startswith("****"):
        requested_app_id = data.get("mbd_app_id")
        if effective_settings.mbd_app_key and (
            requested_app_id is None or requested_app_id == effective_settings.mbd_app_id
        ):
            data["mbd_app_key"] = effective_settings.mbd_app_key
        elif requested_app_id is not None and requested_app_id != effective_settings.mbd_app_id:
            data["mbd_app_key"] = ""
        else:
            del data["mbd_app_key"]
    preserve_masked_secret(data, "paddle_api_key", effective_settings.paddle_api_key)
    preserve_masked_secret(data, "paddle_webhook_secret", effective_settings.paddle_webhook_secret)
    for key in (
        "stripe_secret_key",
        "stripe_webhook_secret",
        "alipay_private_key",
        "alipay_public_key",
        "wechat_pay_api_v3_key",
        "wechat_pay_private_key",
        "wechat_pay_platform_public_key",
    ):
        preserve_masked_secret(data, key, getattr(effective_settings, key))
    for key, value in data.items():
        setattr(settings, key, value)
    settings.save()
    return payment_settings_to_dict(settings)


@router.get("/admin/login-settings", response=LoginSettingsOut)
@_require_admin
def get_login_settings(request):
    return login_settings_to_dict(PaymentSettings.load(), request)


@router.put("/admin/login-settings", response=LoginSettingsOut)
@_require_admin
def update_login_settings(request, payload: LoginSettingsIn):
    settings = PaymentSettings.load()
    data = payload.dict(exclude_unset=True)
    preserve_masked_secret(data, "google_client_secret", settings.google_client_secret)
    preserve_masked_secret(data, "github_client_secret", settings.github_client_secret)
    preserve_masked_secret(data, "resend_api_key", settings.resend_api_key)
    for key, value in data.items():
        setattr(settings, key, value)
    settings.save()
    return login_settings_to_dict(settings, request)


@router.post("/admin/login-settings/test-email")
@_require_admin
def test_login_email_settings(request, payload: LoginSettingsTestEmailIn):
    settings = PaymentSettings.load()
    try:
        send_verification_email(payload.recipient, "login", generate_code(), settings)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return {"detail": "Test email sent"}
