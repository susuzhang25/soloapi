from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.test import Client
from gateway.api.deps import _store_token

from apps.billing.models import CreditPackage
from apps.products.config_versions import (
    ProductConfigSnapshotService,
    ProductConfigVersionService,
    ProductReleaseService,
    stable_config_hash,
)
from apps.products.models import ProductConfigVersion, ProductDefinition, ProductRelease, WorkspaceProduct
from apps.users.models import User
from apps.workspaces.models import Workspace, WorkspaceMember


def _workspace_product(username: str = "version-owner") -> tuple[User, Workspace, WorkspaceProduct]:
    user = User.objects.create_user(username=username, password="pw")
    workspace = Workspace.objects.create(
        name=f"{username} workspace",
        slug=f"{username}-workspace",
        type="team",
        owner_account=user,
    )
    WorkspaceMember.objects.create(workspace=workspace, account=user, role="owner", status="active")
    definition = ProductDefinition.objects.create(
        publisher_workspace=workspace,
        slug=f"{username}-product",
        name=f"{username} product",
        type="app",
        status="active",
        visibility="workspace",
        default_capabilities={"database": True, "billing": True, "payment": True, "product_user_management": True},
    )
    product = WorkspaceProduct.objects.create(
        workspace=workspace,
        product_definition=definition,
        instance_name=definition.name,
        status="active",
        enabled_capabilities=definition.default_capabilities,
        capability_settings={
            "billing": {"inherit_platform_packages": False},
            "payment": {"inherit_platform_payment": True},
        },
    )
    return user, workspace, product


@pytest.mark.django_db(transaction=True)
def test_config_snapshot_includes_normalized_settings_and_product_packages():
    _, _, product = _workspace_product("snapshot-owner")
    package = CreditPackage.objects.create(
        workspace_product=product,
        name="Starter",
        package_type="mixed",
        price_amount=Decimal("19.00"),
        credit_amount=Decimal("100.000000"),
        request_count=20,
        model_scope="gpt-*",
        is_active=True,
    )

    snapshot = ProductConfigSnapshotService.build(product)

    assert snapshot["schema_version"] == 1
    assert snapshot["product"]["id"] == str(product.id)
    assert snapshot["billing"]["config"]["inherit_platform_packages"] is False
    assert snapshot["billing"]["packages"][0]["id"] == str(package.id)
    assert snapshot["billing"]["packages"][0]["price_amount"] == "19.00"
    assert snapshot["payment"]["inherit_platform_payment"] is True
    assert stable_config_hash(snapshot)


@pytest.mark.django_db(transaction=True)
def test_create_config_version_updates_draft_pointer_and_diff_summary():
    user, _, product = _workspace_product("config-version-owner")

    first = ProductConfigVersionService.create_from_current(workspace_product=product, created_by=user)
    product.refresh_from_db()
    assert first.version == 1
    assert product.draft_config_version == first
    assert first.change_type == "runtime"
    assert first.diff_summary["old_hash"] == ""

    product.capability_settings = {
        **product.capability_settings,
        "scenes": {"ppt_export": {"route": "/api/tasks/ppt-export"}},
    }
    product.save(update_fields=["capability_settings", "updated_at"])
    second = ProductConfigVersionService.create_from_current(workspace_product=product, created_by=user)

    assert second.version == 2
    assert second.change_type == "structural"
    assert second.requires_code_patch is True
    assert "scenes" in second.diff_summary["changed_sections"]


@pytest.mark.django_db(transaction=True)
def test_release_publish_live_and_rollback_between_snapshots():
    user, _, product = _workspace_product("release-owner")
    first_config = ProductConfigVersionService.create_from_current(workspace_product=product, created_by=user)
    first_release = ProductReleaseService.create_release(
        workspace_product=product,
        config_version=first_config,
        version="0.1.0",
        code_ref_type="commit",
        code_ref="abc123",
        created_by=user,
    )
    ProductReleaseService.publish_testing(first_release)
    ProductReleaseService.publish_live(first_release)

    product.capability_settings = {
        **product.capability_settings,
        "payment": {"inherit_platform_payment": False, "enabled_payment_providers": ["stripe"]},
    }
    product.save(update_fields=["capability_settings", "updated_at"])
    second_config = ProductConfigVersionService.create_from_current(workspace_product=product, created_by=user)
    second_release = ProductReleaseService.create_release(
        workspace_product=product,
        config_version=second_config,
        version="0.2.0",
        created_by=user,
    )
    ProductReleaseService.publish_testing(second_release)
    ProductReleaseService.publish_live(second_release)

    first_release.refresh_from_db()
    second_release.refresh_from_db()
    product.refresh_from_db()
    assert first_release.status == "archived"
    assert second_release.status == "live"
    assert product.live_release == second_release

    ProductReleaseService.rollback_live(current_release=second_release, target_release=first_release)

    first_release.refresh_from_db()
    second_release.refresh_from_db()
    product.refresh_from_db()
    assert first_release.status == "live"
    assert second_release.status == "rolled_back"
    assert product.live_release == first_release


