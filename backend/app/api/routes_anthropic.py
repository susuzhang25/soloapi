"""Anthropic-compatible routes - V2 with ModelPool."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncGenerator, Optional, Tuple

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.adapters.anthropic_adapter import AnthropicAdapter
from app.api.url_helpers import anthropic_messages_url, openai_chat_completions_url
from app.core.auth import Principal, verify_gateway_key
from app.core.logger import get_logger
from app.core.rate_limit import get_client_key, get_rate_limit_manager
from app.core.router import ClientType
from app.models.request_log import RequestLogCreate, TokenUsage
from app.services.cost_service import get_cost_service
from app.services.metrics_service import get_metrics_service
from app.services.model_pool import get_model_pool, ProviderEndpoint

logger = get_logger(__name__)
router = APIRouter(tags=["Anthropic"])

# 客户端协议
CLIENT_PROTOCOL = "anthropic"


@router.get("/v1/models")
async def list_anthropic_models() -> dict[str, Any]:
    """List available models from ModelPool."""
    pool = get_model_pool()
    models = pool.get_all_models()
    
    return {
        "object": "list",
        "data": [
            {
                "id": model,
                "object": "model",
                "created": int(time.time()),
                "owned_by": "soloapi"
            }
            for model in models
        ]
    }


def get_protocol_url(endpoint: ProviderEndpoint, client_protocol: str) -> Optional[Tuple[str, str]]:
    """获取端点URL和协议.
    
    Args:
        endpoint: 供应商端点
        client_protocol: 客户端协议
    
    Returns:
        (url, endpoint_protocol) or None
    """
    # 优先同协议
    if client_protocol == "anthropic" and endpoint.anthropic_url:
        return (anthropic_messages_url(endpoint.anthropic_url), "anthropic")
    
    if client_protocol == "openai" and endpoint.openai_url:
        return (openai_chat_completions_url(endpoint.openai_url), "openai")
    
    # 协议转换（如果需要）
    if client_protocol == "anthropic" and endpoint.openai_url:
        # Anthropic -> OpenAI
        return (openai_chat_completions_url(endpoint.openai_url), "openai")
    
    if client_protocol == "openai" and endpoint.anthropic_url:
        # OpenAI -> Anthropic
        return (anthropic_messages_url(endpoint.anthropic_url), "anthropic")
    
    return None


def build_headers(endpoint: ProviderEndpoint, protocol: str) -> dict[str, str]:
    """构建请求头."""
    headers = {
        "Content-Type": "application/json",
        **(endpoint.extra_headers or {})
    }
    
    # 添加认证
    if endpoint.api_key:
        if endpoint.api_key_header == "Authorization":
            headers["Authorization"] = f"Bearer {endpoint.api_key}"
        else:
            headers[endpoint.api_key_header] = endpoint.api_key
    
    # 协议特定头
    if protocol == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
    
    return headers


def normalize_anthropic_response(response_data: dict) -> dict:
    """Keep Anthropic responses friendly for clients that do not support thinking blocks."""
    content = response_data.get("content")
    if isinstance(content, list):
        filtered = [
            block for block in content
            if not (isinstance(block, dict) and block.get("type") == "thinking")
        ]
        if filtered:
            response_data = response_data.copy()
            response_data["content"] = filtered
    return response_data


async def execute_stream(
    url: str,
    endpoint: ProviderEndpoint,
    client_protocol: str,
    endpoint_protocol: str,
    body: dict
) -> AsyncGenerator[str, None]:
    """执行流式请求.
    
    Args:
        url: 请求URL
        endpoint: 供应商端点
        client_protocol: 客户端协议
        endpoint_protocol: 端点协议
        body: 请求体
    """
    needs_conversion = client_protocol != endpoint_protocol
    
    # 准备请求体（替换模型名）
    request_body = AnthropicAdapter.normalize_request(body)
    request_body["model"] = endpoint.provider_model
    
    logger.debug("sending_request",
                provider=endpoint.provider_name,
                client_protocol=client_protocol,
                endpoint_protocol=endpoint_protocol,
                needs_conversion=needs_conversion,
                platform_model=body.get("model"),
                provider_model=endpoint.provider_model)
    
    # 协议转换
    if needs_conversion:
        if client_protocol == "anthropic" and endpoint_protocol == "openai":
            request_body = AnthropicAdapter.to_openai(request_body)
        # TODO: 支持其他协议转换
    
    # 发送请求
    headers = build_headers(endpoint, endpoint_protocol)
    
    async with httpx.AsyncClient(timeout=300, trust_env=False) as client:
        try:
            async with client.stream("POST", url, headers=headers, json=request_body) as resp:
                # Check status before streaming
                if resp.status_code == 429:
                    error_msg = "Rate limit exceeded. Please try again later."
                    logger.warning("provider_rate_limited", provider=endpoint.provider_name)
                    yield f"data: {json.dumps({'type': 'error', 'error': {'type': 'rate_limit_error', 'message': error_msg}})}\n\n"
                    return
                
                if resp.status_code >= 400:
                    error_body = await resp.aread()
                    error_msg = f"Provider error {resp.status_code}: {error_body.decode()[:200]}"
                    logger.error("provider_error", status=resp.status_code, error=error_msg)
                    yield f"data: {json.dumps({'type': 'error', 'error': {'type': 'api_error', 'message': error_msg}})}\n\n"
                    return
                
                resp.raise_for_status()

                async for line in resp.aiter_lines():
                    # Preserve SSE boundaries. Clients rely on the blank line
                    # between events to parse message_delta/message_stop.
                    yield f"{line}\n"

        except httpx.HTTPStatusError as e:
            logger.error("http_error", status=e.response.status_code, error=str(e))
            error_msg = f"Provider error: {e.response.status_code}"
            if e.response.status_code == 429:
                error_msg = "Rate limit exceeded. Please try again in a few seconds."
            yield f"data: {json.dumps({'type': 'error', 'error': {'type': 'api_error', 'message': error_msg}})}\n\n"
        except Exception as e:
            logger.error("stream_error", error=str(e))
            yield f"data: {json.dumps({'type': 'error', 'error': {'type': 'api_error', 'message': str(e)}})}\n\n"


async def execute_sync(
    url: str,
    endpoint: ProviderEndpoint,
    client_protocol: str,
    endpoint_protocol: str,
    body: dict
) -> dict:
    """执行同步请求."""
    needs_conversion = client_protocol != endpoint_protocol
    
    # 准备请求体
    request_body = AnthropicAdapter.normalize_request(body)
    request_body["model"] = endpoint.provider_model
    
    # 协议转换
    if needs_conversion:
        if client_protocol == "anthropic" and endpoint_protocol == "openai":
            request_body = AnthropicAdapter.to_openai(request_body)
    
    # 发送请求
    headers = build_headers(endpoint, endpoint_protocol)
    
    try:
        async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
            resp = await client.post(url, headers=headers, json=request_body)
            
            if resp.status_code == 429:
                logger.warning("provider_rate_limited", provider=endpoint.provider_name)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Please try again later."
                )
            
            if resp.status_code >= 400:
                error_body = await resp.aread()
                logger.error("provider_error", status=resp.status_code, body=error_body.decode()[:200])
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Provider error {resp.status_code}"
                )
            
            resp.raise_for_status()
            response_data = resp.json()
    except httpx.HTTPStatusError as e:
        logger.error("http_error", status=e.response.status_code)
        if e.response.status_code == 429:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please try again in a few seconds."
            )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Provider error: {e.response.status_code}"
        )
    
    # 响应转换
    if needs_conversion:
        if client_protocol == "anthropic" and endpoint_protocol == "openai":
            # Convert OpenAI response to Anthropic format
            return AnthropicAdapter.from_openai(response_data)
    
    if "choices" in response_data:
        return AnthropicAdapter.from_openai(response_data)

    return normalize_anthropic_response(response_data)


@router.post("/v1/messages")
async def create_message(
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    """Create a message using ModelPool."""
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)
    
    # 解析请求
    body = await request.json()
    
    # Validate required fields
    if "model" not in body:
        logger.error("missing_model_field", body_keys=list(body.keys()))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required field: 'model'"
        )
    
    platform_model = body["model"]
    is_stream = body.get("stream", False)
    
    logger.info("anthropic_request_received",
               model=platform_model,
               stream=is_stream,
               has_messages="messages" in body)
    
    # 限流检查
    await rl.check(client_key, is_stream=is_stream)
    
    # 从内存获取ModelPool
    pool = get_model_pool()
    model_pool = pool.get_pool(platform_model)
    
    if not model_pool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Model not found: {platform_model}"
        )
    
    # 生成请求ID
    request_id = f"msg-{uuid.uuid4().hex[:24]}"
    start = time.monotonic()
    metrics = get_metrics_service()
    
    # 故障转移：尝试所有可用供应商
    excluded_providers: List[str] = []
    last_error: Optional[str] = None
    
    while True:
        # 选择供应商（排除已失败的）
        endpoint = model_pool.select_by_weight_ordered(excluded_providers)
        
        if not endpoint:
            # 所有供应商都失败了
            logger.error("all_providers_failed",
                        model=platform_model,
                        tried=excluded_providers,
                        last_error=last_error)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"All providers failed. Last error: {last_error}"
            )
        
        logger.info("provider_selected",
                   model=platform_model,
                   provider=endpoint.provider_name,
                   provider_model=endpoint.provider_model,
                   attempt=len(excluded_providers)+1)
        
        # 确定协议URL
        url_info = get_protocol_url(endpoint, CLIENT_PROTOCOL)
        if not url_info:
            logger.warning("provider_no_protocol",
                          provider=endpoint.provider_name)
            excluded_providers.append(endpoint.provider_id)
            last_error = f"Provider {endpoint.provider_name} doesn't support {CLIENT_PROTOCOL}"
            continue
        
        url, endpoint_protocol = url_info
        
        # 执行请求
        try:
            if is_stream:
                stream = execute_stream(
                    url=url,
                    endpoint=endpoint,
                    client_protocol=CLIENT_PROTOCOL,
                    endpoint_protocol=endpoint_protocol,
                    body=body
                )
                
                # 包装流以支持故障转移
                async def wrapped_stream_with_failover():
                    nonlocal excluded_providers, last_error
                    stream_ok = True
                    error_occurred = False
                    
                    try:
                        async for line in stream:
                            # 检查是否是错误事件
                            if line.startswith("data: "):
                                try:
                                    data = json.loads(line[6:])
                                    if data.get("type") == "error":
                                        error_info = data.get("error", {})
                                        error_type = error_info.get("type", "")
                                        
                                        # 速率限制或认证错误时切换到下一个供应商
                                        if error_type in ["rate_limit_error"] or \
                                           error_info.get("message", "").startswith("Provider error"):
                                            error_occurred = True
                                            last_error = error_info.get("message", "Unknown error")
                                            # 不yield这个错误，而是尝试下一个供应商
                                            return
                                except:
                                    pass
                            yield line
                            
                    except Exception as e:
                        stream_ok = False
                        error_occurred = True
                        last_error = str(e)
                        logger.error("stream_error", error=str(e), request_id=request_id)
                    finally:
                        if error_occurred:
                            # 标记这个供应商失败
                            excluded_providers.append(endpoint.provider_id)
                        
                        # 记录指标
                        latency_ms = int((time.monotonic() - start) * 1000)
                        metrics.record(RequestLogCreate(
                            request_id=request_id,
                            provider_id=endpoint.provider_id,
                            app_type="claude",
                            model=platform_model,
                            request_model=endpoint.provider_model,
                            is_streaming=True,
                            latency_ms=latency_ms,
                            status_code=200 if stream_ok else 502,
                            client_ip=client_key,
                        ))
                
                # 尝试执行流
                # 注意：这里需要更复杂的逻辑来支持流的中断和重试
                # 简化版本：直接返回流，错误时抛出异常
                return StreamingResponse(
                    wrapped_stream_with_failover(),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "X-Request-Id": request_id,
                    },
                )
            
            else:
                # 同步请求
                response = await execute_sync(
                    url=url,
                    endpoint=endpoint,
                    client_protocol=CLIENT_PROTOCOL,
                    endpoint_protocol=endpoint_protocol,
                    body=body
                )
                
                # 成功！记录指标并返回
                latency_ms = int((time.monotonic() - start) * 1000)
                usage = response.get("usage", {}) or {}
                token_usage = TokenUsage(
                    input_tokens=usage.get("input_tokens", 0),
                    output_tokens=usage.get("output_tokens", 0),
                    cache_read_tokens=usage.get("cache_read_input_tokens", 0),
                    cache_creation_tokens=usage.get("cache_creation_input_tokens", 0),
                )
                costs = await get_cost_service().calculate(platform_model, token_usage)
                metrics.record(RequestLogCreate(
                    request_id=request_id,
                    provider_id=endpoint.provider_id,
                    api_key_id=principal.key_id,
                    user_id=principal.user_id,
                    app_type="claude",
                    model=platform_model,
                    request_model=endpoint.provider_model,
                    input_tokens=token_usage.input_tokens,
                    output_tokens=token_usage.output_tokens,
                    cache_read_tokens=token_usage.cache_read_tokens,
                    cache_creation_tokens=token_usage.cache_creation_tokens,
                    input_cost_usd=costs.get("input_cost_usd", "0"),
                    output_cost_usd=costs.get("output_cost_usd", "0"),
                    cache_read_cost_usd=costs.get("cache_read_cost_usd", "0"),
                    cache_creation_cost_usd=costs.get("cache_creation_cost_usd", "0"),
                    total_cost_usd=costs.get("total_cost_usd", "0"),
                    is_streaming=False,
                    latency_ms=latency_ms,
                    status_code=200,
                    client_ip=client_key,
                ))
                
                return response
                
        except httpx.HTTPStatusError as e:
            # HTTP 错误 - 标记供应商失败并继续
            logger.warning("provider_failed",
                          provider=endpoint.provider_name,
                          status=e.response.status_code,
                          error=str(e))
            
            excluded_providers.append(endpoint.provider_id)
            last_error = f"Provider {endpoint.provider_name} error {e.response.status_code}"
            
            # 记录失败指标
            latency_ms = int((time.monotonic() - start) * 1000)
            metrics.record(RequestLogCreate(
                request_id=request_id,
                provider_id=endpoint.provider_id,
                app_type="claude",
                model=platform_model,
                request_model=endpoint.provider_model,
                is_streaming=is_stream,
                latency_ms=latency_ms,
                status_code=e.response.status_code,
                client_ip=client_key,
            ))
            
            # 继续循环，尝试下一个供应商
            continue
            
        except Exception as e:
            # 其他错误
            logger.error("provider_exception",
                        provider=endpoint.provider_name,
                        error=str(e))
            
            excluded_providers.append(endpoint.provider_id)
            last_error = str(e)
            
            # 继续循环，尝试下一个供应商
            continue
    
    # 如果所有供应商都失败了，抛出最终错误
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"All providers failed. Last error: {last_error}"
    )
