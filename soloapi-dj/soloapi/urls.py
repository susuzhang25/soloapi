"""SoloAPI URL Configuration."""
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from gateway.api import proxy

from django.http import JsonResponse

urlpatterns = [
    path("i18n/", include("django.conf.urls.i18n")),

    path("", RedirectView.as_view(url="/admin/dashboard/", permanent=False), name="root"),
    path("admin/django/", admin.site.urls),
    path("health", lambda r: JsonResponse({"status": "ok"}), name="health"),
    path("", include("gateway.urls")),

    path("v1/models", proxy.openai_models, name="openai_models"),
    path("v1/chat/completions", proxy.openai_chat_completions, name="openai_chat"),
    path("v1/responses", proxy.openai_responses, name="openai_responses"),
    path("v1/response", proxy.openai_responses, name="openai_response"),
    path("v1/messages", proxy.anthropic_messages, name="anthropic_messages"),
    path("v1beta/models", proxy.gemini_models, name="gemini_models"),
    path("v1beta/models/<str:model>:generateContent", proxy.gemini_generate, name="gemini_generate"),
]
