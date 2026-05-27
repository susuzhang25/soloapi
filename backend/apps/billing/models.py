"""Billing domain model pointers.

These proxy models move the code-facing ownership into ``apps.billing`` while
keeping the existing gateway-owned database tables untouched.
"""

from gateway.models import (
    CreditPackage as GatewayCreditPackage,
    CreditRechargeOrder as GatewayCreditRechargeOrder,
    UserRequestQuota as GatewayUserRequestQuota,
)


class UserRequestQuota(GatewayUserRequestQuota):
    class Meta:
        proxy = True
        app_label = "billing"
        verbose_name = "user request quota"
        verbose_name_plural = "user request quotas"


class CreditPackage(GatewayCreditPackage):
    class Meta:
        proxy = True
        app_label = "billing"
        verbose_name = "credit package"
        verbose_name_plural = "credit packages"


class CreditRechargeOrder(GatewayCreditRechargeOrder):
    class Meta:
        proxy = True
        app_label = "billing"
        verbose_name = "credit recharge order"
        verbose_name_plural = "credit recharge orders"

__all__ = [
    "CreditPackage",
    "CreditRechargeOrder",
    "UserRequestQuota",
]
