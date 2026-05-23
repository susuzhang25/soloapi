from __future__ import annotations

import re
from fnmatch import fnmatchcase

from django.db.models import Q, QuerySet
from django.utils import timezone

from gateway.models import UserRequestQuota


_SCOPE_RE = re.compile(r"^[a-z0-9][a-z0-9._:/+\-*]*(,[a-z0-9][a-z0-9._:/+\-*]*)*$")


def normalize_model_scope(scope: str) -> str:
    """Normalize and validate a comma-separated model scope list."""
    value = ",".join(part.strip().lower() for part in (scope or "").split(",") if part.strip())
    if not value:
        raise ValueError("model_scope is required")
    if len(value) > 200:
        raise ValueError("model_scope is too long")
    if not _SCOPE_RE.fullmatch(value):
        raise ValueError("model_scope contains unsupported characters")
    return value


def model_scope_matches(scope: str, model: str) -> bool:
    model_value = (model or "").lower()
    for item in (scope or "").split(","):
        pattern = item.strip().lower()
        if pattern and (pattern == "*" or pattern == model_value or fnmatchcase(model_value, pattern)):
            return True
    return False


def expire_stale_quotas(*, user_id: str | None = None) -> int:
    now = timezone.now()
    quotas = UserRequestQuota.objects.filter(status="active", expires_at__isnull=False, expires_at__lte=now)
    if user_id:
        quotas = quotas.filter(user_id=user_id)
    return quotas.update(status="expired", updated_at=now)


def active_quota_queryset(user_id: str | None, *, lock: bool = False) -> QuerySet[UserRequestQuota]:
    now = timezone.now()
    quotas = UserRequestQuota.objects.filter(user_id=user_id, status="active", remaining_count__gt=0)
    quotas = quotas.filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
    quotas = quotas.filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
    if lock:
        quotas = quotas.select_for_update()
    return quotas


def has_usable_request_quota(user_id: str | None, model: str) -> bool:
    if not user_id:
        return False
    expire_stale_quotas(user_id=user_id)
    quotas = active_quota_queryset(user_id).only("model_scope")
    return any(model_scope_matches(quota.model_scope, model) for quota in quotas)