@pytest.mark.django_db(transaction=True)
def test_release_state_machine_rejects_invalid_transitions():
    user, _, product = _workspace_product("state-machine-owner")
    config = ProductConfigVersionService.create_from_current(workspace_product=product, created_by=user)
    release = ProductReleaseService.create_release(
        workspace_product=product,
        config_version=config,
        version="0.1.0",
        created_by=user,
    )

    with pytest.raises(ValueError, match="publish to live"):
        ProductReleaseService.publish_live(release)

    ProductReleaseService.publish_testing(release)
    ProductReleaseService.publish_live(release)

    with pytest.raises(ValueError, match="publish to testing"):
        ProductReleaseService.publish_testing(release)

    draft_release = ProductReleaseService.create_release(
        workspace_product=product,
        config_version=config,
        version="0.2.0",
        created_by=user,
    )
    with pytest.raises(ValueError, match="rollback to"):
        ProductReleaseService.rollback_live(current_release=release, target_release=draft_release)


@pytest.mark.django_db(transaction=True)
def test_initial_live_release_avoids_existing_initial_version_conflict():
    user, _, product = _workspace_product("initial-conflict-owner")
    config = ProductConfigVersionService.create_from_current(workspace_product=product, created_by=user)
    existing = ProductReleaseService.create_release(
        workspace_product=product,
        config_version=config,
        version="initial",
        created_by=user,
    )

    release = ProductReleaseService.ensure_initial_live_release(workspace_product=product, created_by=user)

    existing.refresh_from_db()
    assert existing.status == "draft"
    assert release.version == "initial-2"
    assert release.status == "live"


@pytest.mark.django_db(transaction=True)
def test_product_versioning_api_create_release_and_publish_live():
    user, workspace, product = _workspace_product("version-api-owner")
    _store_token("version-api-token", str(user.pk))
    client = Client(HTTP_AUTHORIZATION="Bearer version-api-token")

    create_config = client.post(
        f"/api/workspaces/{workspace.pk}/products/{product.pk}/config/versions",
        data=json.dumps({"name": "Ready for release"}),
        content_type="application/json",
    )
    assert create_config.status_code == 200
    config_id = create_config.json()["id"]

    create_release = client.post(
        f"/api/workspaces/{workspace.pk}/products/{product.pk}/releases",
        data=json.dumps(
            {
                "version": "0.1.0",
                "config_version_id": config_id,
                "code_ref_type": "manual",
                "code_ref": "manual-v0.1.0",
            }
        ),
        content_type="application/json",
    )
    assert create_release.status_code == 200
    release_id = create_release.json()["id"]

    direct_publish = client.post(
        f"/api/workspaces/{workspace.pk}/products/{product.pk}/releases/{release_id}/publish-live"
    )
    assert direct_publish.status_code == 400

    publish_testing = client.post(
        f"/api/workspaces/{workspace.pk}/products/{product.pk}/releases/{release_id}/publish-testing"
    )
    assert publish_testing.status_code == 200
    assert publish_testing.json()["status"] == "testing"

    publish = client.post(f"/api/workspaces/{workspace.pk}/products/{product.pk}/releases/{release_id}/publish-live")
    assert publish.status_code == 200
    assert publish.json()["status"] == "live"

    product.refresh_from_db()
    assert ProductConfigVersion.objects.filter(workspace_product=product).count() == 1
    assert ProductRelease.objects.filter(workspace_product=product, status="live").count() == 1
    assert str(product.live_release_id) == release_id


@pytest.mark.django_db(transaction=True)
def test_product_versioning_api_rolls_back_to_published_release():
    user, workspace, product = _workspace_product("rollback-api-owner")
    _store_token("rollback-api-token", str(user.pk))
    client = Client(HTTP_AUTHORIZATION="Bearer rollback-api-token")

    first_config = ProductConfigVersionService.create_from_current(workspace_product=product, created_by=user)
    first_release = ProductReleaseService.create_release(
        workspace_product=product,
        config_version=first_config,
        version="0.1.0",
        created_by=user,
    )
    ProductReleaseService.publish_testing(first_release)
    ProductReleaseService.publish_live(first_release)

    product.capability_settings = {
        **product.capability_settings,
        "payment": {"inherit_platform_payment": False},
    }
    product.save(update_fields=["capability_settings", "updated_at"])
    second_config = ProductConfigVersionService.create_from_current(workspace_product=product, created_by=user)
    second_release = ProductReleaseService.create_release(
        workspace_product=product,
        config_version=second_config,
        version="0.2.0",
        created_by=user,
    )
    ProductReleaseService.publish_testing(second_release)
    ProductReleaseService.publish_live(second_release)

    rollback = client.post(
        f"/api/workspaces/{workspace.pk}/products/{product.pk}/releases/{second_release.pk}/rollback",
        data=json.dumps({"target_release_id": str(first_release.pk)}),
        content_type="application/json",
    )

    assert rollback.status_code == 200
    assert rollback.json()["status"] == "live"
    assert rollback.json()["version"] == "0.1.0"
