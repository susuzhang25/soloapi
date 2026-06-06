from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.http import JsonResponse
from gateway.models import ApiKey
from gateway.services.api_keys import api_key_digest, api_key_digest_candidates
from gateway.services.auth_state import AuthStateService
from gateway.services.product_context import GatewayContextService, ProductContextError
from gateway.services.provider_state import ProviderStateManager
from gateway.services.quota_state import QuotaStateService

from apps.wallet.cache import AccountStateService

GATEWAY = settings.GATEWAY_SETTINGS
logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AuthenticatedUserRef:
    id: str | None
    balance: Decimal | None = None

    @property
    def pk(self) -> str | None:
        return self.id


@dataclass(slots=True)
class AuthenticatedApiKeyRef:
    pk: str
    user: AuthenticatedUserRef | None


def _cached_balance(cached: dict) -> Decimal | None:
    raw_balance = cached.get("balance")
    if raw_balance is not None:
        try:
            return Decimal(str(raw_balance))
        except Exception:
            pass
    user_id = cached.get("user_id")
    return AccountStateService.get_balance(user_id) if user_id else None


def _authenticate(request) -> tuple[ApiKey | None, JsonResponse | None]:
    """Verify the bearer / x-api-key token using shared auth state."""
    # Check if authentication is required
    if not GATEWAY.get("require_auth", False):
        # Authentication disabled - allow request without API key
        return None, None

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
    else:
        token = request.headers.get("X-Api-Key", "") or request.headers.get("Api-Key", "")

    if not token:
        return None, JsonResponse({"error": {"type": "auth_error", "message": "Missing API key"}}, status=401)

    key_hash = api_key_digest(token)

    cached = AuthStateService.get(key_hash)
    if cached is not None:
        if not cached.get("valid", False):
            return None, JsonResponse(
                {"error": {"type": "auth_error", "message": "Invalid API key"}},
                status=401,
            )
        if settings.GATEWAY_USE_PRODUCT_CONTEXT:
            try:
                scoped_key = ApiKey.objects.select_related(
                    "user",
                    "account",
                    "product_user",
                    "workspace_product",
                    "workspace_product__workspace",
                    "workspace_product__product_definition",
                ).get(pk=cached["api_key_id"], is_active=True)
                GatewayContextService.resolve(scoped_key, strict=settings.GATEWAY_PRODUCT_CONTEXT_STRICT)
            except (ApiKey.DoesNotExist, ProductContextError):
                return None, JsonResponse(
                    {"error": {"type": "auth_error", "message": "Invalid API key context"}},
                    status=403,
                )
        return AuthenticatedApiKeyRef(
            pk=cached["api_key_id"],
            user=AuthenticatedUserRef(
                id=cached.get("user_id"),
                balance=_cached_balance(cached),
            ),
        ), None

    try:
        api_key = ApiKey.objects.select_related(
            "user",
            "account",
            "product_user",
            "workspace_product",
            "workspace_product__workspace",
            "workspace_product__product_definition",
        ).get(key_hash__in=api_key_digest_candidates(token), is_active=True)
        if settings.GATEWAY_USE_PRODUCT_CONTEXT:
            try:
                GatewayContextService.resolve(api_key, strict=settings.GATEWAY_PRODUCT_CONTEXT_STRICT)
            except ProductContextError:
                return None, JsonResponse(
                    {"error": {"type": "auth_error", "message": "Invalid API key context"}},
                    status=403,
                )
        balance = api_key.user.balance if api_key.user else None
        if getattr(settings, "BILLING_LEDGER_MODE", "credit_primary") == "credit_primary":
            credit_account = GatewayContextService.ensure_credit_account(api_key)
            balance = credit_account.balance if credit_account else balance
        AuthStateService.set_valid(
            key_hash,
            api_key_id=str(api_key.pk),
            user_id=str(api_key.user_id) if api_key.user_id else None,
            balance=balance,
        )
        return AuthenticatedApiKeyRef(
            pk=str(api_key.pk),
            user=AuthenticatedUserRef(
                id=str(api_key.user_id) if api_key.user_id else None,
                balance=balance,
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
