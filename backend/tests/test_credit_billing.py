from decimal import Decimal

import pytest
from django.utils import timezone

from apps.billing.models import CreditPackage, CreditRechargeOrder, UserRequestQuota
from apps.billing.services import PackageGrantService
from apps.users.models import User
from apps.wallet.models import Transaction
from gateway.models import ApiKey, RequestLog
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
def test_pending_orders_are_limited_and_can_expire_or_cancel(monkeypatch):
    monkeypatch.setattr(PackageGrantService, "MAX_PENDING_ORDERS_PER_USER", 1)
    monkeypatch.setattr(PackageGrantService, "ORDER_EXPIRE_MINUTES", 30)
    user = User.objects.create(username="pending-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("9.90"),
        credit_amount=Decimal("10"),
    )

    first = PackageGrantService.create_order(user=user, package=package)
    with pytest.raises(ValueError, match="Too many pending"):
        PackageGrantService.create_order(user=user, package=package)

    cancelled = PackageGrantService.cancel_order(order_id=str(first.id), user=user)
    assert cancelled.status == "cancelled"

    second = PackageGrantService.create_order(user=user, package=package)
    CreditRechargeOrder.objects.filter(pk=second.pk).update(expires_at=timezone.now() - timezone.timedelta(minutes=1))
    assert PackageGrantService.expire_pending_orders(user_id=str(user.pk)) == 1
    second.refresh_from_db()
    assert second.status == "expired"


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


@pytest.mark.django_db(transaction=True)
def test_zero_usage_success_does_not_consume_request_quota():
    user = User.objects.create(username="zero-usage-user", balance=Decimal("50"))
    api_key = ApiKey.objects.create(
        name="Quota key",
        key_hash="quota-hash",
        key_prefix="sk-quota",
        user=user,
        is_active=True,
    )
    quota = UserRequestQuota.objects.create(
        user=user,
        model_scope="glm-*",
        total_count=3,
        used_count=0,
        remaining_count=3,
        status="active",
    )
    costs = {
        "input_cost_usd": "0.00000000",
        "output_cost_usd": "0.00000000",
        "cache_read_cost_usd": "0.00000000",
        "cache_creation_cost_usd": "0.00000000",
        "total_cost_usd": "0.00000000",
        "charged_credits": "0.000000",
        "request_quota_supported": True,
    }

    process_record_and_bill(
        request_id="req-zero-usage",
        provider_id=None,
        api_key_id=str(api_key.id),
        model="glm-5.1",
        provider_model="glm-5.1",
        app_type="openai",
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        latency_ms=2800,
        status_code=200,
        is_streaming=False,
        client_ip="127.0.0.1",
        precomputed_costs=costs,
    )

    quota.refresh_from_db()
    log = RequestLog.objects.get(request_id="req-zero-usage")

    assert quota.used_count == 0
    assert quota.remaining_count == 3
    assert log.charge_mode == "free"
    assert log.charged_quota_id is None
