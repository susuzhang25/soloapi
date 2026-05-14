"""
Gemini Provider Config

双向转换：
  transform_request:  OpenAI /v1/chat/completions → Gemini generateContent
  transform_response: Gemini generateContent 响应 → OpenAI /v1/chat/completions 响应

关键格式差异：
  请求侧：
    - system role 消息 → systemInstruction
    - user/assistant role → contents with role user/model
    - tool_calls → functionCall parts
    - role=tool 消息 → functionResponse parts
    - tools → function_declarations
    - max_tokens → maxOutputTokens
    - top_p/top_k → topP/topK
  响应侧：
    - candidates[0].content.parts[].text → choices[0].message.content
    - candidates[0].content.parts[].functionCall → choices[0].message.tool_calls
    - usageMetadata → usage（promptTokenCount / candidatesTokenCount）
    - finishReason 映射：STOP→stop, MAX_TOKENS→length, SAFETY→content_filter
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from app.llms.base import BaseConfig


class GeminiConfig(BaseConfig):
    """Google Gemini API 格式双向转换器。"""

    # ── transform_request ─────────────────────────────────────────────────────

    def transform_request(self, openai_params: dict[str, Any]) -> dict[str, Any]:
        """OpenAI /v1/chat/completions → Gemini generateContent 请求格式。"""
        contents: list[dict] = []
        system_instruction: dict | None = None

        for msg in openai_params.get("messages", []):
            role = msg.get("role")
            content = msg.get("content", "")

            # ── system ─────────────────────────────────────────────────────────
            if role == "system":
                text = (
                    content
                    if isinstance(content, str)
                    else " ".join(p.get("text", "") for p in content if p.get("type") == "text")
                )
                system_instruction = {"parts": [{"text": text}]}
                continue

            # ── assistant → role=model ─────────────────────────────────────────
            if role == "assistant":
                parts: list[dict] = []
                if isinstance(content, str) and content:
                    parts.append({"text": content})
                elif isinstance(content, list):
                    for part in content:
                        if part.get("type") == "text":
                            parts.append({"text": part.get("text", "")})
                        elif part.get("type") == "tool_use":
                            parts.append({
                                "functionCall": {
                                    "name": part.get("name"),
                                    "args": part.get("input", {}),
                                }
                            })
                # OpenAI tool_calls → functionCall
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    try:
                        args = json.loads(fn.get("arguments", "{}"))
                    except Exception:
                        args = {}
                    parts.append({
                        "functionCall": {
                            "name": fn.get("name", ""),
                            "args": args,
                        }
                    })
                if parts:
                    contents.append({"role": "model", "parts": parts})
                continue

            # ── tool role → functionResponse ───────────────────────────────────
            if role == "tool":
                try:
                    result = json.loads(content) if isinstance(content, str) else content
                except Exception:
                    result = {"result": content}
                contents.append({
                    "role": "user",
                    "parts": [{
                        "functionResponse": {
                            "name": msg.get("name", msg.get("tool_call_id", "")),
                            "response": result,
                        }
                    }],
                })
                continue

            # ── user ───────────────────────────────────────────────────────────
            if isinstance(content, str):
                contents.append({"role": "user", "parts": [{"text": content}]})
            elif isinstance(content, list):
                parts = []
                for part in content:
                    ptype = part.get("type")
                    if ptype == "text":
                        parts.append({"text": part.get("text", "")})
                    elif ptype == "image_url":
                        url = part.get("image_url", {}).get("url", "")
                        if url.startswith("data:"):
                            mime, data = url[5:].split(";base64,", 1)
                            parts.append({
                                "inline_data": {"mime_type": mime, "data": data}
                            })
                    elif ptype == "tool_result":
                        parts.append({
                            "functionResponse": {
                                "name": part.get("tool_use_id", ""),
                                "response": part.get("content"),
                            }
                        })
                if parts:
                    contents.append({"role": "user", "parts": parts})

        # ── generationConfig ───────────────────────────────────────────────────
        gen_config: dict[str, Any] = {}
        if (mt := openai_params.get("max_tokens")) is not None:
            gen_config["maxOutputTokens"] = mt
        if (temp := openai_params.get("temperature")) is not None:
            gen_config["temperature"] = temp
        if (tp := openai_params.get("top_p")) is not None:
            gen_config["topP"] = tp
        if (tk := openai_params.get("top_k")) is not None:
            gen_config["topK"] = tk
        if stop := openai_params.get("stop"):
            gen_config["stopSequences"] = stop if isinstance(stop, list) else [stop]

        body: dict[str, Any] = {"contents": contents}
        if gen_config:
            body["generationConfig"] = gen_config
        if system_instruction:
            body["systemInstruction"] = system_instruction

        # tools → function_declarations
        if tools := openai_params.get("tools"):
            body["tools"] = [
                {
                    "function_declarations": [
                        {
                            "name": t["function"]["name"],
                            "description": t["function"].get("description", ""),
                            "parameters": t["function"].get("parameters", {}),
                        }
                    ]
                }
                for t in tools
                if t.get("type") == "function"
            ]

        return body

    # ── transform_response ────────────────────────────────────────────────────

    def transform_response(self, raw_response: dict[str, Any]) -> dict[str, Any]:
        """Gemini generateContent 响应 → OpenAI /v1/chat/completions 格式。"""
        candidates = raw_response.get("candidates", [{}])
        candidate = candidates[0] if candidates else {}
        parts = candidate.get("content", {}).get("parts", [])

        text_parts: list[str] = []
        tool_calls: list[dict] = []

        for part in parts:
            if "text" in part:
                text_parts.append(part["text"])
            elif "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append({
                    "id": f"call_{uuid.uuid4().hex[:8]}",
                    "type": "function",
                    "function": {
                        "name": fc.get("name", ""),
                        "arguments": json.dumps(fc.get("args", {})),
                    },
                })

        message: dict[str, Any] = {
            "role": "assistant",
            "content": "\n".join(text_parts) or None,
        }
        if tool_calls:
            message["tool_calls"] = tool_calls

        finish_map = {
            "STOP": "stop",
            "MAX_TOKENS": "length",
            "SAFETY": "content_filter",
            "RECITATION": "content_filter",
        }
        finish_reason = finish_map.get(candidate.get("finishReason", "STOP"), "stop")

        usage_meta = raw_response.get("usageMetadata", {})
        usage = {
            "prompt_tokens": usage_meta.get("promptTokenCount", 0),
            "completion_tokens": usage_meta.get("candidatesTokenCount", 0),
            "total_tokens": usage_meta.get("totalTokenCount", 0),
        }

        return {
            "id": f"chatcmpl-{uuid.uuid4().hex}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": raw_response.get("modelVersion", "gemini"),
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": finish_reason,
                }
            ],
            "usage": usage,
        }
