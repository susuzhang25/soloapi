from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from gateway.services.redis_client import safe_delete, safe_expire, safe_get, safe_incrbyfloat, safe_setnx


class QuotaStateService:
    DAY_TTL_SECONDS = 2 * 24 * 60 * 60
    MONTH_TTL_SECONDS = 40 * 24 * 60 * 60

    @classmethod
    def _day_key(cls, provider_id: str, when=None) -> str:
        current = when or timezone.now()
        return f"gateway:quota:{provider_id}:day:{current.strftime('%Y%m%d')}"

    @classmethod
    def _month_key(cls, provider_id: str, when=None) -> str:
        current = when or timezone.now()
        return f"gateway:quota:{provider_id}:month:{current.strftime('%Y%m')}"

    @classmethod
    def _aggregate_day(cls, provider) -> Decimal:
        from django.db.models import Sum
        from gateway.models import RequestLog

        now_dt = timezone.now()
        day_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return (
            RequestLog.objects.filter(
                provider=provider,
                created_at__gte=day_start,
                status_code__lt=500,
            ).aggregate(total=Sum("total_cost_usd"))["total"]
            or Decimal("0")
        )

    @classmethod
    def _aggregate_month(cls, provider) -> Decimal:
        from django.db.models import Sum
        from gateway.models import RequestLog

        now_dt = timezone.now()
        month_start = now_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return (
            RequestLog.objects.filter(
                provider=provider,
                created_at__gte=month_start,
                status_code__lt=500,
            ).aggregate(total=Sum("total_cost_usd"))["total"]
            or Decimal("0")
        )

    @classmethod
    def _get_or_init(cls, key: str, aggregate_value: Decimal, ttl_seconds: int) -> Decimal:
        raw = safe_get(key)
        if raw is not None:
            try:
                return Decimal(str(raw))
            except Exception:
                pass

        if safe_setnx(key, str(aggregate_value), ex=ttl_seconds):
            return aggregate_value

        raw = safe_get(key)
        if raw is not None:
            try:
                return Decimal(str(raw))
            except Exception:
                pass
        return aggregate_value

    @classmethod
    def is_over_quota(cls, provider) -> bool:
        if not provider.limit_daily_usd and not provider.limit_monthly_usd:
            return False

        provider_id = str(provider.id)
        if provider.limit_daily_usd:
            daily_spend = cls._get_or_init(
                cls._day_key(provider_id),
                cls._aggregate_day(provider),
                cls.DAY_TTL_SECONDS,
            )
            if daily_spend >= provider.limit_daily_usd:
                return True

        if provider.limit_monthly_usd:
            monthly_spend = cls._get_or_init(
                cls._month_key(provider_id),
                cls._aggregate_month(provider),
                cls.MONTH_TTL_SECONDS,
            )
            if monthly_spend >= provider.limit_monthly_usd:
                return True

        return False

    @classmethod
    def record_usage(cls, provider_id: str | None, total_cost: Decimal, when=None) -> None:
        if not provider_id or total_cost <= Decimal("0"):
            return

        current = when or timezone.now()
        day_key = cls._day_key(provider_id, when=current)
        month_key = cls._month_key(provider_id, when=current)
        safe_incrbyfloat(day_key, float(total_cost))
        safe_incrbyfloat(month_key, float(total_cost))
        safe_expire(day_key, cls.DAY_TTL_SECONDS)
        safe_expire(month_key, cls.MONTH_TTL_SECONDS)

    @classmethod
    def invalidate(cls, provider_id: str | None) -> None:
        if not provider_id:
            return
        safe_delete(cls._day_key(provider_id), cls._month_key(provider_id))
