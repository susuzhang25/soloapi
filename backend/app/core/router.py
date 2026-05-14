"""Router module."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from fastapi import Request

from app.core.logger import get_logger

logger = get_logger(__name__)


class ClientType(str, Enum):
    """ClientType implementation."""
    ANTHROPIC = "anthropic"   # Claude Code / Claude SDK
    OPENAI = "openai"         # Codex CLI / OpenAI SDK
    GEMINI = "gemini"         # Gemini CLI / Google SDK
    UNKNOWN = "unknown"


def identify_client_type(request: Request) -> ClientType:
    """identify client type helper."""
    path = request.url.path

    if path.startswith("/v1/messages"):
        return ClientType.ANTHROPIC
    if path.startswith("/v1/chat/") or path == "/v1/completions":
        return ClientType.OPENAI
    if path.startswith("/v1beta/") or path.startswith("/gemini/"):
        return ClientType.GEMINI

    # Internal implementation note.
    header = request.headers.get("x-client-type", "").lower()
    if header in ("anthropic", "claude"):
        return ClientType.ANTHROPIC
    if header in ("openai", "codex"):
        return ClientType.OPENAI
    if header in ("gemini", "google"):
        return ClientType.GEMINI

    logger.warning("unknown_client_type", path=path)
    return ClientType.UNKNOWN


def extract_model_from_path(path: str) -> Optional[str]:
    """extract model from path helper."""
    import re
    match = re.search(r"/models/([^/:]+)", path)
    if match:
        return match.group(1)
    return None


def normalize_model_name(model: str, client_type: ClientType) -> str:
    """normalize model name helper."""
    if "/" in model:
        # Internal implementation note.
        _, model = model.split("/", 1)
    return model.strip()
