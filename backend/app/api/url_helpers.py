"""Helpers for building upstream provider endpoint URLs."""
from __future__ import annotations


def openai_chat_completions_url(base_url: str) -> str:
    """Return an OpenAI-compatible chat completions URL from a provider base URL."""
    base = base_url.rstrip("/")
    lower = base.lower()
    if lower.endswith("/v1/chat/completions") or lower.endswith("/chat/completions"):
        return base
    if lower.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


def anthropic_messages_url(base_url: str) -> str:
    """Return an Anthropic-compatible messages URL from a provider base URL."""
    base = base_url.rstrip("/")
    lower = base.lower()
    if lower.endswith("/v1/messages") or lower.endswith("/messages"):
        return base
    if lower.endswith("/v1"):
        return f"{base}/messages"
    return f"{base}/v1/messages"
