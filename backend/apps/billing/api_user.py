from urllib.parse import urlencode

from django.db.models import Prefetch
from gateway.api.deps import _require_auth
from ninja import Router
from ninja.errors import HttpError

from apps.billing.api_common import credit_package_to_dict, plan_to_dict, recharge_order_to_dict
from apps.billing.models import CreditPackage, CreditRechargeOrder, PaymentPriceMapping, Plan
from apps.billing.paddle import PaddleBillingService
from apps.billing.schemas import (
    CreditPackageOut,
    PaddleCheckoutIn,
    PaddleCheckoutOut,
    RechargeOrderCreateIn,
    RechargeOrderOut,
)
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.payment.schemas import PayOrderIn
from apps.payment.services import PaymentService
from apps.products.models import ProductUser
from apps.products.services import (
    TOKENROUTER_SLUG,
    BootstrapResult,
    ProductInstallationService,
    product_billing_config,
    product_payment_config,
)

router = Router(tags=["User"])


def _available_user_payment_methods(workspace_product) -> list[str]:
    platform_methods = PaymentService.available_methods()
    settings = PaymentSettings.load()
    if settings.paddle_enabled and settings.paddle_client_token:
        platform_methods = [*platform_methods, "paddle"]

    config = product_payment_config(workspace_product)
    platform_method_set = set(platform_methods)
    if not config["inherit_platform_payment"] or config["enabled_payment_providers"]:
        methods = set(config["enabled_payment_providers"]) & platform_method_set
    else:
        methods = set(platform_methods)
    methods.difference_update(config["disabled_payment_providers"])
    return [method for method in platform_methods if method in methods]


def _billing_product_context(account) -> BootstrapResult:
    product_users = ProductUser.objects.select_related(
        "workspace_product",
        "workspace_product__workspace",
        "workspace_product__product_definition",
    ).filter(
        account=account,
        status="active",
        workspace_product__status="active",
        workspace_product__workspace__status="active",
        workspace_product__product_definition__slug=TOKENROUTER_SLUG,
        workspace_product__product_definition__status="active",
    )
    product_user = product_users.filter(source="admin_grant").order_by("-joined_at").first()
    if product_user is None:
        product_user = product_users.order_by("-joined_at").first()
    if product_user is None:
        return ProductInstallationService.bootstrap_account(account)
    credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
    return BootstrapResult(
        workspace=product_user.workspace_product.workspace,
        workspace_product=product_user.workspace_product,
        product_user=product_user,
        credit_account=credit_account,
    )


def _visible_credit_pack_or_404(package_id, product_context) -> CreditPackage:
    config = product_billing_config(product_context.workspace_product)
    package = CreditPackage.objects.filter(pk=package_id, is_active=True).first()
    if not package:
        raise HttpError(404, "Package not found")
    if package.workspace_product_id and package.workspace_product_id != product_context.workspace_product.pk:
        raise HttpError(404, "Package not found")
    if not package.workspace_product_id:
        if not config["inherit_platform_packages"]:
            raise HttpError(404, "Package not found")
        if str(package.pk) in config["disabled_platform_package_ids"]:
            raise HttpError(404, "Package not found")
        enabled_ids = config["enabled_platform_package_ids"]
        if enabled_ids and str(package.pk) not in enabled_ids:
            raise HttpError(404, "Package not found")
    return package


@router.get("/user/credit-packages", response=list[CreditPackageOut])
@_require_auth
def list_user_credit_packages(request):
    product_context = _billing_product_context(request.api_user)
    config = product_billing_config(product_context.workspace_product)
    packages = CreditPackage.objects.filter(
        is_active=True,
        workspace_product=product_context.workspace_product,
    )
    if config["inherit_platform_packages"]:
        platform_packages = CreditPackage.objects.filter(is_active=True, workspace_product__isnull=True)
        disabled_ids = config["disabled_platform_package_ids"]
        if disabled_ids:
            platform_packages = platform_packages.exclude(pk__in=disabled_ids)
        enabled_ids = config["enabled_platform_package_ids"]
        if enabled_ids:
            platform_packages = platform_packages.filter(pk__in=enabled_ids)
        packages = packages | platform_packages
    packages = packages.order_by("sort_order", "price_amount", "created_at").prefetch_related(
        Prefetch(
            "price_mappings",
            queryset=PaymentPriceMapping.objects.filter(provider="paddle", is_active=True, item_type="credit_pack"),
            to_attr="active_paddle_mapping",
        )
    )
    return [credit_package_to_dict(package) for package in packages]


