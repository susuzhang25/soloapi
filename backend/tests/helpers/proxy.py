from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass
from decimal import Decimal
from unittest.mock import MagicMock, patch


@dataclass
class ProxyPostCall:
    url: str
    headers: dict
    body: dict
    timeout: object


_fake_key_counter = itertools.count(1)


def fake_api_key(*, balance: Decimal = Decimal("100.00"), key_id: str | None = None):
    """Build a minimal mock ApiKey + User."""
    if key_id is None:
        key_id = f"fake-key-id-{next(_fake_key_counter)}"
    user = MagicMock()
    user.id = f"user-{key_id}"
    user.pk = f"user-{key_id}"
    user.balance = balance
    key = MagicMock()
    key.id = key_id
    key.pk = key_id
    key.user = user
    key.daily_limit_usd = None
    key.rate_limit_per_minute = 0
    return key


def auth_ok(fake_key=None):
    """Patch proxy authentication to return a valid API key."""
    if fake_key is None:
        fake_key = fake_api_key()

    def _mock_auth(request):
        return fake_key, None

    return patch("gateway.proxy._authenticate", side_effect=_mock_auth)


def post_mock(response_dict, status=200, latency_ms: float = 0.0, calls: list[ProxyPostCall] | None = None):
    """Return an async _post_json mock that validates and records proxy calls."""

    async def _mock(url, headers, body, timeout):
        assert isinstance(url, str) and url
        assert isinstance(headers, dict)
        assert isinstance(body, dict)
        assert timeout is not None
        if calls is not None:
            calls.append(ProxyPostCall(url=url, headers=headers, body=body, timeout=timeout))
        if latency_ms:
            await asyncio.sleep(latency_ms / 1000.0)
        return status, response_dict

    return _mock


def no_billing():
    """Suppress background billing work during proxy routing tests."""
    return patch("gateway.proxy._record_and_bill", return_value=None)


async def ensure_pricing(*model_ids: str):
    from apps.products.models import ModelPricing

    for model_id in model_ids:
        await ModelPricing.objects.aupdate_or_create(
            model_id=model_id,
            defaults={"display_name": model_id, "is_active": True},
        )
