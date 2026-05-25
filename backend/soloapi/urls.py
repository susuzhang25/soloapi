"""SoloAPI URL Configuration."""
from django.contrib import admin
from django.urls import path, re_path
from django.http import JsonResponse, FileResponse
from django.conf import settings

admin.site.site_header = "SoloAPI 管理后台"
admin.site.site_title = "SoloAPI"
admin.site.index_title = "系统管理"

from gateway import proxy
from gateway.api import api, auth_api


def serve_spa(request, **kwargs):
    response = FileResponse(
        open(settings.WHITENOISE_ROOT / "index.html", "rb"),
        content_type="text/html",
    )
    response["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response

urlpatterns = [
    path("admin/django/", admin.site.urls),
    path("health", lambda r: JsonResponse({"status": "ok"}), name="health"),

    # Auth endpoints at root level: /auth/login, /auth/setup-status, etc.
    path("auth/", auth_api.urls),

    # Django Ninja API – all /api/admin/*, /api/user/* endpoints
    path("api/", api.urls),

    # Gateway proxy endpoints
    path("v1/models", proxy.openai_models, name="openai_models"),
    path("v1/chat/completions", proxy.openai_chat_completions, name="openai_chat"),
    path("v1/responses", proxy.openai_responses, name="openai_responses"),
    path("v1/response", proxy.openai_responses, name="openai_response"),
    path("v1/messages", proxy.anthropic_messages, name="anthropic_messages"),
    path("v1beta/models", proxy.gemini_models, name="gemini_models"),
    path("v1beta/models/<str:model>:generateContent", proxy.gemini_generate, name="gemini_generate"),

    re_path(r"^.*$", serve_spa, name="spa-fallback"),
]
