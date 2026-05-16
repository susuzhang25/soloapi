"""Unit tests for ``app.api.url_helpers``."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.url_helpers import anthropic_messages_url, openai_chat_completions_url  # noqa: E402


def test_openai_url_appends_v1_when_missing():
    assert openai_chat_completions_url("https://api.openai.com") == "https://api.openai.com/v1/chat/completions"


def test_openai_url_appends_chat_when_v1_only():
    assert openai_chat_completions_url("https://api.example.com/v1") == "https://api.example.com/v1/chat/completions"


def test_openai_url_idempotent_when_already_complete():
    full = "https://api.openai.com/v1/chat/completions"
    assert openai_chat_completions_url(full) == full
    assert openai_chat_completions_url(full + "/") == full


def test_openai_url_handles_chat_completions_without_v1():
    assert openai_chat_completions_url("https://api.example.com/chat/completions") == "https://api.example.com/chat/completions"


def test_anthropic_url_appends_v1_when_missing():
    assert anthropic_messages_url("https://api.anthropic.com") == "https://api.anthropic.com/v1/messages"


def test_anthropic_url_appends_messages_when_v1_only():
    assert anthropic_messages_url("https://api.example.com/v1") == "https://api.example.com/v1/messages"


def test_anthropic_url_idempotent_when_already_complete():
    full = "https://api.anthropic.com/v1/messages"
    assert anthropic_messages_url(full) == full
    assert anthropic_messages_url(full + "/") == full


def test_anthropic_url_handles_messages_without_v1():
    assert anthropic_messages_url("https://api.example.com/messages") == "https://api.example.com/messages"
