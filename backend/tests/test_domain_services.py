from decimal import Decimal

import pytest

from apps.billing.calculators import CostService
from apps.products.models import ModelPricing
from apps.users.models import User
from apps.wallet.cache import AccountStateService
from apps.wallet.ledger import CreditLedgerService
from apps.wallet.models import Transaction


@pytest.mark.django_db(transaction=True)
def test_credit_ledger_balance_change_is_idempotent_and_updates_account_cache(monkeypatch):
    cached: dict[str, str] = {}

    monkeypatch.setattr("apps.wallet.cache.safe_get", lambda key: cached.get(key))

    def fake_set(key, value, *, ex=None):
        cached[key] = value
        return True

    monkeypatch.setattr("apps.wallet.cache.safe_set", fake_set)
    monkeypatch.setattr("apps.wallet.cache.safe_delete", lambda key: cached.pop(key, None))

    user = User.objects.create(username="ledger-user", balance=Decimal("10"))

    first = CreditLedgerService.apply_balance_change(
        user_id=str(user.pk),
        amount=Decimal("5"),
        tx_type="admin_adjustment",
        description="ledger test",
        reference_type="test",
        reference_id="ledger-once",
    )
    second = CreditLedgerService.apply_balance_change(
        user_id=str(user.pk),
        amount=Decimal("5"),
        tx_type="admin_adjustment",
        description="ledger test",
        reference_type="test",
        reference_id="ledger-once",
    )

    user.refresh_from_db()
    assert first.changed is True
    assert second.changed is False
    assert user.balance == Decimal("15.000000")
    assert Transaction.objects.filter(user=user, reference_type="test", reference_id="ledger-once").count() == 1
    assert AccountStateService.get_balance(str(user.pk)) == Decimal("15.000000")


@pytest.mark.django_db
def test_cost_service_calculates_with_products_pricing(monkeypatch):
    CostService._cache.clear()
    monkeypatch.setattr("apps.billing.calculators.safe_get_json", lambda key: None)
    monkeypatch.setattr("apps.billing.calculators.safe_set_json", lambda key, value, *, ex=None: True)
    monkeypatch.setattr("apps.billing.calculators.safe_delete", lambda key: None)
    ModelPricing.objects.create(
        model_id="glm-cost-domain",
        display_name="GLM Cost Domain",
        input_cost_per_million=Decimal("1000"),
        output_cost_per_million=Decimal("2000"),
        fixed_request_cost_usd=Decimal("0.5"),
        usd_cny_rate=Decimal("1"),
        cost_buffer=Decimal("1"),
        markup=Decimal("1"),
        credits_per_cny=Decimal("100"),
        min_charge_credits=Decimal("0"),
        request_quota_supported=False,
        is_active=True,
    )

    costs = CostService.calculate("glm-cost-domain", input_tokens=1000, output_tokens=1000)

    assert costs["input_cost_usd"] == Decimal("1")
    assert costs["output_cost_usd"] == Decimal("2")
    assert costs["total_cost_usd"] == Decimal("3.5")
    assert costs["charged_credits"] == Decimal("350.000000")
    assert costs["request_quota_supported"] is False
