"""SoloAPI URL Configuration."""
from django.contrib import admin
from django.urls import path
from django.http import JsonResponse

from gateway import proxy
from gateway.api import api, auth_api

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
]
