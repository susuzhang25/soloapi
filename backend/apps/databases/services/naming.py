from __future__ import annotations

import hashlib
import re

from apps.databases.models import ProductDatabase

MAX_IDENTIFIER_LENGTH = 63


def normalize_database_slug(value: str) -> str:
    slug = (value or "").strip().lower().replace("-", "_")
    slug = re.sub(r"[^a-z0-9_]+", "_", slug)
    slug = re.sub(r"_+", "_", slug).strip("_")
    if not slug:
        slug = "product"
    if slug[0].isdigit():
        slug = f"db_{slug}"
    return slug


def truncate_identifier(value: str, *, max_length: int = MAX_IDENTIFIER_LENGTH) -> str:
    if len(value) <= max_length:
        return value
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:6]
    prefix_length = max_length - len(digest) - 1
    return f"{value[:prefix_length].rstrip('_')}_{digest}"


def default_database_name(workspace_id: str, product_slug: str) -> str:
    raw = f"ws_{workspace_id}_{normalize_database_slug(product_slug)}"
    return truncate_identifier(raw)


def unique_database_name(workspace_id: str, product_slug: str) -> str:
    base = default_database_name(workspace_id, product_slug)
    if not ProductDatabase.objects.filter(workspace_id=workspace_id, name=base).exists():
        return base
    for index in range(1, 1000):
        digest = hashlib.sha1(f"{base}:{index}".encode()).hexdigest()[:4]
        suffix = f"_{digest}"
        candidate = truncate_identifier(base[: MAX_IDENTIFIER_LENGTH - len(suffix)] + suffix)
        if not ProductDatabase.objects.filter(workspace_id=workspace_id, name=candidate).exists():
            return candidate
    raise ValueError("Unable to generate a unique database name")


def docker_safe_name(value: str) -> str:
    name = re.sub(r"[^a-zA-Z0-9_.-]+", "-", value).strip(".-")
    return name[:128] or "soloapi-db"
