from __future__ import annotations

import hashlib
import hmac

from django.conf import settings


def api_key_digest(raw_key: str) -> str:
    secret = str(getattr(settings, "SECRET_KEY", "") or "").encode("utf-8")
    return hmac.new(secret, raw_key.encode("utf-8"), hashlib.sha256).hexdigest()


def legacy_api_key_digest(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8"), usedforsecurity=False).hexdigest()


def api_key_digest_candidates(raw_key: str) -> list[str]:
    current = api_key_digest(raw_key)
    legacy = legacy_api_key_digest(raw_key)
    return [current] if current == legacy else [current, legacy]