@router.get("/billing/catalog")
@_require_auth
def get_billing_catalog(request):
    product_context = _billing_product_context(request.api_user)
    plan_mappings = PaymentPriceMapping.objects.filter(provider="paddle", is_active=True, item_type="subscription")
    pack_mappings = PaymentPriceMapping.objects.filter(provider="paddle", is_active=True, item_type="credit_pack")
    plans = (
        Plan.objects.filter(is_active=True)
        .filter(workspace_product__isnull=True)
        .order_by("sort_order", "created_at")
        .prefetch_related(Prefetch("price_mappings", queryset=plan_mappings, to_attr="active_paddle_mapping"))
    )
    product_plans = (
        Plan.objects.filter(is_active=True, workspace_product=product_context.workspace_product)
        .order_by("sort_order", "created_at")
        .prefetch_related(Prefetch("price_mappings", queryset=plan_mappings, to_attr="active_paddle_mapping"))
    )
    packages = (
        CreditPackage.objects.filter(is_active=True, workspace_product=product_context.workspace_product)
        .order_by("sort_order", "price_amount", "created_at")
        .prefetch_related(Prefetch("price_mappings", queryset=pack_mappings, to_attr="active_paddle_mapping"))
    )
    platform_packages = CreditPackage.objects.none()
    billing_config = product_billing_config(product_context.workspace_product)
    if billing_config["inherit_platform_packages"]:
        platform_packages = CreditPackage.objects.filter(is_active=True, workspace_product__isnull=True)
        disabled_ids = billing_config["disabled_platform_package_ids"]
        if disabled_ids:
            platform_packages = platform_packages.exclude(pk__in=disabled_ids)
        enabled_ids = billing_config["enabled_platform_package_ids"]
        if enabled_ids:
            platform_packages = platform_packages.filter(pk__in=enabled_ids)
        platform_packages = platform_packages.order_by("sort_order", "price_amount", "created_at").prefetch_related(
            Prefetch("price_mappings", queryset=pack_mappings, to_attr="active_paddle_mapping")
        )
    return {
        "plans": [plan_to_dict(plan) for plan in list(plans) + list(product_plans)],
        "credit_packs": [credit_package_to_dict(package) for package in list(packages) + list(platform_packages)],
    }


@router.post("/billing/checkout", response=PaddleCheckoutOut)
@_require_auth
def create_billing_checkout(request, payload: PaddleCheckoutIn):
    product_context = _billing_product_context(request.api_user)
    mapping = None
    order = None
    if payload.order_id:
        try:
            order = CreditRechargeOrder.objects.select_related("package", "workspace_product").get(
                pk=payload.order_id,
                user=request.api_user,
            )
        except CreditRechargeOrder.DoesNotExist:
            raise HttpError(404, "Order not found")
        if order.status != "pending":
            raise HttpError(400, "Order is not pending")
        mapping_id = str((order.metadata or {}).get("paddle_price_mapping_id") or "")
        if mapping_id:
            mapping = PaymentPriceMapping.objects.filter(
                pk=mapping_id,
                provider="paddle",
                is_active=True,
            ).first()
        if not mapping and order.package_id:
            mapping = PaymentPriceMapping.objects.filter(
                provider="paddle",
                is_active=True,
                item_type="credit_pack",
                credit_pack=order.package,
                workspace_product=order.workspace_product,
            ).first()
        if not mapping and order.package_id:
            mapping = PaymentPriceMapping.objects.filter(
                provider="paddle",
                is_active=True,
                item_type="credit_pack",
                credit_pack=order.package,
                workspace_product__isnull=True,
            ).first()
        if not mapping:
            raise HttpError(404, "Paddle price mapping not found")
        if order.payment_provider and order.payment_provider != "paddle":
            raise HttpError(400, "Order is not configured for Paddle")
        if "paddle" not in _available_user_payment_methods(product_context.workspace_product):
            raise HttpError(404, "Paddle price mapping not found")
    elif payload.price_id:
        mapping = PaymentPriceMapping.objects.filter(
            provider="paddle",
            price_id=payload.price_id,
            is_active=True,
            item_type=payload.item_type,
        ).first()
    elif payload.item_type == "subscription" and payload.item_id:
        mapping = PaymentPriceMapping.objects.filter(
            provider="paddle",
            plan_id=payload.item_id,
            is_active=True,
            item_type="subscription",
        ).first()
        if mapping:
            try:
                mapping = PaddleBillingService.ensure_subscription_price_mapping(mapping=mapping)
            except ValueError as exc:
                raise HttpError(400, str(exc)) from exc
    elif payload.item_type == "credit_pack" and payload.item_id:
        credit_pack = _visible_credit_pack_or_404(payload.item_id, product_context)
        if credit_pack.payment_provider != "paddle":
            raise HttpError(400, "Package is not configured for Paddle")
        if "paddle" not in _available_user_payment_methods(product_context.workspace_product):
            raise HttpError(404, "Paddle price mapping not found")
        try:
            mapping = PaddleBillingService.ensure_credit_pack_price_mapping(
                credit_pack=credit_pack,
                workspace_product=credit_pack.workspace_product,
            )
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc
    if not mapping:
        raise HttpError(404, "Paddle price mapping not found")
    try:
        result = PaddleBillingService.checkout_payload(account=request.api_user, mapping=mapping, order=order)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return {
        "price_id": result.price_id,
        "transaction_id": result.transaction_id,
        "custom_data": result.custom_data,
        "client_token": result.client_token,
        "environment": result.environment,
    }


