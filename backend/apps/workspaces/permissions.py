from __future__ import annotations

from django.conf import settings

from apps.products.models import WorkspaceProduct
from apps.users.models import User
from apps.workspaces.models import Workspace, WorkspaceMember


def is_platform_admin(account: User | None) -> bool:
    if account is None:
        return False
    if getattr(settings, "PLATFORM_ADMIN_REQUIRE_SUPERUSER", False):
        return bool(account.is_superuser)
    return bool(account.is_superuser or account.role == "admin")


def get_workspace_role(account: User | None, workspace: Workspace | str | None) -> str:
    if account is None or workspace is None:
        return ""
    workspace_id = workspace.pk if isinstance(workspace, Workspace) else workspace
    member = WorkspaceMember.objects.filter(
        account=account,
        workspace_id=workspace_id,
        status="active",
    ).first()
    return member.role if member else ""


def can_manage_workspace(account: User | None, workspace: Workspace | str | None) -> bool:
    if is_platform_admin(account):
        return True
    return get_workspace_role(account, workspace) in {"owner", "admin"}


def can_manage_workspace_product(account: User | None, workspace_product: WorkspaceProduct | None) -> bool:
    if workspace_product is None:
        return False
    return can_manage_workspace(account, workspace_product.workspace)


def can_create_api_key(account: User | None, workspace_product: WorkspaceProduct | None) -> bool:
    if workspace_product is None or account is None:
        return False
    if is_platform_admin(account):
        return True
    role = get_workspace_role(account, workspace_product.workspace)
    if role in {"owner", "admin", "developer"}:
        return True
    return workspace_product.product_users.filter(account=account, status="active").exists()


def can_view_usage(account: User | None, workspace_product: WorkspaceProduct | None) -> bool:
    if workspace_product is None or account is None:
        return False
    if is_platform_admin(account):
        return True
    role = get_workspace_role(account, workspace_product.workspace)
    if role in {"owner", "admin", "developer", "viewer"}:
        return True
    return workspace_product.product_users.filter(account=account, status="active").exists()
