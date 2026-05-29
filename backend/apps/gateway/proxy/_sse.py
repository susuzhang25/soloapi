from __future__ import annotations

import json

from gateway.services.error_utils import extract_usage_tokens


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


def _rewrite_openai_sse_for_workbuddy(lines: list[str]) -> list[str] | None:
    """Keep reasoning-model chunks inside WorkBuddy's stricter OpenAI parser."""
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

    choices = obj.get("choices")
    if not isinstance(choices, list):
        return lines

    keep_event = False
    for choice in choices:
        if not isinstance(choice, dict):
            keep_event = True
            continue

        delta = choice.get("delta")
        if not isinstance(delta, dict):
            keep_event = True
            continue

        delta.pop("reasoning_content", None)
        if delta.get("content") is None:
            delta.pop("content", None)

        if delta or choice.get("finish_reason") is not None:
            keep_event = True

    if not keep_event:
        return None

    rewritten = list(lines)
    rewritten[data_pos] = f"data: {json.dumps(obj, ensure_ascii=False)}"
    return rewritten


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
