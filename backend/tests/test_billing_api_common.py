import importlib
from decimal import Decimal

import pytest

from apps.billing.models import CreditPackage
from apps.billing.schemas import CreditPackageIn


def test_billing_api_common_imports_without_gateway_api_cycle():
    module = importlib.import_module("apps.billing.api_common")

    assert callable(module.credit_package_to_dict)
    assert callable(module.recharge_order_to_dict)


@pytest.mark.django_db
def test_credit_package_to_dict_has_stable_money_and_identity_fields():
    from apps.billing.api_common import credit_package_to_dict

    package = CreditPackage.objects.create(
        name="Common Starter",
        package_type="mixed",
        price_amount=Decimal("9.90"),
        price_currency="CNY",
        credit_amount=Decimal("100"),
        request_count=10,
        model_scope="glm-*",
        valid_days=30,
        is_active=True,
        sort_order=5,
    )

    data = credit_package_to_dict(package)

    assert data["id"] == str(package.id)
    assert data["name"] == "Common Starter"
    assert data["package_type"] == "mixed"
    assert data["price_amount"] == "9.90"
    assert data["price_currency"] == "CNY"
    assert data["credit_amount"] == "100"
    assert data["request_count"] == 10
    assert data["model_scope"] == "glm-*"
    assert data["valid_days"] == 30
    assert data["is_active"] is True
    assert data["sort_order"] == 5
    assert isinstance(data["created_at"], int)


def test_validate_credit_package_payload_rejects_invalid_credit_package():
    from apps.billing.api_common import validate_credit_package_payload

    payload = CreditPackageIn(name="Invalid Credit", package_type="credit", price_amount="1.00", credit_amount="0")

    with pytest.raises(ValueError, match="credit package requires credit_amount"):
        validate_credit_package_payload(payload)
