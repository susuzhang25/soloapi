"""Gemini-compatible routes - New with ModelPool."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncGenerator, Optional, Tuple

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.adapters.gemini_adapter import GeminiAdapter
from app.api.url_helpers import openai_chat_completions_url
from app.core.auth import Principal, verify_gateway_key
from app.core.logger import get_logger
from app.core.rate_limit import get_client_key, get_rate_limit_manager
from app.core.router import ClientType
from app.models.request_log import RequestLogCreate
from app.services.cost_service import get_cost_service
from app.services.metrics_service import get_metrics_service
from app.services.model_pool import get_model_pool, ProviderEndpoint

logger = get_logger(__name__)
router = APIRouter(tags=["Gemini"])

CLIENT_PROTOCOL = "gemini"


def get_protocol_url(endpoint: ProviderEndpoint, client_protocol: str) -> Optional[Tuple[str, str]]:
    """获取端点URL和协议."""
    if client_protocol == "gemini" and endpoint.gemini_url:
        return (f"{endpoint.gemini_url}", "gemini")
    if client_protocol == "gemini" and endpoint.openai_url:
        return (openai_chat_completions_url(endpoint.openai_url), "openai")
    return None


def build_headers(endpoint: ProviderEndpoint, protocol: str) -> dict[str, str]:
    """构建请求头."""
    headers = {"Content-Type": "application/json"}
    if endpoint.api_key:
        headers["Authorization"] = f"Bearer {endpoint.api_key}"
    headers.update(endpoint.extra_headers or {})
    return headers


async def execute_stream(
    url: str,
    endpoint: ProviderEndpoint,
    client_protocol: str,
    endpoint_protocol: str,
    body: dict
) -> AsyncGenerator[str, None]:
    """执行流式请求."""
    needs_conversion = client_protocol != endpoint_protocol
    request_body = body.copy()
    request_body["model"] = endpoint.provider_model
    headers = build_headers(endpoint, endpoint_protocol)
    
    async with httpx.AsyncClient(timeout=300, trust_env=False) as client:
        async with client.stream("POST", url, headers=headers, json=request_body) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if line:
                    yield line


async def execute_sync(
    url: str,
    endpoint: ProviderEndpoint,
    client_protocol: str,
    endpoint_protocol: str,
    body: dict
) -> dict:
    """执行同步请求."""
    request_body = body.copy()
    request_body["model"] = endpoint.provider_model
    headers = build_headers(endpoint, endpoint_protocol)
    
    async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
        resp = await client.post(url, headers=headers, json=request_body)
        resp.raise_for_status()
        return resp.json()


@router.get("/v1beta/models")
async def list_gemini_models() -> dict[str, Any]:
    """List available models from ModelPool."""
    pool = get_model_pool()
    models = pool.get_all_models()
    
    return {
        "models": [
            {
                "name": f"models/{model}",
                "version": "1.0",
                "displayName": model,
                "description": f"Model {model}",
                "inputTokenLimit": 8192,
                "outputTokenLimit": 4096,
            }
            for model in models
        ]
    }


@router.post("/v1beta/models/{model}:generateContent")
async def generate_content(
    model: str,
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    """Generate content using ModelPool."""
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)
    
    body = await request.json()
    platform_model = model.replace("models/", "")
    
    await rl.check(client_key, is_stream=False)
    
    pool = get_model_pool()
    model_pool = pool.get_pool(platform_model)
    
    if not model_pool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Model not found: {platform_model}"
        )
    
    endpoint = model_pool.select_by_random()
    if not endpoint:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"No available provider for model: {platform_model}"
        )
    
    url_info = get_protocol_url(endpoint, CLIENT_PROTOCOL)
    if not url_info:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Provider {endpoint.provider_name} doesn't support {CLIENT_PROTOCOL}"
        )
    
    url, endpoint_protocol = url_info
    request_id = str(uuid.uuid4())
    start = time.monotonic()
    metrics = get_metrics_service()
    
    try:
        response = await execute_sync(url, endpoint, CLIENT_PROTOCOL, endpoint_protocol, body)
        
        latency_ms = int((time.monotonic() - start) * 1000)
        metrics.record(RequestLogCreate(
            request_id=request_id,
            provider_id=endpoint.provider_id,
            api_key_id=principal.key_id,
            user_id=principal.user_id,
            app_type="gemini",
            model=platform_model,
            request_model=endpoint.provider_model,
            is_streaming=False,
            latency_ms=latency_ms,
            status_code=200,
            client_ip=client_key,
        ))
        
        return response
        
    except httpx.HTTPStatusError as e:
        logger.error("provider_request_failed",
                    provider=endpoint.provider_name,
                    status=e.response.status_code)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Provider error: {e.response.status_code}"
        )
    except Exception as e:
        logger.error("request_error", error=str(e), request_id=request_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))
