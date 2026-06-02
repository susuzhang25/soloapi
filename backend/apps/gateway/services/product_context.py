from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.conf import settings
from gateway.models import ApiKey

from apps.products.models import ProductDefinition, ProductUser, WorkspaceProduct
from apps.products.services import ProductInstallationService
from apps.users.models import User
from apps.wallet.models import CreditAccount
from apps.workspaces.models import Workspace


class ProductContextError(ValueError):
    pass


@dataclass(frozen=True)
class GatewayProductContext:
    api_key: ApiKey
    account: User
    product_user: ProductUser
    workspace_product: WorkspaceProduct
    product_definition: ProductDefinition
    owner_workspace: Workspace
    credit_account: CreditAccount | None


class GatewayContextService:
    @staticmethod
    def _uuid_or_none(value) -> str | None:
        if value in (None, ""):
            return None
        try:
            return str(uuid.UUID(str(value)))
        except (TypeError, ValueError, AttributeError):
            return None

    @staticmethod
    def resolve(api_key: ApiKey | None, *, strict: bool | None = None) -> GatewayProductContext | None:
        if api_key is None:
            return None
        strict = settings.GATEWAY_PRODUCT_CONTEXT_STRICT if strict is None else strict
        account = api_key.account or api_key.user
        product_user = api_key.product_user
        workspace_product = api_key.workspace_product

        if not account or not product_user or not workspace_product:
            if strict:
                raise ProductContextError("API key is missing product context")
            return None

        if workspace_product is None or product_user is None:
            if strict:
                raise ProductContextError("API key product context no longer exists")
            return None

        if product_user.account_id != account.pk or product_user.workspace_product_id != workspace_product.pk:
            raise ProductContextError("API key product context is inconsistent")
        if account.status != "active":
            raise ProductContextError("Account is not active")
        if workspace_product.workspace.status != "active":
            raise ProductContextError("Workspace is not active")
        if workspace_product.status != "active":
            raise ProductContextError("Workspace product is not active")
        if workspace_product.product_definition.status != "active":
            raise ProductContextError("Product definition is not active")
        if product_user.status != "active":
            raise ProductContextError("Product user is not active")

        credit_account = CreditAccount.objects.filter(
            product_user=product_user,
            workspace_product=workspace_product,
            account=account,
            status="active",
        ).first()
        return GatewayProductContext(
            api_key=api_key,
            account=account,
            product_user=product_user,
            workspace_product=workspace_product,
            product_definition=workspace_product.product_definition,
            owner_workspace=workspace_product.workspace,
            credit_account=credit_account,
        )

    @staticmethod
    def ensure_credit_account(api_key: ApiKey | None) -> CreditAccount | None:
        if api_key is None:
            return None
        account = getattr(api_key, "account", None) or getattr(api_key, "user", None)
        if account is None:
            return None

        product_user_id = GatewayContextService._uuid_or_none(getattr(api_key, "product_user_id", None))
        workspace_product_id = GatewayContextService._uuid_or_none(getattr(api_key, "workspace_product_id", None))

        if product_user_id and workspace_product_id:
            credit_account = CreditAccount.objects.filter(
                product_user_id=product_user_id,
                workspace_product_id=workspace_product_id,
                account=account,
                status="active",
            ).first()
            if credit_account:
                return credit_account
            product_user = ProductUser.objects.filter(
                pk=product_user_id,
                workspace_product_id=workspace_product_id,
                account=account,
            ).first()
            if product_user:
                return ProductInstallationService.ensure_credit_account(product_user=product_user)

        if not isinstance(api_key, ApiKey):
            return None

        product_context = ProductInstallationService.bootstrap_account(account)
        update_fields: list[str] = []
        if api_key.account_id is None:
            api_key.account = account
            update_fields.append("account")
        if api_key.workspace_product_id is None:
            api_key.workspace_product = product_context.workspace_product
            update_fields.append("workspace_product")
        if api_key.product_user_id is None:
            api_key.product_user = product_context.product_user
            update_fields.append("product_user")
        if update_fields:
            api_key.save(update_fields=update_fields)
        return product_context.credit_account
