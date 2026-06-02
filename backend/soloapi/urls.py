"""SoloAPI URL Configuration."""

from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, JsonResponse
from django.urls import path, re_path
from gateway.api import api, auth_api

from apps.payment.views import (
    alipay_payment_callback,
    lemonsqueezy_payment_callback,
    mbd_checkout,
    mbd_checkout_qr,
    mbd_checkout_status,
    mbd_payment_callback,
    mbd_wx_checkout,
    stripe_payment_callback,
    wechat_pay_payment_callback,
)
from gateway import proxy

admin.site.site_header = "SoloAPI 管理后台"
admin.site.site_title = "SoloAPI"
admin.site.index_title = "系统管理"


def api_root(request):
    return JsonResponse(
        {
            "object": "api",
            "name": "SoloAPI",
            "endpoints": [
                "/v1/models",
                "/v1/chat/completions",
                "/v1/responses",
                "/v1/messages",
            ],
        }
    )


def api_not_found(request, **kwargs):
    return JsonResponse({"error": {"type": "not_found", "message": "API endpoint not found"}}, status=404)


def serve_spa(request, **kwargs):
    whitenoise_root = getattr(settings, "WHITENOISE_ROOT", None)
    if whitenoise_root and (whitenoise_root / "index.html").exists():
        response = FileResponse(
            open(whitenoise_root / "index.html", "rb"),
            content_type="text/html",
        )
        response["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response
    # Frontend not built yet – show API info instead
    return api_root(request)


urlpatterns = [
    path("admin/django/", admin.site.urls),
    path("health", lambda r: JsonResponse({"status": "ok"}), name="health"),
    # Auth endpoints at root level: /auth/login, /auth/setup-status, etc.
    path("auth/", auth_api.urls),
    # Django Ninja API – all /api/admin/*, /api/user/* endpoints
    path("api/", api.urls),
    # MBD (面包多) payment callback – must be before the SPA catch-all
    path("api/mbd/callback", mbd_payment_callback, name="mbd-callback"),
    path("api/mbd/checkout", mbd_checkout, name="mbd-checkout"),
    path("api/mbd/checkout-qr", mbd_checkout_qr, name="mbd-checkout-qr"),
    path("api/mbd/checkout-status", mbd_checkout_status, name="mbd-checkout-status"),
    path("api/mbd/wx-checkout", mbd_wx_checkout, name="mbd-wx-checkout"),
    path("api/lemonsqueezy/callback", lemonsqueezy_payment_callback, name="lemonsqueezy-callback"),
    path("api/stripe/callback", stripe_payment_callback, name="stripe-callback"),
    path("api/alipay/callback", alipay_payment_callback, name="alipay-callback"),
    path("api/wechat-pay/callback", wechat_pay_payment_callback, name="wechat-pay-callback"),
    # Gateway proxy endpoints
    path("v1", api_root, name="api_root"),
    path("v1/", api_root, name="api_root_slash"),
    path("v1/models", proxy.openai_models, name="openai_models"),
    path("v1/models/", proxy.openai_models, name="openai_models_slash"),
    path("v1/models/<str:model>", proxy.model_detail, name="model_detail"),
    path("v1/models/<str:model>/", proxy.model_detail, name="model_detail_slash"),
    path("v1/chat/completions", proxy.openai_chat_completions, name="openai_chat"),
    path("v1/chat/completions/", proxy.openai_chat_completions, name="openai_chat_slash"),
    path("v1/responses", proxy.openai_responses, name="openai_responses"),
    path("v1/responses/", proxy.openai_responses, name="openai_responses_slash"),
    path("v1/response", proxy.openai_responses, name="openai_response"),
    path("v1/response/", proxy.openai_responses, name="openai_response_slash"),
    path("v1/messages", proxy.anthropic_messages, name="anthropic_messages"),
    path("v1/messages/", proxy.anthropic_messages, name="anthropic_messages_slash"),
    path("v1beta/models", proxy.gemini_models, name="gemini_models"),
    path("v1beta/models/", proxy.gemini_models, name="gemini_models_slash"),
    path("v1beta/models/<str:model>:generateContent", proxy.gemini_generate, name="gemini_generate"),
    path("v1beta/models/<str:model>:generateContent/", proxy.gemini_generate, name="gemini_generate_slash"),
    re_path(r"^v1/.*$", api_not_found, name="v1_api_not_found"),
    re_path(r"^v1beta/.*$", api_not_found, name="v1beta_api_not_found"),
    re_path(r"^.*$", serve_spa, name="spa-fallback"),
]
