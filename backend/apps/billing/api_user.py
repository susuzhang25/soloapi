import uuid
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Prefetch, Q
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
from apps.products.services import (
    BootstrapResult,
    ProductInstallationService,
    effective_plan_monthly_credits,
    product_commerce_enabled,
    product_billing_config,
    product_subscription_credit_multiplier,
    product_payment_config,
    resolve_product_domain_context,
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


def _billing_product_context(request) -> BootstrapResult:
    account = request.api_user
    domain_context = resolve_product_domain_context(request)
    if domain_context.kind == "product" and domain_context.workspace_product:
        product_user = domain_context.workspace_product.product_users.filter(account=account, status="active").first()
        if not product_user:
            raise HttpError(403, "No product access assigned")
        credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
        return BootstrapResult(domain_context.workspace_product.workspace, domain_context.workspace_product, product_user, credit_account)
    context = ProductInstallationService.existing_account_context(account)
    if context is None:
        raise HttpError(403, "No product access assigned")
    return context


def _commerce_product_context(request) -> BootstrapResult:
    product_context = _billing_product_context(request)
    if not product_commerce_enabled(product_context.workspace_product):
        raise HttpError(403, "Package payment is not enabled for this product")
    return product_context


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


def _visible_subscription_plan_or_404(plan_id, product_context) -> Plan:
    config = product_billing_config(product_context.workspace_product)
    plan = Plan.objects.filter(pk=plan_id, is_active=True).first()
    if not plan:
        raise HttpError(404, "Plan not found")
    if plan.workspace_product_id and plan.workspace_product_id != product_context.workspace_product.pk:
        raise HttpError(404, "Plan not found")
    if not plan.workspace_product_id:
        if not config["inherit_platform_plans"]:
            raise HttpError(404, "Plan not found")
        plan_key = plan.plan_code or plan.slug
        if plan_key in config["disabled_platform_plan_codes"] or plan.slug in config["disabled_platform_plan_codes"]:
            raise HttpError(404, "Plan not found")
        enabled_codes = config["enabled_platform_plan_codes"]
        if enabled_codes and plan_key not in enabled_codes and plan.slug not in enabled_codes:
            raise HttpError(404, "Plan not found")
    return plan


def _ensure_subscription_mapping(plan: Plan, workspace_product) -> PaymentPriceMapping:
    metadata = dict(plan.metadata or {})
    price_amount = Decimal(str(metadata.get("price_amount") or "0"))
    price_currency = str(metadata.get("price_currency") or "USD").upper()
    desired_minor_amount = PaddleBillingService.amount_to_minor_units(price_amount, price_currency)
    mapping_workspace_product = plan.workspace_product or workspace_product
    product_suffix = str(mapping_workspace_product.pk) if mapping_workspace_product else "platform"
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id=f"pending-plan-{plan.pk}-{product_suffix}-{uuid.uuid4().hex[:8]}",
        item_type="subscription",
        workspace_product=mapping_workspace_product,
        plan=plan,
        credit_pack=None,
        is_active=True,
        metadata={
            "desired_amount": desired_minor_amount,
            "desired_currency": price_currency,
            "price_amount": str(price_amount),
            "price_currency": price_currency,
        },
    )
    return PaddleBillingService.ensure_subscription_price_mapping(mapping=mapping)


@router.get("/user/credit-packages", response=list[CreditPackageOut])
@_require_auth
def list_user_credit_packages(request):
    product_context = _commerce_product_context(request)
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
    product_context = _commerce_product_context(request)
    plan_mappings = PaymentPriceMapping.objects.filter(provider="paddle", is_active=True, item_type="subscription")
    pack_mappings = PaymentPriceMapping.objects.filter(provider="paddle", is_active=True, item_type="credit_pack")
    billing_config = product_billing_config(product_context.workspace_product)
    plans = Plan.objects.none()
    if billing_config["inherit_platform_plans"]:
        plans = Plan.objects.filter(is_active=True).filter(workspace_product__isnull=True)
        disabled_codes = billing_config["disabled_platform_plan_codes"]
        if disabled_codes:
            plans = plans.exclude(Q(plan_code__in=disabled_codes) | Q(slug__in=disabled_codes))
        enabled_codes = billing_config["enabled_platform_plan_codes"]
        if enabled_codes:
            plans = plans.filter(Q(plan_code__in=enabled_codes) | Q(slug__in=enabled_codes))
        plans = plans.order_by("sort_order", "created_at").prefetch_related(
            Prefetch("price_mappings", queryset=plan_mappings, to_attr="active_paddle_mapping")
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
        "plans": [
            plan_to_dict(
                plan,
                monthly_credits=effective_plan_monthly_credits(plan, product_context.workspace_product),
                credit_multiplier=(
                    product_subscription_credit_multiplier(product_context.workspace_product)
                    if not plan.workspace_product_id
                    else "1"
                ),
            )
            for plan in list(plans) + list(product_plans)
        ],
        "credit_packs": [credit_package_to_dict(package) for package in list(packages) + list(platform_packages)],
    }


