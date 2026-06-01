"""Error classification, payload formatting, and usage-token extraction utilities.

Extracted from ``gateway.proxy`` to keep that module focused on request handling.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from django.http import JsonResponse

from gateway.services.gateway_config import GatewayConfigService


@dataclass(slots=True)
class UpstreamErrorDecision:
    """Decision produced by :func:`classify_upstream_error` for a failing upstream call."""

    action: str
    last_error: str
    cooldown_seconds: int = 0
    key_error: str = ""
    provider_error: str = ""
    mark_provider_failed: bool = False
    mark_provider_failed_on_exhausted: bool = False
    force_circuit_break: bool = False
    """Immediately open the circuit breaker regardless of failure count."""


def safe_int(value) -> int:
    """Coerce *value* to int, returning 0 on failure."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def extract_error_message(payload: object) -> str:
    """Best-effort extraction of a human-readable error message from upstream payload."""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            for key in ("message", "detail", "type", "code"):
                value = error.get(key)
                if value:
                    return str(value)[:200]
        if isinstance(error, str) and error:
            return error[:200]
        for key in ("message", "detail", "error_message"):
            value = payload.get(key)
            if value:
                return str(value)[:200]
        try:
            return json.dumps(payload, ensure_ascii=True)[:200]
        except Exception:
            return ""

    if isinstance(payload, bytes):
        try:
            decoded = payload.decode("utf-8", errors="ignore")
            try:
                return extract_error_message(json.loads(decoded))
            except Exception:
                return decoded[:200]
        except Exception:
            return ""

    if payload is None:
        return ""
    return str(payload)[:200]


def client_error_payload(protocol: str, error_type: str, message: str) -> dict:
    """Build an error response dict compatible with the *protocol* (openai / anthropic)."""
    if protocol == "anthropic":
        anthropic_type_map = {
            "auth_error": "authentication_error",
            "invalid_request": "invalid_request_error",
            "model_not_found": "not_found_error",
            "provider_unavailable": "api_error",
            "insufficient_balance": "permission_error",
            "upstream_error": "api_error",
        }
        return {
            "type": "error",
            "error": {
                "type": anthropic_type_map.get(error_type, "api_error"),
                "message": message,
            },
        }
    return {"error": {"type": error_type, "message": message}}


def error_json_response(protocol: str, error_type: str, message: str, status: int) -> JsonResponse:
    """Build a JsonResponse with the correct error payload for *protocol*."""
    return JsonResponse(client_error_payload(protocol, error_type, message), status=status)


def classify_upstream_error(
    status_code: int,
    payload: object = None,
    *,
    retry_after: int | None = None,
) -> UpstreamErrorDecision:
    """Classify an upstream HTTP error into a structured decision for retry / cooldown."""
    detail = extract_error_message(payload)
    detail_lower = detail.lower()

    if status_code in (401, 403):
        return UpstreamErrorDecision(
            action="retry_next_key",
            last_error=f"Auth error: {status_code}",
            cooldown_seconds=GatewayConfigService.get("cooldown_auth_error", 600),
            key_error=detail or f"Auth {status_code}",
        )

    if status_code == 429:
        # 429 is a key-level failure, not provider-level
        # Only break circuit if ALL keys are exhausted
        return UpstreamErrorDecision(
            action="retry_next_key",
            last_error="Rate limited (429)",
            cooldown_seconds=retry_after or GatewayConfigService.get("cooldown_rate_limit", 30),
            key_error=detail or "Rate limited (429)",
            provider_error=detail or "Rate limited (429)",
            mark_provider_failed_on_exhausted=True,
            force_circuit_break=False,  # Don't break circuit on single key failure
        )

    if status_code == 404:
        return UpstreamErrorDecision(
            action="retry_next_key",
            last_error=detail or "Not found (404)",
            cooldown_seconds=60,
            key_error=detail or "Not found (404)",
            provider_error=detail or "Not found (404)",
            mark_provider_failed_on_exhausted=True,
        )

    if status_code >= 500:
        if "insufficient_quota" in detail_lower or "quota exceeded" in detail_lower:
            return UpstreamErrorDecision(
                action="retry_next_key",
                last_error="Provider key quota exhausted",
                cooldown_seconds=GatewayConfigService.get("cooldown_quota_exhausted", 3600),
                key_error=detail or f"Provider error: {status_code}",
            )

        if "rate_limit" in detail_lower or "rate limit" in detail_lower:
            return UpstreamErrorDecision(
                action="retry_next_key",
                last_error="Provider rate limited",
                cooldown_seconds=retry_after or GatewayConfigService.get("cooldown_server_error", 120),
                key_error=detail or f"Provider error: {status_code}",
            )

        return UpstreamErrorDecision(
            action="retry_next_key",
            last_error=f"Provider error: {status_code}",
            cooldown_seconds=GatewayConfigService.get("cooldown_timeout", 60),
            key_error=detail or f"Provider error: {status_code}",
            provider_error=detail or f"Provider error: {status_code}",
            mark_provider_failed_on_exhausted=True,
        )

    return UpstreamErrorDecision(
        action="skip_provider",
        last_error=detail or f"Upstream error: {status_code}",
        key_error=detail or f"Upstream error: {status_code}",
    )


def extract_usage_tokens(payload: dict, protocol: str) -> tuple[int, int, int, int]:
    """Extract (input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens) from response."""
    if protocol == "gemini":
        usage = payload.get("usageMetadata") or {}
        prompt_tokens = safe_int(usage.get("promptTokenCount", 0))
        output_tokens = safe_int(usage.get("candidatesTokenCount", 0))
        cache_read_tokens = safe_int(usage.get("cachedContentTokenCount", 0))
        input_tokens = max(0, prompt_tokens - cache_read_tokens)
        return input_tokens, output_tokens, cache_read_tokens, 0

    usage = payload.get("usage") or {}
    if protocol == "anthropic":
        input_tokens = safe_int(usage.get("input_tokens", usage.get("prompt_tokens", 0)))
        output_tokens = safe_int(usage.get("output_tokens", usage.get("completion_tokens", 0)))
        cache_read_tokens = safe_int(usage.get("cache_read_input_tokens", usage.get("cache_read_tokens", 0)))
        cache_creation_tokens = safe_int(
            usage.get("cache_creation_input_tokens", usage.get("cache_creation_tokens", 0))
        )
        return input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens

    prompt_tokens = safe_int(usage.get("prompt_tokens", usage.get("input_tokens", 0)))
    output_tokens = safe_int(usage.get("completion_tokens", usage.get("output_tokens", 0)))
    token_details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    cache_read_tokens = safe_int(token_details.get("cached_tokens", usage.get("cache_read_input_tokens", 0)))
    cache_creation_tokens = safe_int(
        token_details.get("cache_creation_tokens", usage.get("cache_creation_input_tokens", 0))
    )
    input_tokens = max(0, prompt_tokens - cache_read_tokens - cache_creation_tokens)
    return input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens
