from __future__ import annotations

from decimal import Decimal, InvalidOperation

from gateway.services.quota import normalize_model_scope

from apps.billing.models import CreditPackage, CreditRechargeOrder, MembershipTier, PaymentPriceMapping, Plan
from apps.billing.schemas import CreditPackageIn


def _ts(dt) -> int | None:
    if not dt:
        return None
    return int(dt.timestamp())


def credit_package_to_dict(package: CreditPackage) -> dict:
    paddle_mapping = getattr(package, "active_paddle_mapping", None)
    if isinstance(paddle_mapping, list):
        paddle_mapping = paddle_mapping[0] if paddle_mapping else None
    if paddle_mapping is None and package.pk:
        paddle_mapping = (
            PaymentPriceMapping.objects.filter(
                provider="paddle",
                is_active=True,
                item_type="credit_pack",
                credit_pack=package,
            )
            .order_by("-created_at")
            .first()
        )
    return {
        "id": str(package.id),
        "workspace_product_id": str(package.workspace_product_id) if package.workspace_product_id else None,
        "name": package.name,
        "description": package.description,
        "package_type": package.package_type,
        "price_amount": str(package.price_amount),
        "price_currency": package.price_currency,
        "payment_provider": package.payment_provider or "",
        "credit_amount": str(package.credit_amount),
        "request_count": package.request_count,
        "model_scope": package.model_scope,
        "valid_days": package.valid_days,
        "is_active": package.is_active,
        "sort_order": package.sort_order,
        "created_at": _ts(package.created_at),
        "updated_at": _ts(package.updated_at),
        "paddle_price_id": paddle_mapping.price_id if paddle_mapping else "",
    }


def plan_to_dict(plan: Plan, *, monthly_credits=None, credit_multiplier: str = "1") -> dict:
    paddle_mapping = getattr(plan, "active_paddle_mapping", None)
    if isinstance(paddle_mapping, list):
        paddle_mapping = paddle_mapping[0] if paddle_mapping else None
    metadata = dict(plan.metadata or {})
    tier = None
    if plan.plan_code:
        tier = MembershipTier.objects.filter(code=plan.plan_code).first()
    tier_benefits = tier.benefits if tier and isinstance(tier.benefits, list) else None
    benefits = tier_benefits or (metadata.get("benefits") if isinstance(metadata.get("benefits"), list) else [])
    price_amount = str(metadata.get("price_amount") or "")
    price_currency = str(metadata.get("price_currency") or "USD").upper()
    if paddle_mapping:
        mapping_metadata = dict(paddle_mapping.metadata or {})
        price_currency = str(mapping_metadata.get("synced_currency") or price_currency or "USD").upper()
        synced_amount = mapping_metadata.get("synced_amount")
        if synced_amount is not None:
            price_amount = str((Decimal(str(synced_amount or "0")) / Decimal("100")).quantize(Decimal("0.01")))
    effective_monthly_credits = plan.monthly_credits if monthly_credits is None else monthly_credits
    return {
        "id": str(plan.id),
        "workspace_product_id": str(plan.workspace_product_id) if plan.workspace_product_id else None,
        "slug": plan.slug,
        "name": plan.name,
        "description": tier.description if tier and tier.description else plan.description,
        "plan_code": plan.plan_code,
        "tier_name": tier.name if tier else str(metadata.get("tier_name") or plan.plan_code or plan.name),
        "benefits": [str(item) for item in benefits if str(item).strip()],
        "badge": tier.badge if tier else str(metadata.get("badge") or ""),
        "highlighted": bool(tier.highlighted if tier else metadata.get("highlighted", False)),
        "annual_discount_percent": str(tier.annual_discount_percent if tier else metadata.get("annual_discount_percent") or "0"),
        "activity_discount_percent": str(
            tier.activity_discount_percent if tier else metadata.get("activity_discount_percent") or "0"
        ),
        "auto_generated": bool(metadata.get("auto_generated_yearly", False)),
        "monthly_credits": str(effective_monthly_credits),
        "base_monthly_credits": str(plan.monthly_credits),
        "credit_multiplier": str(credit_multiplier),
        "billing_interval": plan.billing_interval,
        "price_amount": price_amount or "0.00",
        "price_currency": price_currency or "USD",
        "is_active": plan.is_active,
        "sort_order": plan.sort_order,
        "paddle_price_id": paddle_mapping.price_id if paddle_mapping else "",
        "created_at": _ts(plan.created_at),
        "updated_at": _ts(plan.updated_at),
    }


def recharge_order_to_dict(order: CreditRechargeOrder) -> dict:
    return {
        "id": str(order.id),
        "order_no": order.order_no,
        "user_id": str(order.user_id),
        "username": getattr(order.user, "username", None),
        "package_id": str(order.package_id) if order.package_id else None,
        "package_name": order.package_name,
        "package_type": order.package_type,
        "status": order.status,
        "price_amount": str(order.price_amount),
        "price_currency": order.price_currency,
        "credit_amount": str(order.credit_amount),
        "request_count": order.request_count,
        "model_scope": order.model_scope or None,
        "valid_days": order.valid_days,
        "payment_provider": order.payment_provider or None,
        "payment_trade_no": order.payment_trade_no or None,
        "paid_at": _ts(order.paid_at),
        "granted_at": _ts(order.granted_at),
        "expires_at": _ts(order.expires_at),
        "created_at": _ts(order.created_at),
        "updated_at": _ts(order.updated_at),
    }


def validate_credit_package_payload(payload: CreditPackageIn) -> dict:
    package_type = payload.package_type
    if package_type not in {"credit", "request_quota", "mixed"}:
        raise ValueError("Invalid package_type")

    try:
        price_amount = Decimal(payload.price_amount)
        credit_amount = Decimal(payload.credit_amount)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid decimal amount") from exc
    if price_amount <= 0:
        raise ValueError("price_amount must be positive")
    if credit_amount < 0:
        raise ValueError("credit_amount must be non-negative")
    if payload.request_count < 0:
        raise ValueError("request_count must be non-negative")
    if payload.valid_days is not None and payload.valid_days <= 0:
        raise ValueError("valid_days must be positive")
    if package_type == "credit" and credit_amount <= 0:
        raise ValueError("credit package requires credit_amount")
    if package_type == "request_quota" and payload.request_count <= 0:
        raise ValueError("request_quota package requires request_count")
    if package_type == "mixed" and credit_amount <= 0 and payload.request_count <= 0:
        raise ValueError("mixed package requires credit_amount or request_count")

    payment_provider = (payload.payment_provider or "").strip().lower()
    if payment_provider not in {"wx", "alipay", "paddle", "stripe"}:
        raise ValueError("Invalid payment_provider")
    price_currency = payment_currency_for_provider(payment_provider)

    model_scope = normalize_model_scope(payload.model_scope or "*") if payload.request_count > 0 else "*"
    return {
        "package_type": package_type,
        "price_amount": price_amount,
        "price_currency": price_currency,
        "payment_provider": payment_provider,
        "credit_amount": credit_amount,
        "model_scope": model_scope,
    }


def payment_currency_for_provider(provider: str) -> str:
    provider = (provider or "").strip().lower()
    if provider in {"wx", "alipay"}:
        return "CNY"
    if provider in {"paddle", "stripe"}:
        return "USD"
    raise ValueError("Invalid payment_provider")