@router.get("/user/recharge-orders", response=list[RechargeOrderOut])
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


@router.post("/user/recharge-orders", response=RechargeOrderOut)
@_require_auth
def create_my_recharge_order(request, payload: RechargeOrderCreateIn):
    product_context = _billing_product_context(request.api_user)
    package = _visible_credit_pack_or_404(payload.package_id, product_context)
    try:
        order = PackageGrantService.create_order(
            user=request.api_user,
            package=package,
            payment_provider=package.payment_provider,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(order)


@router.post("/user/recharge-orders/{order_id}/pay")
@_require_auth
def pay_my_recharge_order(request, order_id: str, payload: PayOrderIn):
    try:
        order = CreditRechargeOrder.objects.get(pk=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    if order.status != "pending":
        raise HttpError(400, "Order is not pending")
    if order.payment_provider and payload.payway != order.payment_provider:
        raise HttpError(400, "Order payment method does not match package payment provider")
    if order.workspace_product:
        config = product_payment_config(order.workspace_product)
        platform_methods = set(PaymentService.available_methods())
        if not config["inherit_platform_payment"] or config["enabled_payment_providers"]:
            allowed_methods = set(config["enabled_payment_providers"]) & platform_methods
        else:
            allowed_methods = set(platform_methods)
        allowed_methods.difference_update(config["disabled_payment_providers"])
        if payload.payway not in allowed_methods:
            raise HttpError(400, "Unsupported payment method")
    return_url = PaymentService.build_public_url(request, "/user/credits")
    try:
        methods = PaymentService.available_methods()
        if payload.payway not in methods:
            raise ValueError("Unsupported payment method")
        direct_checkout = payload.payway == "stripe"
        direct_checkout = direct_checkout or (payload.payway == "alipay" and PaymentService.get_alipay_provider() is not None)
        direct_checkout = direct_checkout or (
            payload.payway == "wx" and PaymentService.get_wechat_pay_provider() is not None
        )
        if direct_checkout:
            result = PaymentService.create_checkout(order=order, payway=payload.payway, return_url=return_url)
            return {"pay_url": result.pay_url, "pay_html": result.pay_html}
        token = PaymentService.ensure_checkout_token(order)
        path = "/api/mbd/checkout?" + urlencode(
            {
                "order_id": str(order.id),
                "token": token,
                "payway": payload.payway,
                "return_url": return_url,
            }
        )
        return {"pay_url": PaymentService.build_public_url(request, path), "pay_html": ""}
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@router.get("/user/payment/methods")
@_require_auth
def list_payment_methods(request):
    product_context = _billing_product_context(request.api_user)
    return {"methods": _available_user_payment_methods(product_context.workspace_product)}


@router.post("/user/recharge-orders/{order_id}/cancel", response=RechargeOrderOut)
@_require_auth
def cancel_my_recharge_order(request, order_id: str):
    try:
        order = PackageGrantService.cancel_order(order_id=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(order)
