"""账本对账服务 - 检查双账本一致性"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from apps.users.models import User
from apps.wallet.models import CreditAccount, Transaction

logger = logging.getLogger(__name__)


class LedgerReconciliationService:
    """双账本对账服务"""

    @staticmethod
    def reconcile_user_balance(user_id: str) -> dict:
        """对账单个用户的余额"""
        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return {
                "user_id": user_id,
                "error": "User not found",
            }

        # Legacy balance
        legacy_balance = user.balance

        # New ledger balance
        credit_account = CreditAccount.objects.filter(
            account=user,
            status="active"
        ).first()

        if not credit_account:
            return {
                "user_id": user_id,
                "username": user.username,
                "legacy_balance": str(legacy_balance),
                "new_balance": None,
                "difference": None,
                "status": "no_credit_account",
            }

        new_balance = credit_account.balance

        # 计算差异（允许1分钱误差）
        diff = abs(legacy_balance - new_balance)
        is_consistent = diff <= Decimal("0.01")

        return {
            "user_id": user_id,
            "username": user.username,
            "legacy_balance": str(legacy_balance),
            "new_balance": str(new_balance),
            "difference": str(diff),
            "is_consistent": is_consistent,
            "status": "consistent" if is_consistent else "inconsistent",
        }

    @staticmethod
    def reconcile_all_users(
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> dict:
        """对账所有用户的余额"""
        if start_date is None:
            start_date = timezone.now() - timedelta(days=30)
        if end_date is None:
            end_date = timezone.now()

        # 获取有交易记录的用户
        users = User.objects.filter(
            transactions__created_at__range=(start_date, end_date)
        ).distinct()

        results = {
            "checked_users": 0,
            "consistent_users": 0,
            "inconsistent_users": 0,
            "no_credit_account": 0,
            "inconsistencies": [],
        }

        for user in users:
            result = LedgerReconciliationService.reconcile_user_balance(str(user.pk))
            results["checked_users"] += 1

            if result["status"] == "no_credit_account":
                results["no_credit_account"] += 1
            elif result["is_consistent"]:
                results["consistent_users"] += 1
            else:
                results["inconsistent_users"] += 1
                results["inconsistencies"].append(result)

        if results["inconsistencies"]:
            logger.error(
                f"Found {len(results['inconsistencies'])} ledger inconsistencies",
                extra={"inconsistencies": results["inconsistencies"]},
            )

        return results

    @staticmethod
    def reconcile_order(order_id: str) -> dict:
        """对账单个充值订单"""
        from apps.billing.models import CreditRechargeOrder

        try:
            order = CreditRechargeOrder.objects.get(pk=order_id)
        except CreditRechargeOrder.DoesNotExist:
            return {
                "order_id": order_id,
                "error": "Order not found",
            }

        # 检查 legacy ledger
        legacy_tx = Transaction.objects.filter(
            reference_type="recharge_order",
            reference_id=order_id,
        ).first()

        # 检查 new ledger
        from apps.wallet.models import CreditLedgerEntry
        new_tx = CreditLedgerEntry.objects.filter(
            source_type="recharge_order",
            source_id=order_id,
        ).first()

        legacy_exists = legacy_tx is not None
        new_exists = new_tx is not None
        is_consistent = legacy_exists == new_exists

        result = {
            "order_id": order_id,
            "order_no": order.order_no,
            "user_id": str(order.user_id),
            "amount": str(order.credit_amount),
            "legacy_exists": legacy_exists,
            "new_exists": new_exists,
            "is_consistent": is_consistent,
            "status": "consistent" if is_consistent else "inconsistent",
        }

        if legacy_tx:
            result["legacy_amount"] = str(legacy_tx.amount)
            result["legacy_created_at"] = legacy_tx.created_at.isoformat()

        if new_tx:
            result["new_amount"] = str(new_tx.amount)
            result["new_created_at"] = new_tx.created_at.isoformat()

        if not is_consistent:
            logger.error(
                f"Order {order_id} ledger inconsistency",
                extra=result,
            )

        return result

    @staticmethod
    def fix_inconsistency(user_id: str, dry_run: bool = True) -> dict:
        """修复用户的账本不一致问题
        
        Args:
            user_id: 用户ID
            dry_run: 是否仅模拟运行（不实际修改数据）
            
        Returns:
            修复结果
        """
        result = LedgerReconciliationService.reconcile_user_balance(user_id)
        
        if result.get("status") != "inconsistent":
            return {
                "user_id": user_id,
                "action": "none",
                "reason": f"Status is {result.get('status')}, no fix needed",
            }
        
        # 计算需要调整的金额
        legacy_balance = Decimal(result["legacy_balance"])
        new_balance = Decimal(result["new_balance"])
        adjustment = legacy_balance - new_balance
        
        if dry_run:
            return {
                "user_id": user_id,
                "action": "dry_run",
                "legacy_balance": str(legacy_balance),
                "new_balance": str(new_balance),
                "adjustment_needed": str(adjustment),
                "note": "Dry run mode - no changes made",
            }
        
        # 实际修复（调整新账本）
        try:
            from apps.wallet.ledger import CreditAccountLedgerService
            
            user = User.objects.get(pk=user_id)
            credit_account = CreditAccount.objects.filter(
                account=user,
                status="active"
            ).first()
            
            if not credit_account:
                return {
                    "user_id": user_id,
                    "action": "failed",
                    "reason": "No active credit account",
                }
            
            # 创建调整记录
            CreditAccountLedgerService.apply_credit_change(
                credit_account_id=str(credit_account.pk),
                amount=adjustment,
                reason="reconciliation_adjustment",
                source_type="reconciliation",
                source_id=f"fix_{user_id}_{timezone.now().strftime('%Y%m%d%H%M%S')}",
                idempotency_key=f"reconciliation_fix:{user_id}:{timezone.now().date()}",
                metadata={
                    "legacy_balance": str(legacy_balance),
                    "new_balance_before": str(new_balance),
                    "adjustment": str(adjustment),
                    "fixed_at": timezone.now().isoformat(),
                },
            )
            
            logger.info(
                f"Fixed ledger inconsistency for user {user_id}",
                extra={
                    "adjustment": str(adjustment),
                    "legacy_balance": str(legacy_balance),
                    "new_balance_before": str(new_balance),
                },
            )
            
            return {
                "user_id": user_id,
                "action": "fixed",
                "adjustment": str(adjustment),
                "legacy_balance": str(legacy_balance),
                "new_balance_before": str(new_balance),
                "new_balance_after": str(legacy_balance),
            }
            
        except Exception as e:
            logger.error(
                f"Failed to fix inconsistency for user {user_id}: {e}",
                exc_info=True,
            )
            return {
                "user_id": user_id,
                "action": "failed",
                "error": str(e),
            }
