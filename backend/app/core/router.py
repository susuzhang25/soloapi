"""
请求识别层 (Request Identification Layer)
根据请求路径、Header、Body 识别客户端类型，并路由到对应的适配器
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from fastapi import Request

from app.core.logger import get_logger

logger = get_logger(__name__)


class ClientType(str, Enum):
    """客户端协议类型"""
    ANTHROPIC = "anthropic"   # Claude Code / Claude SDK
    OPENAI = "openai"         # Codex CLI / OpenAI SDK
    GEMINI = "gemini"         # Gemini CLI / Google SDK
    UNKNOWN = "unknown"


def identify_client_type(request: Request) -> ClientType:
    """
    从请求路径识别客户端类型：
      - /v1/messages*       → Anthropic
      - /v1/chat/*          → OpenAI
      - /v1/completions     → OpenAI (legacy)
      - /v1beta/models/*    → Gemini
      - /gemini/*           → Gemini
    """
    path = request.url.path

    if path.startswith("/v1/messages"):
        return ClientType.ANTHROPIC
    if path.startswith("/v1/chat/") or path == "/v1/completions":
        return ClientType.OPENAI
    if path.startswith("/v1beta/") or path.startswith("/gemini/"):
        return ClientType.GEMINI

    # 回退：从请求头 X-Client-Type 获取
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
    """
    从 URL 路径提取模型名（Gemini 风格）
    e.g. /v1beta/models/gemini-2.0-flash:generateContent → gemini-2.0-flash
    """
    import re
    match = re.search(r"/models/([^/:]+)", path)
    if match:
        return match.group(1)
    return None


def normalize_model_name(model: str, client_type: ClientType) -> str:
    """
    统一模型名称（去除供应商前缀等）
    例：anthropic/claude-opus-4-5 → claude-opus-4-5
    """
    if "/" in model:
        # openrouter 格式: provider/model
        _, model = model.split("/", 1)
    return model.strip()
