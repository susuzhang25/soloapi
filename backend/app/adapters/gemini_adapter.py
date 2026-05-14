"""
Gemini 协议适配器
职责：
  1. 将 Gemini generateContent 请求解析为 UnifiedRequest
  2. 将 UnifiedResponse 序列化为 Gemini 格式响应
"""
from __future__ import annotations

from typing import Any

from app.models.request_log import (
    ContentBlock,
    Message,
    ToolDefinition,
    TokenUsage,
    UnifiedRequest,
    UnifiedResponse,
)


class GeminiAdapter:
    """Google Gemini API ↔ Unified 格式转换"""

    # ── 请求：Gemini → Unified ───────────────────────────────────────────────

    @staticmethod
    def to_unified(body: dict[str, Any], model: str, client_type: str = "gemini") -> UnifiedRequest:
        messages: list[Message] = []
        system_content = None

        # systemInstruction
        if si := body.get("systemInstruction"):
            parts = si.get("parts", [])
            texts = [p["text"] for p in parts if "text" in p]
            system_content = "\n".join(texts)

        for turn in body.get("contents", []):
            role_raw = turn.get("role", "user")
            role = "user" if role_raw == "user" else "assistant"
            parts = turn.get("parts", [])

            blocks: list[ContentBlock] = []
            for part in parts:
                if "text" in part:
                    blocks.append(ContentBlock(type="text", text=part["text"]))
                elif "inlineData" in part:
                    d = part["inlineData"]
                    blocks.append(ContentBlock(
                        type="image",
                        source={"type": "base64", "media_type": d["mimeType"], "data": d["data"]},
                    ))
                elif "functionCall" in part:
                    fc = part["functionCall"]
                    blocks.append(ContentBlock(
                        type="tool_use",
                        name=fc.get("name"),
                        input=fc.get("args", {}),
                    ))
                elif "functionResponse" in part:
                    fr = part["functionResponse"]
                    blocks.append(ContentBlock(
                        type="tool_result",
                        tool_use_id=fr.get("name"),
                        content=fr.get("response"),
                    ))

            if len(blocks) == 1 and blocks[0].type == "text":
                messages.append(Message(role=role, content=blocks[0].text or ""))
            else:
                messages.append(Message(role=role, content=blocks))

        gen_cfg = body.get("generationConfig", {})
        tools = None
        if raw_tools := body.get("tools"):
            tools = []
            for tool_item in raw_tools:
                for fn in tool_item.get("function_declarations", []):
                    tools.append(ToolDefinition(
                        name=fn["name"],
                        description=fn.get("description"),
                        input_schema=fn.get("parameters", {}),
                    ))

        return UnifiedRequest(
            model=model,
            messages=messages,
            system=system_content,
            max_tokens=gen_cfg.get("maxOutputTokens", 4096),
            temperature=gen_cfg.get("temperature"),
            top_p=gen_cfg.get("topP"),
            top_k=gen_cfg.get("topK"),
            stream=False,
            tools=tools,
            stop_sequences=gen_cfg.get("stopSequences"),
            client_type=client_type,
            original_model=model,
        )

    # ── 响应：Unified → Gemini ───────────────────────────────────────────────

    @staticmethod
    def from_unified(resp: UnifiedResponse) -> dict[str, Any]:
        parts: list[dict] = []
        content_data = resp.content

        if isinstance(content_data, str):
            parts = [{"text": content_data}]
        else:
            for block in content_data:
                b = block if isinstance(block, ContentBlock) else ContentBlock(**block)
                if b.type == "text":
                    parts.append({"text": b.text or ""})
                elif b.type == "tool_use":
                    parts.append({
                        "functionCall": {
                            "name": b.name or "",
                            "args": b.input or {},
                        }
                    })

        finish_map = {
            "end_turn": "STOP",
            "max_tokens": "MAX_TOKENS",
            "tool_use": "STOP",
            "stop_sequence": "STOP",
        }

        return {
            "candidates": [
                {
                    "content": {"role": "model", "parts": parts},
                    "finishReason": finish_map.get(resp.stop_reason or "end_turn", "STOP"),
                    "index": 0,
                }
            ],
            "usageMetadata": {
                "promptTokenCount": resp.usage.input_tokens,
                "candidatesTokenCount": resp.usage.output_tokens,
                "totalTokenCount": resp.usage.total_tokens,
            },
            "modelVersion": resp.model,
        }
