from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from gateway.models import ApiKey

from apps.products.models import ProductDefinition, ProductUser, WorkspaceProduct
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
