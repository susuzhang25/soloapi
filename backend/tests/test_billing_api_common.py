import importlib


def test_billing_api_common_imports_without_gateway_api_cycle():
    module = importlib.import_module("apps.billing.api_common")

    assert callable(module.credit_package_to_dict)
    assert callable(module.recharge_order_to_dict)
