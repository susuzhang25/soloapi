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

def _extract_usage_from_sse(lines: list[str], protocol: str) -> tuple[int, int, int, int]:
    """Best-effort extraction of usage tokens from SSE lines."""
    input_tokens = output_tokens = cache_read_tokens = cache_creation_tokens = 0
    for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            continue

        if protocol == "anthropic" and obj.get("type") == "message_start":
            usage_payload = {"usage": (obj.get("message") or {}).get("usage") or {}}
        else:
            usage_payload = obj

        cur_input, cur_output, cur_cache_read, cur_cache_creation = extract_usage_tokens(usage_payload, protocol)
        input_tokens = cur_input or input_tokens
        output_tokens = cur_output or output_tokens
        cache_read_tokens = cur_cache_read or cache_read_tokens
        cache_creation_tokens = cur_cache_creation or cache_creation_tokens

    return input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens

def _normalize_sse_line(line: str) -> str:
    """Normalize SSE field formatting while preserving the event payload."""
    if line.startswith("event:") and not line.startswith("event: "):
        return f"event: {line[6:].lstrip()}"
    if line.startswith("data:") and not line.startswith("data: "):
        return f"data: {line[5:].lstrip()}"
    return line


def _encode_sse_event(lines: list[str]) -> bytes:
    """Encode one SSE event block without splitting event/data fields."""
    return ("\n".join(lines) + "\n\n").encode("utf-8")


def _sse_event_has_data(lines: list[str]) -> bool:
    """Claude Code expects named SSE events to include a data field."""
    return any(line.startswith("data:") for line in lines)


def _rewrite_anthropic_sse_for_claude_code(
    lines: list[str],
    state: dict,
) -> list[str] | None:
    """Drop provider-injected thinking blocks and keep Anthropic indexes valid."""
    data_pos = next((i for i, line in enumerate(lines) if line.startswith("data:")), None)
    if data_pos is None:
        return lines

    payload = lines[data_pos][5:].strip()
    if not payload or payload == "[DONE]":
        return lines

    try:
        obj = json.loads(payload)
    except json.JSONDecodeError:
        return lines

    event_type = obj.get("type")
    if event_type == "message_start":
        state["index_map"] = {}
        state["skipped_indexes"] = set()
        state["next_index"] = 0
        return lines

    index = obj.get("index")
    if index is None:
        return lines

    index_map = state.setdefault("index_map", {})
    skipped_indexes = state.setdefault("skipped_indexes", set())

    if event_type == "content_block_start":
        content_block = obj.get("content_block") or {}
        if content_block.get("type") == "thinking":
            skipped_indexes.add(index)
            return None
        if index not in index_map:
            next_index = state.get("next_index", 0)
            index_map[index] = next_index
            state["next_index"] = next_index + 1
        obj["index"] = index_map[index]
    elif event_type in {"content_block_delta", "content_block_stop"}:
        if index in skipped_indexes:
            return None
        if index in index_map:
            obj["index"] = index_map[index]
        else:
            return lines
    else:
        return lines

    rewritten = list(lines)
    rewritten[data_pos] = f"data: {json.dumps(obj, ensure_ascii=False)}"
    return rewritten
