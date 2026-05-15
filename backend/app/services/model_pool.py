"""Model Pool Service - 内存缓存的模型-供应商映射池."""
from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Any

from app.core.logger import get_logger
from app.db.engine import get_session

logger = get_logger(__name__)


def _coerce_headers(value: Any) -> Dict[str, str]:
    if not value:
        return {}
    if isinstance(value, dict):
        return {str(k): str(v) for k, v in value.items()}
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items()}
    return {}


@dataclass
class ProviderEndpoint:
    """供应商端点信息."""
    provider_id: str
    provider_name: str
    provider_model: str           # 映射后的模型名
    anthropic_url: Optional[str] = None
    openai_url: Optional[str] = None
    gemini_url: Optional[str] = None
    weight: int = 100
    api_key: Optional[str] = None
    api_key_header: str = "Authorization"
    extra_headers: Optional[Dict[str, str]] = field(default_factory=dict)


@dataclass
class ModelPoolEntry:
    """单个模型的供应商池."""
    model_name: str
    endpoints: List[ProviderEndpoint] = field(default_factory=list)
    weight_ranges: List[Tuple[int, int]] = field(default_factory=list)  # [(0,100), (100,180)]
    total_weight: int = 0
    
    def add_endpoint(self, endpoint: ProviderEndpoint) -> None:
        """添加端点并计算权重范围."""
        start = self.total_weight
        end = start + endpoint.weight
        self.weight_ranges.append((start, end))
        self.total_weight = end
        self.endpoints.append(endpoint)
        
        logger.debug("endpoint_added", 
                    model=self.model_name, 
                    provider=endpoint.provider_name,
                    weight=endpoint.weight,
                    range=f"[{start}, {end})")
    
    def select_by_random(self) -> Optional[ProviderEndpoint]:
        """随机选择供应商（雨露均沾）.
        
        算法: 根据权重区间随机选择
        - 权重100的占100个数字区间
        - 权重80的占80个数字区间
        - 总权重180，随机数落在哪个区间就选哪个
        """
        if not self.endpoints:
            return None
        
        if len(self.endpoints) == 1:
            return self.endpoints[0]
        
        # 随机数落在哪个权重区间
        r = random.randint(0, self.total_weight - 1)
        
        for i, (start, end) in enumerate(self.weight_ranges):
            if start <= r < end:
                return self.endpoints[i]
        
        # 兜底返回最后一个
        return self.endpoints[-1]
    
    def get_all_endpoints(self) -> List[ProviderEndpoint]:
        """获取所有端点（用于故障转移）."""
        return self.endpoints.copy()
    
    def select_by_weight_ordered(self, exclude: List[str] = None) -> Optional[ProviderEndpoint]:
        """按权重排序选择（排除指定供应商）.
        
        Args:
            exclude: 要排除的供应商ID列表
        
        Returns:
            ProviderEndpoint or None
        """
        exclude_set = set(exclude or [])
        
        # 过滤可用供应商
        available = [ep for ep in self.endpoints if ep.provider_id not in exclude_set]
        
        if not available:
            return None
        
        if len(available) == 1:
            return available[0]
        
        # 按权重排序，权重高的优先
        available.sort(key=lambda x: x.weight, reverse=True)
        
        # 使用权重随机选择
        weights = [ep.weight for ep in available]
        total = sum(weights)
        r = random.randint(0, total - 1)
        
        cumulative = 0
        for ep in available:
            cumulative += ep.weight
            if r < cumulative:
                return ep
        
        return available[-1]
    
    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息."""
        return {
            "model": self.model_name,
            "endpoints_count": len(self.endpoints),
            "total_weight": self.total_weight,
            "endpoints": [
                {
                    "provider_id": ep.provider_id,
                    "provider_name": ep.provider_name,
                    "provider_model": ep.provider_model,
                    "weight": ep.weight,
                    "weight_range": f"[{self.weight_ranges[i][0]}, {self.weight_ranges[i][1]})"
                }
                for i, ep in enumerate(self.endpoints)
            ]
        }


class ModelPool:
    """全局模型池 - 内存缓存."""
    
    def __init__(self) -> None:
        # model_name -> ModelPoolEntry
        self._pools: Dict[str, ModelPoolEntry] = {}
        self._lock = asyncio.Lock()
        self._initialized = False
    
    async def load_from_db(self) -> None:
        """从数据库加载所有模型-供应商映射.
        
        启动时执行一次，加载到内存。
        """
        from sqlmodel import select
        
        logger.info("model_pool_loading_started")
        
        async with get_session() as session:
            # 查询模型-供应商映射
            # 注意：这里假设有一个 model_provider_mapping 表
            # 如果没有，需要从现有表结构中提取
            stmt = """
            SELECT 
                p.id as provider_id,
                p.name as provider_name,
                p.api_key,
                p.api_key_header,
                p.base_url,
                p.headers as extra_headers,
                p.weight as provider_weight,
                p.supported_models,
                p.provider_type,
                -- 模型映射信息（如果有单独的表）
                COALESCE(mapped.platform_model, model.value) as platform_model,
                COALESCE(mapped.provider_model, model.value) as provider_model,
                p.weight as effective_weight
            FROM providers p
            LEFT JOIN json_each(p.supported_models) as model
            LEFT JOIN model_mappings mapped ON 
                mapped.provider_id = p.id 
                AND mapped.platform_model = model.value
            WHERE p.is_enabled = TRUE
            ORDER BY platform_model, effective_weight DESC
            """
            
            try:
                from sqlalchemy import text
                result = await session.execute(text(stmt))
                rows = result.fetchall()
            except Exception as e:
                # 如果上面的SQL失败，使用简单版本
                logger.warning("complex_query_failed", error=str(e))
                rows = await self._load_simple(session)
        
        # 构建内存池
        async with self._lock:
            self._pools.clear()
            
            for row in rows:
                # Handle both dict and row objects
                if isinstance(row, dict):
                    platform_model = row.get("platform_model")
                    supported_models = row.get("supported_models", [])
                    model_name = platform_model or (supported_models[0] if supported_models else None)
                else:
                    model_name = row.platform_model or (row.supported_models[0] if row.supported_models else None)
                
                if not model_name:
                    continue
                
                if model_name not in self._pools:
                    self._pools[model_name] = ModelPoolEntry(model_name=model_name)
                
                entry = self._pools[model_name]
                
                # 确定各协议的URL
                anthropic_url = None
                openai_url = None
                gemini_url = None
                
                # Handle both dict and row objects
                if isinstance(row, dict):
                    base_url = row.get("base_url", "")
                    provider_id = row.get("provider_id", "")
                    provider_name = row.get("provider_name", "")
                    api_key = row.get("api_key")
                    api_key_header = row.get("api_key_header", "Authorization")
                    extra_headers = _coerce_headers(row.get("extra_headers", {}))
                    provider_weight = row.get("provider_weight", 100)
                    provider_type = row.get("provider_type")
                    provider_model = row.get("provider_model")
                    effective_weight = row.get("effective_weight")
                else:
                    base_url = row.base_url or ""
                    provider_id = row.provider_id
                    provider_name = row.provider_name
                    api_key = row.api_key
                    api_key_header = row.api_key_header
                    extra_headers = _coerce_headers(row.extra_headers if hasattr(row, "extra_headers") else {})
                    provider_weight = row.provider_weight
                    provider_type = row.provider_type if hasattr(row, "provider_type") else None
                    provider_model = row.provider_model if hasattr(row, "provider_model") else None
                    effective_weight = row.effective_weight if hasattr(row, "effective_weight") else None
                
                if base_url:
                    # 根据 provider_type 或 URL 路径判断
                    provider_type_value = (provider_type or "").lower()
                    base_url_lower = base_url.lower()
                    if provider_type_value == "anthropic" or "anthropic" in base_url_lower:
                        anthropic_url = base_url.rstrip("/")
                    elif provider_type_value in {"openai", "openai_compatible", "azure"}:
                        openai_url = base_url.rstrip("/")
                    elif provider_type_value == "gemini" or "gemini" in base_url_lower:
                        gemini_url = base_url.rstrip("/")
                    elif "openai" in base_url_lower or "v1/chat" in base_url_lower:
                        openai_url = base_url.rstrip("/")
                    else:
                        # 默认假设为OpenAI兼容
                        openai_url = base_url.rstrip("/")
                
                endpoint = ProviderEndpoint(
                    provider_id=provider_id,
                    provider_name=provider_name,
                    provider_model=provider_model or model_name,
                    anthropic_url=anthropic_url,
                    openai_url=openai_url,
                    gemini_url=gemini_url,
                    weight=effective_weight or provider_weight or 100,
                    api_key=api_key,
                    api_key_header=api_key_header or "Authorization",
                    extra_headers=extra_headers
                )
                
                entry.add_endpoint(endpoint)
            
            self._initialized = True
        
        logger.info("model_pool_loaded", 
                   models=len(self._pools),
                   total_mappings=len(rows))
    
    async def _load_simple(self, session) -> List[Any]:
        """简单加载方式 - 从providers表直接读取."""
        from sqlmodel import select
        from app.models.provider import Provider
        
        stmt = select(Provider).where(Provider.is_enabled == True)
        result = await session.exec(stmt)
        providers = result.all()
        
        rows = []
        for provider in providers:
            for model in (provider.supported_models or []):
                rows.append({
                    "provider_id": provider.id,
                    "provider_name": provider.name,
                    "api_key": provider.api_key,
                    "api_key_header": provider.api_key_header,
                    "base_url": provider.base_url,
                    "extra_headers": _coerce_headers(provider.headers),
                    "provider_weight": provider.weight,
                    "supported_models": [model],
                    "provider_type": provider.provider_type,
                    "platform_model": model,
                    "provider_model": model,  # 暂时使用相同名称
                    "effective_weight": provider.weight
                })
        
        return rows
    
    def get_pool(self, model_name: str) -> Optional[ModelPoolEntry]:
        """获取模型的供应商池.
        
        Args:
            model_name: 平台模型名称，如 "kimi-k2.5"
        
        Returns:
            ModelPoolEntry or None
        """
        return self._pools.get(model_name)
    
    def select_provider(self, model_name: str) -> Optional[ProviderEndpoint]:
        """为指定模型选择供应商.
        
        快捷方法：获取池 + 随机选择
        
        Args:
            model_name: 平台模型名称
        
        Returns:
            ProviderEndpoint or None
        """
        pool = self.get_pool(model_name)
        if not pool:
            return None
        return pool.select_by_random()
    
    async def reload_model(self, model_name: str) -> None:
        """热更新单个模型的配置.
        
        当管理员修改某个模型的映射时调用。
        """
        logger.info("model_pool_reloading", model=model_name)
        
        # 重新加载该模型
        from sqlmodel import select
        from sqlalchemy import text
        
        async with get_session() as session:
            stmt = """
            SELECT 
                p.id as provider_id,
                p.name as provider_name,
                p.api_key,
                p.api_key_header,
                p.base_url,
                p.headers as extra_headers,
                p.weight as provider_weight,
                p.provider_type,
                COALESCE(mapped.platform_model, ?) as platform_model,
                COALESCE(mapped.provider_model, ?) as provider_model,
                p.weight as effective_weight
            FROM providers p
            LEFT JOIN model_mappings mapped ON 
                mapped.provider_id = p.id 
                AND mapped.platform_model = ?
            WHERE p.is_enabled = TRUE
              AND (
                ? IN (SELECT value FROM json_each(p.supported_models))
                OR mapped.platform_model = ?
              )
            """
            
            try:
                result = await session.execute(
                    text(stmt),
                    {
                        "model": model_name,
                        "platform_model": model_name,
                        "provider_model": model_name,
                        "supported": model_name,
                        "mapped": model_name
                    }
                )
                rows = result.fetchall()
            except Exception as e:
                logger.error("reload_query_failed", error=str(e))
                return
        
        async with self._lock:
            # 删除旧配置
            if model_name in self._pools:
                del self._pools[model_name]
            
            # 重新构建
            entry = ModelPoolEntry(model_name=model_name)
            for row in rows:
                base_url = row.base_url or ""
                anthropic_url = None
                openai_url = None
                
                provider_type = (row.provider_type or "").lower() if hasattr(row, "provider_type") else ""
                if provider_type == "anthropic" or "anthropic" in base_url.lower():
                    anthropic_url = base_url.rstrip("/")
                else:
                    openai_url = base_url.rstrip("/")
                
                endpoint = ProviderEndpoint(
                    provider_id=row.provider_id,
                    provider_name=row.provider_name,
                    provider_model=row.provider_model or model_name,
                    anthropic_url=anthropic_url,
                    openai_url=openai_url,
                    weight=row.effective_weight or 100,
                    api_key=row.api_key,
                    api_key_header=row.api_key_header or "Authorization",
                    extra_headers=row.extra_headers if row.extra_headers else {}
                )
                entry.add_endpoint(endpoint)
            
            if entry.endpoints:
                self._pools[model_name] = entry
        
        logger.info("model_pool_reloaded", model=model_name, endpoints=len(rows))
    
    def get_all_models(self) -> List[str]:
        """获取所有支持的模型列表."""
        return list(self._pools.keys())
    
    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息."""
        return {
            "total_models": len(self._pools),
            "models": {
                name: pool.get_stats()
                for name, pool in self._pools.items()
            }
        }
    
    def is_initialized(self) -> bool:
        """检查是否已初始化."""
        return self._initialized


# 全局单例
_model_pool: Optional[ModelPool] = None


def get_model_pool() -> ModelPool:
    """获取全局ModelPool实例.
    
    必须在 init_model_pool() 之后调用。
    """
    if _model_pool is None:
        raise RuntimeError("ModelPool not initialized. Call init_model_pool() first.")
    return _model_pool


async def init_model_pool() -> ModelPool:
    """初始化全局ModelPool.
    
    在应用启动时调用，加载所有模型-供应商映射到内存。
    """
    global _model_pool
    _model_pool = ModelPool()
    await _model_pool.load_from_db()
    return _model_pool


async def reload_model_pool(model_name: Optional[str] = None) -> None:
    """热更新ModelPool.
    
    Args:
        model_name: 指定要更新的模型，None表示更新所有
    """
    pool = get_model_pool()
    
    if model_name:
        await pool.reload_model(model_name)
    else:
        # 重新加载所有
        await pool.load_from_db()