@router.post("/billing/checkout", response=PaddleCheckoutOut)
@_require_auth
def create_billing_checkout(request, payload: PaddleCheckoutIn):
    product_context = _commerce_product_context(request)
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
        plan = _visible_subscription_plan_or_404(payload.item_id, product_context)
        mapping = PaymentPriceMapping.objects.filter(
            provider="paddle",
            plan=plan,
            workspace_product=product_context.workspace_product,
            is_active=True,
            item_type="subscription",
        ).first()
        try:
            if mapping:
                mapping = PaddleBillingService.ensure_subscription_price_mapping(mapping=mapping)
            else:
                mapping = _ensure_subscription_mapping(plan, product_context.workspace_product)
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
                workspace_product=credit_pack.workspace_product or product_context.workspace_product,
            )
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc
    if not mapping:
        raise HttpError(404, "Paddle price mapping not found")
    if mapping.item_type == "subscription" and mapping.plan_id:
        _visible_subscription_plan_or_404(mapping.plan_id, product_context)
    try:
        result = PaddleBillingService.checkout_payload(
            account=request.api_user,
            mapping=mapping,
            order=order,
            workspace_product=product_context.workspace_product,
        )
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
    _commerce_product_context(request)
    limit = min(limit, 200)
    PackageGrantService.expire_pending_orders(user_id=str(request.api_user.pk))
    orders = list(
        CreditRechargeOrder.objects.select_related("package", "user")
        .filter(user=request.api_user)
        .order_by("-created_at")[:limit]
    )
    for order in orders:
        if order.payment_provider == "paddle" and (
            order.status == "pending" or (order.status == "paid" and order.package_type == "subscription")
        ):
            try:
                PaddleBillingService.sync_order_transaction(order=order)
            except ValueError:
                pass
    return [recharge_order_to_dict(order) for order in orders]


@router.post("/user/recharge-orders", response=RechargeOrderOut)
@_require_auth
def create_my_recharge_order(request, payload: RechargeOrderCreateIn):
    product_context = _commerce_product_context(request)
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
    _commerce_product_context(request)
    try:
        order = CreditRechargeOrder.objects.get(pk=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    if order.status != "pending":
        raise HttpError(400, "Order is not pending")
    if order.workspace_product and not product_commerce_enabled(order.workspace_product):
        raise HttpError(403, "Package payment is not enabled for this product")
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
    product_context = _commerce_product_context(request)
    return {"methods": _available_user_payment_methods(product_context.workspace_product)}


@router.post("/user/recharge-orders/{order_id}/cancel", response=RechargeOrderOut)
@_require_auth
def cancel_my_recharge_order(request, order_id: str):
    _commerce_product_context(request)
    try:
        order = PackageGrantService.cancel_order(order_id=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(order)


@router.post("/user/recharge-orders/{order_id}/sync", response=RechargeOrderOut)
@_require_auth
def sync_my_recharge_order(request, order_id: str):
    _commerce_product_context(request)
    try:
        order = CreditRechargeOrder.objects.select_related("package", "user").get(pk=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    if order.payment_provider != "paddle":
        return recharge_order_to_dict(order)
    try:
        order = PaddleBillingService.sync_order_transaction(order=order)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(order)


@router.get("/user/recharge-orders/{order_id}/receipt")
@_require_auth
def get_my_recharge_order_receipt(request, order_id: str):
    _commerce_product_context(request)
    try:
        order = CreditRechargeOrder.objects.get(pk=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    if order.status != "granted":
        raise HttpError(400, "Receipt is only available for granted orders")
    if order.payment_provider != "paddle":
        raise HttpError(400, "Receipt is only available for Paddle orders")
    transaction_id = order.payment_trade_no or str((order.metadata or {}).get("paddle_transaction_id") or "")
    if not transaction_id:
        raise HttpError(400, "Paddle transaction id is missing")
    settings = PaymentSettings.load()
    if not (settings.paddle_enabled and settings.paddle_api_key):
        raise HttpError(400, "Paddle API is not configured")
    try:
        receipt_url = PaddleBillingService.get_transaction_invoice_url(
            api_key=settings.paddle_api_key,
            sandbox=settings.paddle_sandbox,
            transaction_id=transaction_id,
            disposition="attachment",
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return {"receipt_url": receipt_url}
