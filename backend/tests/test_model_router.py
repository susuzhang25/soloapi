import json
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.test import AsyncClient

from tests.conftest import openai_chat_response


@pytest.mark.django_db
def test_auto_virtual_model_prefers_lower_latency():
    from gateway.models import Provider, ProviderModelHealth, VirtualModel, VirtualModelCandidate
    from gateway.services.model_router import ModelRouterService

    from apps.products.models import ModelPricing

    slow = Provider.objects.create(
        name="Slow Provider",
        provider_type="openai_compatible",
        base_url="https://slow.test/v1/chat/completions",
        api_key="sk-slow",
        supported_models=["slow-model"],
    )
    fast = Provider.objects.create(
        name="Fast Provider",
        provider_type="openai_compatible",
        base_url="https://fast.test/v1/chat/completions",
        api_key="sk-fast",
        supported_models=["fast-model"],
    )
    ProviderModelHealth.objects.create(provider=slow, model_id="slow-model", is_healthy=True, latency_ms=800)
    ProviderModelHealth.objects.create(provider=fast, model_id="fast-model", is_healthy=True, latency_ms=100)
    ModelPricing.objects.create(model_id="slow-model", is_active=True)
    ModelPricing.objects.create(model_id="fast-model", is_active=True)

    virtual_model = VirtualModel.objects.create(
        model_id="auto",
        mode="auto",
        pricing_policy="alias",
        config={
            "quality_weight": 0,
            "speed_weight": 1,
            "reliability_weight": 0,
            "cost_weight": 0,
        },
    )
    VirtualModelCandidate.objects.create(
        virtual_model=virtual_model,
        target_model="slow-model",
        weight=100,
        quality_score=Decimal("100.00"),
    )
    VirtualModelCandidate.objects.create(
        virtual_model=virtual_model,
        target_model="fast-model",
        weight=100,
        quality_score=Decimal("50.00"),
    )

    decision = ModelRouterService.resolve("auto", body={"messages": [{"role": "user", "content": "hi"}]})

    assert decision.requested_model == "auto"
    assert decision.route_model == "fast-model"
    assert decision.billing_model == "auto"
    assert decision.routing_mode == "auto"
    assert decision.routing_metadata["target_model"] == "fast-model"


@pytest.mark.django_db(transaction=True)
async def test_random_virtual_model_routes_openai_request(api_key_user):
    from gateway.models import ApiKey, Provider, VirtualModel, VirtualModelCandidate

    from apps.products.models import ModelPricing

    raw_token, _api_key = api_key_user
    api_key = await ApiKey.objects.select_related("user").aget(pk=_api_key.pk)
    await Provider.objects.acreate(
        name="Provider A",
        provider_type="openai_compatible",
        base_url="https://a.test/v1/chat/completions",
        api_key="sk-a",
        supported_models=["model-a"],
    )
    await Provider.objects.acreate(
        name="Provider B",
        provider_type="openai_compatible",
        base_url="https://b.test/v1/chat/completions",
        api_key="sk-b",
        supported_models=["model-b"],
    )
    await ModelPricing.objects.acreate(model_id="random", is_active=True)
    await ModelPricing.objects.acreate(model_id="model-a", is_active=True)
    await ModelPricing.objects.acreate(model_id="model-b", is_active=True)
    virtual_model = await VirtualModel.objects.acreate(
        model_id="random",
        mode="random",
        pricing_policy="alias",
    )
    await VirtualModelCandidate.objects.acreate(
        virtual_model=virtual_model,
        target_model="model-a",
        weight=1,
    )
    await VirtualModelCandidate.objects.acreate(
        virtual_model=virtual_model,
        target_model="model-b",
        weight=1,
    )

    upstream_bodies = []
    billing_payloads = []

    async def _capture_post(url, headers, body, timeout):
        upstream_bodies.append(body)
        return 200, openai_chat_response(model=body["model"])

    async def _capture_billing(**kwargs):
        billing_payloads.append(kwargs)

    def _authenticate(_request):
        return api_key, None

    client = AsyncClient()
    with (
        patch("gateway.proxy._authenticate", side_effect=_authenticate),
        patch("gateway.services.model_router.random.uniform", return_value=1.5),
        patch("gateway.proxy._post_json", side_effect=_capture_post),
        patch("gateway.proxy._record_and_bill", side_effect=_capture_billing),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "random", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {raw_token}",
        )

    assert resp.status_code == 200
    assert upstream_bodies[0]["model"] == "model-b"
    assert billing_payloads[0]["model"] == "random"
    assert billing_payloads[0]["requested_model"] == "random"
    assert billing_payloads[0]["resolved_model"] == "model-b"
    assert billing_payloads[0]["provider_model"] == "model-b"


