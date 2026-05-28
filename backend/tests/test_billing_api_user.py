import json
from decimal import Decimal

import pytest
from django.test import Client

from apps.billing.models import CreditPackage, CreditRechargeOrder
from apps.users.models import User


@pytest.mark.django_db(transaction=True)
def test_user_can_create_recharge_order_via_api():
    user = User.objects.create_user(username="api-order-user", password="pw1234", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Daily",
        package_type="mixed",
        price_amount=Decimal("2.00"),
        price_currency="CNY",
        credit_amount=Decimal("30"),
        request_count=30,
        valid_days=1,
        is_active=True,
    )

    client = Client()
    login = client.post(
        "/auth/login",
        data=json.dumps({"username": "api-order-user", "password": "pw1234"}),
        content_type="application/json",
    )

    assert login.status_code == 200
    token = login.json()["token"]

    response = client.post(
        "/api/user/recharge-orders",
        data=json.dumps({"package_id": str(package.id)}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pending"
    assert body["package_id"] == str(package.id)
    assert CreditRechargeOrder.objects.filter(pk=body["id"], user=user).exists()
