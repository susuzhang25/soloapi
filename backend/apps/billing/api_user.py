from __future__ import annotations

from ninja.errors import HttpError

from apps.billing.api_common import credit_package_to_dict, recharge_order_to_dict
from apps.billing.services import PackageGrantService
from gateway.api import api
from gateway.api.deps import _require_auth
from gateway.api.schemas import CreditPackageOut, RechargeOrderCreateIn, RechargeOrderOut
from gateway.models import CreditPackage, CreditRechargeOrder


@api.get("/user/credit-packages", response=list[CreditPackageOut], tags=["User"])
@_require_auth
def list_user_credit_packages(request):
    packages = CreditPackage.objects.filter(is_active=True).order_by("sort_order", "price_amount", "created_at")
    return [credit_package_to_dict(package) for package in packages]


@api.get("/user/recharge-orders", response=list[RechargeOrderOut], tags=["User"])
@_require_auth
def list_my_recharge_orders(request, limit: int = 50):
    limit = min(limit, 200)
    PackageGrantService.expire_pending_orders(user_id=str(request.api_user.pk))
    orders = (
        CreditRechargeOrder.objects.select_related("package", "user")
        .filter(user=request.api_user)
        .order_by("-created_at")[:limit]
    )
    return [recharge_order_to_dict(order) for order in orders]


@api.post("/user/recharge-orders", response=RechargeOrderOut, tags=["User"])
@_require_auth
def create_my_recharge_order(request, payload: RechargeOrderCreateIn):
    package = CreditPackage.objects.filter(pk=payload.package_id, is_active=True).first()
    if not package:
        raise HttpError(404, "Package not found")
    try:
        order = PackageGrantService.create_order(user=request.api_user, package=package)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(order)


@api.post("/user/recharge-orders/{order_id}/cancel", response=RechargeOrderOut, tags=["User"])
@_require_auth
def cancel_my_recharge_order(request, order_id: str):
    try:
        order = PackageGrantService.cancel_order(order_id=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(order)

