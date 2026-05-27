from __future__ import annotations

import hashlib
import json
import logging
import random
import sys
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, timedelta
from decimal import Decimal

import httpx
from asgiref.sync import sync_to_async
from django.conf import settings
from django.db.models import Sum
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from gateway.adapters.anthropic_adapter import AnthropicAdapter
from gateway.adapters.openai_adapter import OpenAIAdapter
from apps.billing.calculators import CostService
from apps.wallet.cache import AccountStateService
from gateway.models import ApiKey, Provider, ProviderKey, ProviderModelHealth, RequestLog
from gateway.services.auth_state import AuthStateService
from gateway.services.error_utils import (
    classify_upstream_error,
    extract_usage_tokens,
)
from gateway.services.gateway_config import GatewayConfigService
from gateway.services.health import HealthService
from gateway.services.http_client import get_async_client
from gateway.services.key_pool import KeyPool
from gateway.services.model_mapping import ModelMappingService
from gateway.services.provider_state import ProviderStateManager
from gateway.services.quota import has_usable_request_quota
from gateway.services.quota_state import QuotaStateService

GATEWAY = settings.GATEWAY_SETTINGS
logger = logging.getLogger(__name__)

@dataclass(slots=True)
class AuthenticatedUserRef:
    id: str | None
    balance: Decimal | None = None


@dataclass(slots=True)
class AuthenticatedApiKeyRef:
    pk: str
    user: AuthenticatedUserRef | None


def _authenticate(request) -> tuple[ApiKey | None, JsonResponse | None]:
    """Verify the bearer / x-api-key token using shared auth state."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
    else:
        token = request.headers.get("X-Api-Key", "") or request.headers.get("Api-Key", "")

    if not token:
        return None, JsonResponse({"error": {"type": "auth_error", "message": "Missing API key"}}, status=401)

    key_hash = hashlib.sha256(token.encode()).hexdigest()

    cached = AuthStateService.get(key_hash)
    if cached is not None:
        if not cached.get("valid", False):
            return None, JsonResponse(
                {"error": {"type": "auth_error", "message": "Invalid API key"}},
                status=401,
            )
        return AuthenticatedApiKeyRef(
            pk=cached["api_key_id"],
            user=AuthenticatedUserRef(id=cached.get("user_id")),
        ), None

    try:
        api_key = ApiKey.objects.select_related("user").get(key_hash=key_hash, is_active=True)
        AuthStateService.set_valid(
            key_hash,
            api_key_id=str(api_key.pk),
            user_id=str(api_key.user_id) if api_key.user_id else None,
        )
        return AuthenticatedApiKeyRef(
            pk=str(api_key.pk),
            user=AuthenticatedUserRef(
                id=str(api_key.user_id) if api_key.user_id else None,
                balance=api_key.user.balance if api_key.user else None,
            ),
        ), None
    except ApiKey.DoesNotExist:
        AuthStateService.set_invalid(key_hash)
        return None, JsonResponse({"error": {"type": "auth_error", "message": "Invalid API key"}}, status=401)


def _invalidate_auth_cache(key_hash: str) -> None:
    AuthStateService.invalidate(key_hash)


def invalidate_auth_cache(key_hash: str | None = None) -> None:
    if key_hash is not None:
        _invalidate_auth_cache(key_hash)


def invalidate_provider_caches(provider_id: str | None = None) -> None:
    ProviderStateManager.invalidate(provider_id)
    if provider_id is not None:
        QuotaStateService.invalidate(provider_id)
