from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction as db_transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.products.capabilities import default_capabilities_for_product_type, validate_capabilities
from apps.products.models import ProductDefinition, ProductUser, WorkspaceProduct
from apps.users.models import User
from apps.wallet.ledger import CreditAccountLedgerService
from apps.wallet.models import CreditAccount
from apps.workspaces.models import AccountDefaultWorkspace, Workspace, WorkspaceMember

logger = logging.getLogger(__name__)

OFFICIAL_WORKSPACE_SLUG = "soloapi-official"
TOKENROUTER_SLUG = "tokenrouter"
TOKENROUTER_CREDIT_TYPE = "tokenrouter_credit"


@dataclass(frozen=True)
class BootstrapResult:
    workspace: Workspace
    workspace_product: WorkspaceProduct
    product_user: ProductUser
    credit_account: CreditAccount


class ProductInstallationService:
    @staticmethod
    def _default_official_owner() -> User | None:
        return (
            User.objects.filter(is_superuser=True).order_by("created_at").first()
            or User.objects.filter(role="admin").order_by("created_at").first()
            or User.objects.order_by("created_at").first()
        )

    @classmethod
    def ensure_official_workspace(cls, owner_account: User | None = None) -> Workspace:
        owner = owner_account or cls._default_official_owner()
        workspace, created = Workspace.objects.get_or_create(
            slug=OFFICIAL_WORKSPACE_SLUG,
            defaults={
                "name": "SoloAPI Official",
                "type": "official",
                "owner_account": owner,
                "status": "active",
            },
        )
        if not created and owner and workspace.owner_account_id is None:
            workspace.owner_account = owner
            workspace.save(update_fields=["owner_account", "updated_at"])
        return workspace

    @classmethod
    def ensure_tokenrouter_definition(cls, owner_account: User | None = None) -> ProductDefinition:
        official_workspace = cls.ensure_official_workspace(owner_account=owner_account)
        defaults = {
            "name": "TokenRouter",
            "description": "Official SoloAPI model gateway product.",
            "type": "router",
            "is_official": True,
            "visibility": "public",
            "status": "active",
            "installable": True,
            "auto_install_for_new_workspace": True,
            "auto_install_for_existing_workspace": True,
            "required": True,
            "allowed_workspace_types": ["personal", "developer", "team", "organization"],
            "configurable_by_workspace": False,
            "provider_mode": "platform_managed",
            "billing_mode": "product_user_wallet",
            "default_capabilities": default_capabilities_for_product_type("router"),
            "capability_schema": {},
            "default_settings": {},
            "config_schema": {},
        }
        definition, _ = ProductDefinition.objects.update_or_create(
            publisher_workspace=official_workspace,
            slug=TOKENROUTER_SLUG,
            defaults=defaults,
        )
        return definition

    @staticmethod
    def _workspace_slug_for_account(account: User) -> str:
        base = slugify(account.username or account.email or str(account.pk))[:80] or f"account-{account.pk}"
        slug = f"{base}-workspace"[:120]
        if not Workspace.objects.filter(slug=slug).exists():
            return slug
        return f"{base[:64]}-{str(account.pk)[:8]}-workspace"

    @classmethod
    def ensure_default_workspace(cls, account: User) -> Workspace:
        existing = AccountDefaultWorkspace.objects.select_related("workspace").filter(account=account).first()
        if existing:
            return existing.workspace

        workspace_type = "developer" if account.role == "admin" else "personal"
        with db_transaction.atomic():
            workspace, _ = Workspace.objects.get_or_create(
                owner_account=account,
                slug=cls._workspace_slug_for_account(account),
                defaults={
                    "name": f"{account.display_name or account.username}'s Workspace",
                    "type": workspace_type,
                    "status": "active",
                },
            )
            AccountDefaultWorkspace.objects.get_or_create(account=account, defaults={"workspace": workspace})
            WorkspaceMember.objects.update_or_create(
                workspace=workspace,
                account=account,
                defaults={
                    "role": "owner",
                    "status": "active",
                    "joined_at": timezone.now(),
                },
            )
        return workspace

    @staticmethod
    def ensure_workspace_product(
        *,
        workspace: Workspace,
        product_definition: ProductDefinition,
        installed_by_account: User | None = None,
        install_source: str = "system",
        enabled_capabilities: dict | None = None,
    ) -> WorkspaceProduct:
        capabilities = validate_capabilities(
            product_definition.type,
            enabled_capabilities or product_definition.default_capabilities,
        )
        workspace_product, created = WorkspaceProduct.objects.get_or_create(
            workspace=workspace,
            product_definition=product_definition,
            defaults={
                "instance_name": product_definition.name,
                "status": "active",
                "enabled_capabilities": capabilities,
                "capability_settings": {},
                "settings": dict(product_definition.default_settings or {}),
                "install_source": install_source,
                "installed_by_account": installed_by_account,
            },
        )
        if not created:
            changed = False
            if not workspace_product.enabled_capabilities:
                workspace_product.enabled_capabilities = capabilities
                changed = True
            if changed:
                workspace_product.save(update_fields=["enabled_capabilities", "updated_at"])
        return workspace_product

    @staticmethod
    def ensure_product_user(
        *,
        workspace_product: WorkspaceProduct,
        account: User,
        source: str = "auto",
    ) -> ProductUser:
        product_user, _ = ProductUser.objects.get_or_create(
            workspace_product=workspace_product,
            account=account,
            defaults={
                "display_name": account.display_name or account.username,
                "status": "active",
                "source": source,
            },
        )
        return product_user

    @staticmethod
    def ensure_credit_account(
        *,
        product_user: ProductUser,
        credit_type: str = TOKENROUTER_CREDIT_TYPE,
        opening_balance: Decimal | None = None,
    ) -> CreditAccount:
        credit_account, _ = CreditAccount.objects.get_or_create(
            product_user=product_user,
            credit_type=credit_type,
            defaults={
                "workspace_product": product_user.workspace_product,
                "account": product_user.account,
                "currency": "credit",
                "balance": Decimal("0"),
                "status": "active",
            },
        )
        if opening_balance is not None:
            idempotency_key = f"migration_opening_balance:{product_user.account_id}:{product_user.pk}"
            try:
                CreditAccountLedgerService.apply_credit_change(
                    credit_account_id=str(credit_account.pk),
                    amount=Decimal(opening_balance),
                    reason="migration_opening_balance",
                    source_type="user_balance_migration",
                    source_id=str(product_user.account_id),
                    idempotency_key=idempotency_key,
                    metadata={"product_user_id": str(product_user.pk)},
                )
                credit_account.refresh_from_db()
            except ValueError:
                logger.warning("Opening balance failed for product_user=%s", product_user.pk, exc_info=True)
        return credit_account

    @classmethod
    def bootstrap_account(cls, account: User, *, source: str = "auto") -> BootstrapResult:
        with db_transaction.atomic():
            workspace = cls.ensure_default_workspace(account)
            tokenrouter = cls.ensure_tokenrouter_definition(owner_account=account)
            workspace_product = cls.ensure_workspace_product(
                workspace=workspace,
                product_definition=tokenrouter,
                installed_by_account=account,
                install_source="migration" if source == "migration" else "auto",
            )
            product_user = cls.ensure_product_user(
                workspace_product=workspace_product,
                account=account,
                source="migration" if source == "migration" else "auto",
            )
            credit_account = cls.ensure_credit_account(
                product_user=product_user,
                opening_balance=account.balance,
            )
        return BootstrapResult(workspace, workspace_product, product_user, credit_account)

    @classmethod
    def backfill_existing_accounts(
        cls,
        *,
        batch_size: int = 500,
        start_id: str | None = None,
        end_id: str | None = None,
        dry_run: bool = False,
    ) -> dict:
        users = User.objects.order_by("created_at", "id")
        if start_id:
            users = users.filter(pk__gte=start_id)
        if end_id:
            users = users.filter(pk__lte=end_id)

        total = users.count()
        processed = 0
        succeeded = 0
        failed = 0
        failures: list[dict] = []
        for user in users[:batch_size]:
            processed += 1
            if dry_run:
                continue
            try:
                cls.bootstrap_account(user, source="migration")
                cls.backfill_account_product_context(user)
                succeeded += 1
            except Exception as exc:
                failed += 1
                failures.append({"account_id": str(user.pk), "error": str(exc)})
                logger.exception("Product context backfill failed for account=%s", user.pk)
        return {
            "total": total,
            "processed": processed,
            "succeeded": succeeded,
            "failed": failed,
            "dry_run": dry_run,
            "failures": failures,
        }

    @classmethod
    def backfill_account_product_context(cls, account: User) -> None:
        from gateway.models import ApiKey, RequestLog

        from apps.billing.models import CreditRechargeOrder, UserRequestQuota

        result = cls.bootstrap_account(account, source="migration")
        common = {
            "account": account,
            "product_user": result.product_user,
            "workspace_product": result.workspace_product,
        }
        ApiKey.objects.filter(user=account, account__isnull=True).update(
            **common,
            legacy_user=account,
        )
        CreditRechargeOrder.objects.filter(user=account, account__isnull=True).update(
            **common,
            credit_account=result.credit_account,
            legacy_user=account,
        )
        UserRequestQuota.objects.filter(user=account, account__isnull=True).update(**common)
        RequestLog.objects.filter(user=account, account__isnull=True).update(
            **common,
            legacy_user=account,
            owner_workspace_id_snapshot=result.workspace.id,
            product_definition_id_snapshot=result.workspace_product.product_definition_id,
        )


def product_context_for_account(account: User) -> BootstrapResult:
    return ProductInstallationService.bootstrap_account(account)
