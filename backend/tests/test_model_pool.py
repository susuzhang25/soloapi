"""Unit tests for the ModelPool DB → memory loader."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.engine import (  # noqa: E402
    create_all_tables,
    dispose_engine,
    get_session,
    init_engine,
)
from app.models.model_mapping import ModelMapping  # noqa: E402
from app.models.provider import Provider  # noqa: E402
from app.services.model_pool import ModelPool  # noqa: E402


@pytest.fixture
def db():
    """Spin up an in-memory DB and tear it down per-test.

    A fresh engine each test is required because aiosqlite ``:memory:``
    databases are bound to a single connection.
    """
    async def _setup():
        init_engine("sqlite+aiosqlite:///:memory:")
        await create_all_tables()

    asyncio.run(_setup())
    yield
    asyncio.run(dispose_engine())


def _run(coro):
    return asyncio.run(coro)


async def _seed(provider: Provider, mappings: list[ModelMapping] | None = None):
    async with get_session() as session:
        session.add(provider)
        await session.commit()
        if mappings:
            for m in mappings:
                session.add(m)
            await session.commit()


def test_model_pool_loads_from_supported_models(db):
    p = Provider(
        id="prov1",
        name="OpenAI Compatible",
        provider_type="openai_compatible",
        base_url="https://api.example.com/v1",
        api_key="sk-fake",
        supported_models=["GPT-4o", "gpt-3.5"],
        weight=100,
    )
    _run(_seed(p))

    pool = ModelPool()
    _run(pool.load_from_db())

    # Lookups are case-insensitive; both casings resolve to the same entry.
    entry_upper = pool.get_pool("GPT-4o")
    entry_lower = pool.get_pool("gpt-4o")
    assert entry_upper is entry_lower
    assert entry_upper is not None
    assert len(entry_upper.endpoints) == 1

    ep = entry_upper.endpoints[0]
    assert ep.provider_id == "prov1"
    assert ep.openai_url == "https://api.example.com/v1"
    assert ep.anthropic_url is None
    assert ep.api_key == "sk-fake"
    # Model name on the endpoint is the original-case spelling from supported_models.
    assert ep.provider_model == "GPT-4o"


def test_model_pool_uses_mapping_to_rename_model(db):
    p = Provider(
        id="prov1",
        name="Vendor",
        provider_type="openai_compatible",
        base_url="https://vendor.example/v1",
        supported_models=["claude-3-5-sonnet"],
        weight=100,
    )
    m = ModelMapping(
        platform_model="claude-3-5-sonnet",
        provider_id="prov1",
        provider_model="claude-sonnet-4-5",
        is_active=True,
    )
    _run(_seed(p, [m]))

    pool = ModelPool()
    _run(pool.load_from_db())

    entry = pool.get_pool("claude-3-5-sonnet")
    assert entry is not None
    assert len(entry.endpoints) == 1
    assert entry.endpoints[0].provider_model == "claude-sonnet-4-5"


def test_model_pool_aliases_through_mapping_only(db):
    """A platform model that exists only in ``model_mappings`` is still served."""
    p = Provider(
        id="prov1",
        name="Vendor",
        provider_type="openai_compatible",
        base_url="https://vendor.example/v1",
        supported_models=["original-name"],
        weight=100,
    )
    alias = ModelMapping(
        platform_model="my-alias",
        provider_id="prov1",
        provider_model="vendor-internal",
        is_active=True,
    )
    _run(_seed(p, [alias]))

    pool = ModelPool()
    _run(pool.load_from_db())

    aliased = pool.get_pool("my-alias")
    assert aliased is not None
    assert aliased.endpoints[0].provider_model == "vendor-internal"

    original = pool.get_pool("original-name")
    assert original is not None


def test_model_pool_disabled_provider_is_excluded(db):
    p1 = Provider(
        id="prov1",
        name="Active",
        provider_type="openai_compatible",
        base_url="https://a.example/v1",
        supported_models=["m1"],
        is_enabled=True,
    )
    p2 = Provider(
        id="prov2",
        name="Disabled",
        provider_type="openai_compatible",
        base_url="https://b.example/v1",
        supported_models=["m1"],
        is_enabled=False,
    )
    _run(_seed(p1))
    _run(_seed(p2))

    pool = ModelPool()
    _run(pool.load_from_db())

    entry = pool.get_pool("m1")
    assert entry is not None
    assert len(entry.endpoints) == 1
    assert entry.endpoints[0].provider_id == "prov1"


def test_model_pool_classifies_anthropic_provider_type(db):
    p = Provider(
        id="prov1",
        name="Claude",
        provider_type="anthropic",
        base_url="https://api.anthropic.com",
        supported_models=["claude-3"],
    )
    _run(_seed(p))

    pool = ModelPool()
    _run(pool.load_from_db())

    ep = pool.get_pool("claude-3").endpoints[0]
    assert ep.anthropic_url == "https://api.anthropic.com"
    assert ep.openai_url is None


def test_model_pool_config_url_overrides_inferred(db):
    p = Provider(
        id="prov1",
        name="Multi",
        provider_type="openai_compatible",
        base_url="https://primary.example/v1",
        supported_models=["m1"],
        config={
            "anthropic_url": "https://anthropic.example/v1",
        },
    )
    _run(_seed(p))

    pool = ModelPool()
    _run(pool.load_from_db())

    ep = pool.get_pool("m1").endpoints[0]
    assert ep.openai_url == "https://primary.example/v1"
    assert ep.anthropic_url == "https://anthropic.example/v1"


def test_model_pool_get_all_models_lowercased(db):
    p = Provider(
        id="prov1",
        name="V",
        provider_type="openai_compatible",
        base_url="https://v.example/v1",
        supported_models=["GPT-4o", "Claude-3"],
    )
    _run(_seed(p))

    pool = ModelPool()
    _run(pool.load_from_db())

    models = sorted(pool.get_all_models())
    assert models == ["claude-3", "gpt-4o"]


def test_model_pool_two_providers_share_model(db):
    p1 = Provider(
        id="prov1",
        name="A",
        provider_type="openai_compatible",
        base_url="https://a.example/v1",
        supported_models=["m1"],
        weight=80,
    )
    p2 = Provider(
        id="prov2",
        name="B",
        provider_type="openai_compatible",
        base_url="https://b.example/v1",
        supported_models=["m1"],
        weight=200,
    )
    _run(_seed(p1))
    _run(_seed(p2))

    pool = ModelPool()
    _run(pool.load_from_db())

    entry = pool.get_pool("m1")
    assert entry is not None
    assert len(entry.endpoints) == 2
    weights = sorted(ep.weight for ep in entry.endpoints)
    assert weights == [80, 200]
