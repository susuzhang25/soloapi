"""SoloAPI URL Configuration."""

from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, JsonResponse
from django.urls import path, re_path
from django.urls.resolvers import URLPattern, URLResolver
from django.views.decorators.csrf import csrf_exempt
from gateway.api import api, auth_api
from gateway.models import PlatformDomain

from apps.billing.views import paddle_webhook
from apps.payment.views import (
    alipay_payment_callback,
    mbd_checkout,
    mbd_checkout_qr,
    mbd_checkout_status,
    mbd_payment_callback,
    mbd_wx_checkout,
    stripe_payment_callback,
    wechat_pay_payment_callback,
)
from apps.products.models import ProductDomain, WorkspaceProduct
from apps.products.services import normalize_domain, product_base_domain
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


def caddy_ask(request):
    raw_domain = request.GET.get("domain") or ""
    try:
        domain = normalize_domain(raw_domain)
    except ValueError:
        return JsonResponse({"allowed": False}, status=404)

    base_domain = product_base_domain()
    if domain == base_domain:
        return JsonResponse({"allowed": True, "source": "platform"})

    is_platform_domain = PlatformDomain.objects.filter(domain=domain, status="active").exists()
    if is_platform_domain:
        return JsonResponse({"allowed": True, "source": "platform_domain"})

    is_bound_domain = ProductDomain.objects.filter(
        domain=domain,
        status="active",
        workspace_product__status="active",
        workspace_product__workspace__status="active",
        workspace_product__product_definition__status="active",
    ).exists()
    if is_bound_domain:
        return JsonResponse({"allowed": True, "source": "bound_domain"})

    suffix = f".{base_domain}"
    if domain.endswith(suffix):
        slug = domain[: -len(suffix)]
        if slug and "." not in slug:
            is_product_subdomain = WorkspaceProduct.objects.filter(
                product_definition__slug=slug,
                status="active",
                workspace__status="active",
                product_definition__status="active",
            ).exists()
            if is_product_subdomain:
                return JsonResponse({"allowed": True, "source": "product_subdomain"})

    return JsonResponse({"allowed": False}, status=404)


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


def csrf_exempt_api_urls(api_urls):
    """Mark Django Ninja JSON APIs as CSRF exempt; they authenticate with tokens."""
    patterns, app_name, namespace = api_urls
    for pattern in patterns:
        if isinstance(pattern, URLPattern):
            csrf_exempt(pattern.callback)
        elif isinstance(pattern, URLResolver):
            for nested_pattern in pattern.url_patterns:
                if isinstance(nested_pattern, URLPattern):
                    csrf_exempt(nested_pattern.callback)
    return patterns, app_name, namespace


urlpatterns = [
    path("admin/django/", admin.site.urls),
    path("health", lambda r: JsonResponse({"status": "ok"}), name="health"),
    path("internal/caddy/ask", caddy_ask, name="caddy_ask"),
    # Auth endpoints at root level: /auth/login, /auth/setup-status, etc.
    path("auth/", csrf_exempt_api_urls(auth_api.urls)),
    # Django Ninja API – all /api/admin/*, /api/user/* endpoints
    path("api/", csrf_exempt_api_urls(api.urls)),
    # MBD (面包多) payment callback – must be before the SPA catch-all
    path("api/mbd/callback", mbd_payment_callback, name="mbd-callback"),
    path("api/mbd/checkout", mbd_checkout, name="mbd-checkout"),
    path("api/mbd/checkout-qr", mbd_checkout_qr, name="mbd-checkout-qr"),
    path("api/mbd/checkout-status", mbd_checkout_status, name="mbd-checkout-status"),
    path("api/mbd/wx-checkout", mbd_wx_checkout, name="mbd-wx-checkout"),
    path("api/stripe/callback", stripe_payment_callback, name="stripe-callback"),
    path("api/alipay/callback", alipay_payment_callback, name="alipay-callback"),
    path("api/wechat-pay/callback", wechat_pay_payment_callback, name="wechat-pay-callback"),
    path("api/webhooks/paddle", paddle_webhook, name="paddle-webhook"),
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
