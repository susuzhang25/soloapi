import random as random

from gateway.services.health import HealthService
from gateway.services.http_client import get_async_client

from ._auth import (
    AuthenticatedApiKeyRef,
    AuthenticatedUserRef,
    _authenticate,
    _invalidate_auth_cache,
    invalidate_auth_cache,
    invalidate_provider_caches,
)
from ._routing import (
    _compute_dynamic_weights,
    _has_configured_provider,
    _is_provider_over_quota,
    _model_latency_sort_key,
    _order_providers_for_request,
    _provider_error_message,
    _provider_selection_mode,
    _provider_sort_key,
    _recent_model_failure_provider_ids,
    _select_providers,
    _weighted_provider_order,
)
from ._upstream import (
    UpstreamResult,
    _attach_request_id,
    _build_headers,
    _classify_provider,
    _client_header,
    _detect_client_app,
    _emit_request_trace,
    _is_pool_key,
    _key_cooldown,
    _key_error,
    _key_success,
    _post_json,
    _prepare_upstream_body,
    _provider_looks_like_qianfan,
    _resolve_url,
    _retry_after_from_headers,
    _retry_after_seconds,
    _select_protocol_and_url,
    _stream_upstream,
    _trace_id_from_request,
)
from ._sse import (
    _encode_sse_event,
    _extract_usage_from_sse,
    _normalize_sse_line,
    _rewrite_anthropic_sse_for_claude_code,
    _rewrite_openai_sse_for_workbuddy,
    _sse_event_has_data,
)
from ._billing import (
    _check_balance,
    _check_estimated_input_cost,
    _estimate_input_tokens,
    _iter_text_for_token_estimate,
    _record_and_bill,
    _reserve_credits_for_request,
    _valid_uuid,
    _write_dead_letter,
)
from ._dispatch import (
    GATEWAY,
    _dispatch,
    _full_api_key,
    _gateway_request_context,
    _max_credits_per_call_error,
    _product_model_policy_error,
    _with_gateway_metadata,
    _normalize_client_model,
    _stream_error_chunk,
    _stream_with_failover,
)
from ._views import (
    anthropic_messages,
    gemini_generate,
    gemini_models,
    model_detail,
    openai_chat_completions,
    openai_models,
    openai_responses,
)