@pytest.mark.django_db(transaction=True)
async def test_virtual_model_routes_tools_when_pricing_capability_is_default_false(api_key_user):
    from gateway.models import ApiKey, Provider, VirtualModel, VirtualModelCandidate

    from apps.products.models import ModelPricing

    raw_token, _api_key = api_key_user
    api_key = await ApiKey.objects.select_related("user").aget(pk=_api_key.pk)
    await Provider.objects.acreate(
        name="Provider A",
        provider_type="openai_compatible",
        base_url="https://a.test/v1/chat/completions",
        api_key="sk-a",
        supported_models=["model-a"],
    )
    await ModelPricing.objects.acreate(model_id="random", is_active=True)
    await ModelPricing.objects.acreate(model_id="model-a", is_active=True, supports_function_calling=False)
    virtual_model = await VirtualModel.objects.acreate(
        model_id="random",
        mode="random",
        pricing_policy="alias",
    )
    await VirtualModelCandidate.objects.acreate(
        virtual_model=virtual_model,
        target_model="model-a",
        weight=1,
    )

    upstream_bodies = []

    async def _capture_post(url, headers, body, timeout):
        upstream_bodies.append(body)
        return 200, openai_chat_response(model=body["model"])

    def _authenticate(_request):
        return api_key, None

    client = AsyncClient()
    with (
        patch("gateway.proxy._authenticate", side_effect=_authenticate),
        patch("gateway.proxy._post_json", side_effect=_capture_post),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps(
                {
                    "model": "random",
                    "messages": [{"role": "user", "content": "hi"}],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "lookup",
                                "description": "Lookup a value",
                                "parameters": {"type": "object", "properties": {}},
                            },
                        }
                    ],
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {raw_token}",
        )

    assert resp.status_code == 200
    assert upstream_bodies[0]["model"] == "model-a"
    assert upstream_bodies[0]["tools"]


@pytest.mark.django_db(transaction=True)
async def test_disabled_virtual_model_pricing_blocks_user_request(api_key_user):
    from gateway.models import ApiKey, Provider, VirtualModel, VirtualModelCandidate

    from apps.products.models import ModelPricing

    raw_token, _api_key = api_key_user
    api_key = await ApiKey.objects.select_related("user").aget(pk=_api_key.pk)
    await Provider.objects.acreate(
        name="Provider A",
        provider_type="openai_compatible",
        base_url="https://a.test/v1/chat/completions",
        api_key="sk-a",
        supported_models=["model-a"],
    )
    await ModelPricing.objects.acreate(model_id="random", is_active=False)
    await ModelPricing.objects.acreate(model_id="model-a", is_active=True)
    virtual_model = await VirtualModel.objects.acreate(
        model_id="random",
        mode="random",
        pricing_policy="alias",
    )
    await VirtualModelCandidate.objects.acreate(
        virtual_model=virtual_model,
        target_model="model-a",
        weight=1,
    )

    upstream_called = False

    async def _capture_post(url, headers, body, timeout):
        nonlocal upstream_called
        upstream_called = True
        return 200, openai_chat_response(model=body["model"])

    def _authenticate(_request):
        return api_key, None

    client = AsyncClient()
    with (
        patch("gateway.proxy._authenticate", side_effect=_authenticate),
        patch("gateway.proxy._post_json", side_effect=_capture_post),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "random", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {raw_token}",
        )

    assert resp.status_code == 403
    assert not upstream_called
