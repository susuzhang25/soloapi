import uuid
from datetime import datetime
from decimal import Decimal

from django.utils import timezone
from gateway.api.deps import _require_admin, _ts, _user_to_dict
from gateway.services.quota import expire_stale_quotas, normalize_model_scope
from ninja import Router
from ninja.errors import HttpError

from apps.billing.models import UserRequestQuota
from apps.billing.schemas import RequestQuotaIn, RequestQuotaOut
from apps.products.services import ProductInstallationService
from apps.users.models import User
from apps.users.schemas import ResetPasswordIn, UserCreateIn, UserOut
from apps.wallet.ledger import CreditAccountLedgerService
from apps.wallet.models import Transaction
from apps.wallet.schemas import BalanceIn, TransactionPageOut

router = Router(tags=["Admin"])


@router.get("/admin/users", response=list[UserOut])
@_require_admin
def list_users(request, limit: int = 500, offset: int = 0):
    limit = max(1, min(limit, 1000))
    offset = max(0, offset)
    return [_user_to_dict(u) for u in User.objects.all()[offset : offset + limit]]


@router.post("/admin/users", response=UserOut)
@_require_admin
def create_user(request, payload: UserCreateIn):
    if User.objects.filter(username=payload.username).exists():
        raise HttpError(400, "用户名已存在")
    if payload.email and User.objects.filter(email__iexact=payload.email.strip()).exists():
        raise HttpError(400, "Email already exists")
    user = User.objects.create_user(
        username=payload.username,
        password=payload.password,
        display_name=payload.display_name or payload.username,
        email=payload.email,
        role=payload.role,
        notes=payload.notes,
    )
    ProductInstallationService.bootstrap_account(user)
    return _user_to_dict(user)


@router.put("/admin/users/{user_id}")
@_require_admin
def update_user(
    request, user_id: str, display_name: str = "", email: str = "", role: str = "", notes: str = "", status: str = ""
):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")

    if display_name:
        user.display_name = display_name
    if email:
        if User.objects.filter(email__iexact=email.strip()).exclude(pk=user.pk).exists():
            raise HttpError(400, "Email already exists")
        user.email = email
    if role:
        user.role = role
    if notes:
        user.notes = notes
    if status:
        user.status = status
    user.save()
    return _user_to_dict(user)


@router.delete("/admin/users/{user_id}")
@_require_admin
def delete_user(request, user_id: str):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    if str(user.id) == str(request.api_user.id):
        raise HttpError(400, "不能删除自己的账号")
    user.delete()
    return {"detail": "已删除"}


@router.post("/admin/users/{user_id}/balance")
@_require_admin
def adjust_balance(request, user_id: str, payload: BalanceIn):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")

    try:
        amount = Decimal(payload.amount)
        description = payload.description or f"Admin credit adjustment: {amount}"
        product_context = ProductInstallationService.bootstrap_account(user)
        reference_id = payload.reference_id or str(uuid.uuid4())
        change = CreditAccountLedgerService.apply_credit_change(
            credit_account_id=str(product_context.credit_account.pk),
            amount=amount,
            reason="admin_adjustment",
            source_type="admin_adjustment",
            source_id=reference_id,
            idempotency_key=f"admin_adjustment:{reference_id}",
            metadata={"operator_id": str(request.api_user.pk), "description": description},
            allow_negative=False,
        )
        Transaction.objects.get_or_create(
            type="admin_adjustment",
            reference_type="admin_adjustment",
            reference_id=reference_id,
            defaults={
                "user": user,
                "amount": amount,
                "balance_before": change.before,
                "balance_after": change.after,
                "description": description,
                "operator": request.api_user,
            },
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return {"balance": str(change.after)}


@router.get("/admin/users/{user_id}/transactions", response=TransactionPageOut)
@_require_admin
def user_transactions(request, user_id: str, page: int = 1, page_size: int = 10):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    txs = user.transactions.all()
    total = txs.count()
    start_idx = (page - 1) * page_size
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": str(tx.id),
                "type": tx.type,
                "amount": str(tx.amount),
                "payment_amount": str(tx.payment_amount),
                "payment_currency": tx.payment_currency,
                "base_amount_usd": str(tx.base_amount_usd),
                "exchange_rate": str(tx.exchange_rate),
                "payment_provider": tx.payment_provider or None,
                "payment_status": tx.payment_status or None,
                "balance_before": str(tx.balance_before),
                "balance_after": str(tx.balance_after),
                "description": tx.description or None,
                "created_at": _ts(tx.created_at),
            }
            for tx in txs[start_idx : start_idx + page_size]
        ],
    }


def _quota_to_dict(quota: UserRequestQuota) -> dict:
    return {
        "id": str(quota.id),
        "user_id": str(quota.user_id),
        "model_scope": quota.model_scope,
        "total_count": quota.total_count,
        "used_count": quota.used_count,
        "remaining_count": quota.remaining_count,
        "starts_at": _ts(quota.starts_at),
        "expires_at": _ts(quota.expires_at),
        "status": quota.status,
        "notes": quota.notes or None,
        "created_at": _ts(quota.created_at),
        "updated_at": _ts(quota.updated_at),
    }


@router.get("/admin/users/{user_id}/request-quotas", response=list[RequestQuotaOut])
@_require_admin
def user_request_quotas(request, user_id: str):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    expire_stale_quotas(user_id=str(user.id))
    return [_quota_to_dict(quota) for quota in user.request_quotas.all()]


@router.post("/admin/users/{user_id}/request-quotas", response=RequestQuotaOut)
@_require_admin
def grant_request_quota(request, user_id: str, payload: RequestQuotaIn):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    if payload.total_count <= 0:
        raise HttpError(400, "total_count 必须为正数")
    try:
        model_scope = normalize_model_scope(payload.model_scope)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc

    tz = timezone.get_current_timezone()
    starts_at = datetime.fromtimestamp(payload.starts_at, tz=tz) if payload.starts_at else timezone.now()
    expires_at = datetime.fromtimestamp(payload.expires_at, tz=tz) if payload.expires_at else None
    if expires_at and expires_at <= starts_at:
        raise HttpError(400, "expires_at 必须晚于 starts_at")
    product_context = ProductInstallationService.bootstrap_account(user)
    quota = UserRequestQuota.objects.create(
        user=user,
        account=user,
        workspace_product=product_context.workspace_product,
        product_user=product_context.product_user,
        model_scope=model_scope,
        total_count=payload.total_count,
        used_count=0,
        remaining_count=payload.total_count,
        starts_at=starts_at,
        expires_at=expires_at,
        status="active",
        notes=payload.notes,
    )
    return _quota_to_dict(quota)


@router.post("/admin/users/{user_id}/reset-password")
@_require_admin
def reset_user_password(request, user_id: str, payload: ResetPasswordIn):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    user.set_password(payload.new_password)
    user.save()
    return {"detail": "密码已重置"}
