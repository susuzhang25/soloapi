import pytest
from django.test import Client
from gateway.models import PlatformDomain

from apps.products.models import ProductDomain
from apps.products.services import ProductInstallationService
from apps.users.models import User


@pytest.mark.django_db(transaction=True)
def test_caddy_ask_allows_platform_domain_and_active_product_subdomain(monkeypatch):
    monkeypatch.setenv("PRODUCT_BASE_DOMAIN", "soloapi.test")
    user = User.objects.create_user(username="caddy-product-user", password="pw")
    ProductInstallationService.bootstrap_account(user)

    client = Client()

    platform = client.get("/internal/caddy/ask", {"domain": "soloapi.test"})
    subdomain = client.get("/internal/caddy/ask", {"domain": "tokenrouter.soloapi.test"})

    assert platform.status_code == 200
    assert platform.json()["source"] == "platform"
    assert subdomain.status_code == 200
    assert subdomain.json()["source"] == "product_subdomain"


@pytest.mark.django_db(transaction=True)
def test_caddy_ask_allows_only_active_bound_domains(monkeypatch):
    monkeypatch.setenv("PRODUCT_BASE_DOMAIN", "soloapi.test")
    user = User.objects.create_user(username="caddy-domain-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)
    active_domain = ProductDomain.objects.create(
        workspace_product=context.workspace_product,
        domain="www.jiuge.test",
        domain_type="managed_domain",
        status="active",
    )
    pending_domain = ProductDomain.objects.create(
        workspace_product=context.workspace_product,
        domain="pending.jiuge.test",
        domain_type="custom",
        status="pending",
    )

    client = Client()

    allowed = client.get("/internal/caddy/ask", {"domain": active_domain.domain})
    denied_pending = client.get("/internal/caddy/ask", {"domain": pending_domain.domain})
    denied_unknown = client.get("/internal/caddy/ask", {"domain": "unknown.jiuge.test"})
    denied_nested = client.get("/internal/caddy/ask", {"domain": "a.tokenrouter.soloapi.test"})

    assert allowed.status_code == 200
    assert allowed.json()["source"] == "bound_domain"
    assert denied_pending.status_code == 404
    assert denied_unknown.status_code == 404
    assert denied_nested.status_code == 404


@pytest.mark.django_db(transaction=True)
def test_caddy_ask_allows_active_platform_domains(monkeypatch):
    monkeypatch.setenv("PRODUCT_BASE_DOMAIN", "soloapi.test")
    active_domain = PlatformDomain.objects.create(domain="console.example.test", status="active")
    disabled_domain = PlatformDomain.objects.create(domain="disabled.example.test", status="disabled")

    client = Client()

    allowed = client.get("/internal/caddy/ask", {"domain": active_domain.domain})
    denied = client.get("/internal/caddy/ask", {"domain": disabled_domain.domain})

    assert allowed.status_code == 200
    assert allowed.json()["source"] == "platform_domain"
    assert denied.status_code == 404
