"""
模型级健康检查服务

对每个供应商的每个 supported_models 发送轻量探测请求（"Say pong"，max_tokens=5），
结果写入 provider_model_health 表。

调用频率：
  - 默认后台循环每 model_health_check_interval 秒（默认 300）检查一次全量
  - 支持 per-provider config JSON 覆盖：{"model_health_check_interval": 120}
  - 管理 API 可随时触发立即检查
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

from sqlalchemy import text

from app.core.config import get_settings
from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.request_log import Message, UnifiedRequest

logger = get_logger(__name__)

_instance: Optional["ModelHealthService"] = None


def get_model_health_service() -> "ModelHealthService":
    global _instance
    if _instance is None:
        raise RuntimeError("ModelHealthService not initialized")
    return _instance


def init_model_health_service() -> "ModelHealthService":
    global _instance
    _instance = ModelHealthService()
    return _instance


# ─────────────────────────────────────────────────────────────────────────────

class ModelHealthService:
    """
    检查各供应商每个模型是否可用，结果持久化到 provider_model_health 表。
    """

    def __init__(self) -> None:
        pass

    # ── 公共接口 ──────────────────────────────────────────────────────────────

    async def check_all(self, triggered_by: str = "auto") -> dict:
        """检查所有启用供应商的全部模型，返回汇总结果"""
        from app.services.provider_pool import get_pool

        pool = get_pool()
        providers = await pool.get_all_providers()

        total_ok = 0
        total_fail = 0
        results: list[dict] = []

        tasks = [
            self._check_provider_models(p.id, triggered_by)
            for p in providers
            if p.is_enabled and p.supported_models
        ]
        provider_results = await asyncio.gather(*tasks, return_exceptions=True)

        for p, res in zip(
            [p for p in providers if p.is_enabled and p.supported_models],
            provider_results,
        ):
            if isinstance(res, Exception):
                logger.warning("model_health_check_provider_error", provider_id=p.id, error=str(res))
                continue
            ok = sum(1 for v in res.values() if v["healthy"])
            fail = len(res) - ok
            total_ok += ok
            total_fail += fail
            results.append({"provider_id": p.id, "ok": ok, "fail": fail})

        logger.info(
            "model_health_check_all_done",
            total_ok=total_ok,
            total_fail=total_fail,
            providers=len(results),
        )
        return {"total_ok": total_ok, "total_fail": total_fail, "providers": results}

    async def check_provider(self, provider_id: str, triggered_by: str = "manual") -> dict:
        """检查单个供应商的所有模型，返回 {model_id: {...}} 字典"""
        from app.services.provider_pool import get_pool

        pool = get_pool()
        provider = await pool.get_provider(provider_id)
        if not provider:
            raise ValueError(f"Provider not found: {provider_id}")
        if not provider.supported_models:
            return {}

        return await self._check_provider_models(provider_id, triggered_by)

    async def get_health(self, provider_id: Optional[str] = None) -> list[dict]:
        """查询数据库中最新的模型健康状态"""
        if provider_id:
            sql = text(
                "SELECT * FROM provider_model_health WHERE provider_id = :provider_id"
                " ORDER BY provider_id, model_id"
            )
            params: dict = {"provider_id": provider_id}
        else:
            sql = text("SELECT * FROM provider_model_health ORDER BY provider_id, model_id")
            params = {}

        async with get_session() as session:
            result = await session.execute(sql, params)
            rows = result.mappings().all()
        return [dict(r) for r in rows]

    async def get_broken(self) -> list[dict]:
        """只返回 is_healthy=0 的记录"""
        sql = text(
            "SELECT * FROM provider_model_health"
            " WHERE is_healthy = 0"
            " ORDER BY provider_id, model_id"
        )
        async with get_session() as session:
            result = await session.execute(sql)
            rows = result.mappings().all()
        return [dict(r) for r in rows]

    # ── 后台循环 ──────────────────────────────────────────────────────────────

    async def run_loop(self) -> None:
        """后台定期检查循环，启动时立即做一次全量检查"""
        settings = get_settings()
        default_interval = settings.model_health_check_interval

        # 服务启动后稍等 30 秒再做首次检查，避免和 provider pool 初始化竞争
        await asyncio.sleep(30)

        while True:
            try:
                await self.check_all(triggered_by="auto")
            except Exception as e:
                logger.warning("model_health_loop_error", error=str(e))

            await asyncio.sleep(default_interval)

    # ── 内部实现 ──────────────────────────────────────────────────────────────

    async def _check_provider_models(
        self, provider_id: str, triggered_by: str
    ) -> dict[str, dict]:
        """对单个供应商的所有模型并发探测，写库并返回结果"""
        from app.services.provider_pool import get_pool

        pool = get_pool()
        provider = await pool.get_provider(provider_id)
        if not provider:
            return {}

        # 支持 per-provider 超时覆盖
        settings = get_settings()
        timeout = provider.config.get("model_health_check_timeout", settings.model_health_check_timeout)

        results: dict[str, dict] = {}
        tasks = {
            model: self._probe_model(provider_id, model, timeout)
            for model in provider.supported_models
        }

        probe_results = await asyncio.gather(*tasks.values(), return_exceptions=True)
        for model, probe in zip(tasks.keys(), probe_results):
            if isinstance(probe, Exception):
                results[model] = {"healthy": False, "latency_ms": 0, "error": str(probe)}
            else:
                results[model] = probe

        # 批量写入数据库
        now = int(time.time())
        upsert_sql = text("""
            INSERT INTO provider_model_health
                (provider_id, model_id, is_healthy, error_message, latency_ms, last_check_at, checked_by)
            VALUES (:provider_id, :model_id, :is_healthy, :error_message, :latency_ms, :last_check_at, :checked_by)
            ON CONFLICT(provider_id, model_id) DO UPDATE SET
                is_healthy    = excluded.is_healthy,
                error_message = excluded.error_message,
                latency_ms    = excluded.latency_ms,
                last_check_at = excluded.last_check_at,
                checked_by    = excluded.checked_by
        """)
        async with get_session() as session:
            for model, v in results.items():
                await session.execute(upsert_sql, {
                    "provider_id": provider_id,
                    "model_id": model,
                    "is_healthy": 1 if v["healthy"] else 0,
                    "error_message": v.get("error"),
                    "latency_ms": v.get("latency_ms"),
                    "last_check_at": now,
                    "checked_by": triggered_by,
                })
            await session.commit()

        # 日志摘要
        ok_count = sum(1 for v in results.values() if v["healthy"])
        logger.info(
            "model_health_checked",
            provider_id=provider_id,
            total=len(results),
            ok=ok_count,
            fail=len(results) - ok_count,
            triggered_by=triggered_by,
        )
        return results

    async def _probe_model(
        self, provider_id: str, model: str, timeout: int
    ) -> dict:
        """向指定模型发送极简测试请求，返回 {healthy, latency_ms, error}"""
        from app.services.provider_pool import get_pool

        pool = get_pool()

        req = UnifiedRequest(
            model=model,
            messages=[Message(role="user", content="Say pong")],
            max_tokens=5,
            stream=False,
        )

        start = time.monotonic()
        try:
            # 直接调用指定 provider，不走故障转移
            await asyncio.wait_for(
                pool.execute(req, provider_id=provider_id),
                timeout=timeout,
            )
            latency_ms = int((time.monotonic() - start) * 1000)
            return {"healthy": True, "latency_ms": latency_ms, "error": None}
        except asyncio.TimeoutError:
            return {"healthy": False, "latency_ms": timeout * 1000, "error": "timeout"}
        except Exception as e:
            latency_ms = int((time.monotonic() - start) * 1000)
            return {"healthy": False, "latency_ms": latency_ms, "error": str(e)}

    # ── 数据库初始化（确保旧库兼容）────────────────────────────────────────────

    async def ensure_table(self) -> None:
        """幂等建表，兼容已存在的旧数据库（表由 create_all_tables 管理）"""
        pass  # Tables are now managed by SQLModel metadata via create_all_tables()
