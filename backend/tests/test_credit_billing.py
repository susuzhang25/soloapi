from decimal import Decimal

import pytest

from gateway.models import ApiKey, CreditPackage, CreditRechargeOrder, RequestLog, Transaction, User, UserRequestQuota
from gateway.services.credit import PackageGrantService
from gateway.tasks import process_record_and_bill


@pytest.mark.django_db(transaction=True)
def test_mixed_package_grant_is_idempotent():
    user = User.objects.create(username="credit-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="mixed",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
        request_count=10,
        model_scope="*",
        valid_days=30,
    )
    order = PackageGrantService.create_order(user=user, package=package)
    PackageGrantService.mark_paid(order_id=str(order.id), payment_provider="manual", payment_trade_no="T100")

    PackageGrantService.grant_order(order_id=str(order.id))
    PackageGrantService.grant_order(order_id=str(order.id))

    user.refresh_from_db()
    order.refresh_from_db()

    assert order.status == "granted"
    assert user.balance == Decimal("100.000000")
    assert Transaction.objects.filter(type="credit_recharge", reference_id=str(order.id)).count() == 1
    assert UserRequestQuota.objects.filter(user=user, remaining_count=10, model_scope="*").count() == 1


@pytest.mark.django_db(transaction=True)
def test_record_and_bill_duplicate_request_id_does_not_double_deduct():
    user = User.objects.create(username="bill-user", balance=Decimal("50"))
    api_key = ApiKey.objects.create(
        name="Billing key",
        key_hash="hash",
        key_prefix="sk-test",
        user=user,
        is_active=True,
    )
    costs = {
        "input_cost_usd": "0.00000000",
        "output_cost_usd": "0.00000000",
        "cache_read_cost_usd": "0.00000000",
        "cache_creation_cost_usd": "0.00000000",
        "total_cost_usd": "0.01000000",
        "charged_credits": "5.000000",
        "request_quota_supported": False,
    }
    payload = dict(
        request_id="req-credit-idempotent",
        provider_id=None,
        api_key_id=str(api_key.id),
        model="test-model",
        provider_model="test-model",
        app_type="openai",
        input_tokens=1,
        output_tokens=1,
        latency_ms=10,
        status_code=200,
        is_streaming=False,
        client_ip="127.0.0.1",
        precomputed_costs=costs,
    )

    process_record_and_bill(**payload)
    process_record_and_bill(**payload)

    user.refresh_from_db()

    assert user.balance == Decimal("45.000000")
    assert RequestLog.objects.filter(request_id="req-credit-idempotent").count() == 1
    assert Transaction.objects.filter(type="credit_consume", reference_id="req-credit-idempotent").count() == 1
