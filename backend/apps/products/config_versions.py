from __future__ import annotations

import hashlib
import json
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.db.models import Max
from django.utils import timezone

from apps.billing.models import CreditPackage
from apps.products.models import ProductConfigVersion, ProductRelease, WorkspaceProduct
from apps.products.services import product_billing_config, product_model_config, product_payment_config


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return int(value.timestamp())
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def stable_config_hash(snapshot: dict) -> str:
    payload = json.dumps(_json_safe(snapshot), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ProductConfigSnapshotService:
    SCHEMA_VERSION = 1

    @classmethod
    def build(cls, workspace_product: WorkspaceProduct) -> dict:
        workspace_product = (
            WorkspaceProduct.objects.select_related("workspace", "product_definition")
            .prefetch_related("deployment_bindings", "credit_packages")
            .get(pk=workspace_product.pk)
        )
        definition = workspace_product.product_definition
        return _json_safe(
            {
                "schema_version": cls.SCHEMA_VERSION,
                "product": {
                    "id": str(workspace_product.id),
                    "workspace_id": str(workspace_product.workspace_id),
                    "product_definition_id": str(definition.id),
                    "slug": definition.slug,
                    "name": workspace_product.instance_name or definition.name,
                    "type": definition.type,
                    "status": workspace_product.status,
                    "visibility": definition.visibility,
                    "install_source": workspace_product.install_source,
                },
                "capabilities": dict(workspace_product.enabled_capabilities or {}),
                "ai_gateway": product_model_config(workspace_product),
                "billing": {
                    "config": product_billing_config(workspace_product),
                    "packages": cls._package_snapshots(workspace_product),
                },
                "payment": product_payment_config(workspace_product),
                "scenes": cls._merged_settings_section(workspace_product, "scenes"),
                "infra": {
                    **cls._merged_settings_section(workspace_product, "infra"),
                    "database": cls._database_snapshot(workspace_product),
                    "deployment_bindings": cls._deployment_binding_snapshots(workspace_product),
                },
                "settings": dict(workspace_product.settings or {}),
            }
        )

    @staticmethod
    def _settings_section(workspace_product: WorkspaceProduct, key: str) -> dict:
        settings = workspace_product.settings if isinstance(workspace_product.settings, dict) else {}
        value = settings.get(key) or {}
        return dict(value) if isinstance(value, dict) else {}

    @classmethod
    def _merged_settings_section(cls, workspace_product: WorkspaceProduct, key: str) -> dict:
        capability_settings = (
            workspace_product.capability_settings if isinstance(workspace_product.capability_settings, dict) else {}
        )
        value = capability_settings.get(key) or {}
        capability_section = dict(value) if isinstance(value, dict) else {}
        return {**cls._settings_section(workspace_product, key), **capability_section}

    @staticmethod
    def _package_snapshots(workspace_product: WorkspaceProduct) -> list[dict]:
        packages = CreditPackage.objects.filter(workspace_product=workspace_product).order_by("sort_order", "created_at")
        return [
            {
                "id": str(package.id),
                "name": package.name,
                "description": package.description,
                "package_type": package.package_type,
                "price_amount": package.price_amount,
                "price_currency": package.price_currency,
                "credit_amount": package.credit_amount,
                "request_count": package.request_count,
                "model_scope": package.model_scope,
                "valid_days": package.valid_days,
                "is_active": package.is_active,
                "sort_order": package.sort_order,
                "created_at": package.created_at,
                "updated_at": package.updated_at,
            }
            for package in packages
        ]

    @staticmethod
    def _database_snapshot(workspace_product: WorkspaceProduct) -> dict | None:
        product_database = (
            workspace_product.databases.select_related("database_service")
            .exclude(status="archived")
            .order_by("-created_at")
            .first()
        )
        if not product_database:
            return None
        service = product_database.database_service
        return {
            "id": str(product_database.id),
            "database_service_id": str(product_database.database_service_id),
            "database_service_name": service.name if service else "",
            "name": product_database.name,
            "display_name": product_database.display_name,
            "status": product_database.status,
            "table_count": product_database.table_count,
            "external_database_id": product_database.external_database_id,
            "container_name": product_database.container_name,
        }

    @staticmethod
    def _deployment_binding_snapshots(workspace_product: WorkspaceProduct) -> list[dict]:
        bindings = workspace_product.deployment_bindings.select_related("deployment_integration").order_by(
            "environment", "component_type", "name"
        )
        return [
            {
                "id": str(binding.id),
                "deployment_integration_id": str(binding.deployment_integration_id),
                "deployment_integration_provider": binding.deployment_integration.provider,
                "deployment_integration_name": binding.deployment_integration.name,
                "environment": binding.environment,
                "component_type": binding.component_type,
                "name": binding.name,
                "url": binding.url,
                "status": binding.status,
                "notes": binding.notes,
                "metadata": binding.metadata or {},
            }
            for binding in bindings
        ]


class ProductConfigDiffService:
    @staticmethod
    def diff(old_snapshot: dict | None, new_snapshot: dict) -> dict:
        old_snapshot = old_snapshot or {}
        changed_sections = []
        for key in sorted(set(old_snapshot.keys()) | set(new_snapshot.keys())):
            if old_snapshot.get(key) != new_snapshot.get(key):
                changed_sections.append(key)
        return {
            "changed_sections": changed_sections,
            "section_count": len(changed_sections),
            "old_hash": stable_config_hash(old_snapshot) if old_snapshot else "",
            "new_hash": stable_config_hash(new_snapshot),
        }


class ProductConfigClassifier:
    RUNTIME_SECTIONS = {"capabilities", "ai_gateway", "billing", "payment"}
    STRUCTURAL_SECTIONS = {"scenes"}
    INFRA_SECTIONS = {"infra"}

    @classmethod
    def classify(cls, diff_summary: dict) -> tuple[str, bool]:
        changed = set(diff_summary.get("changed_sections") or [])
        buckets = set()
        if changed & cls.RUNTIME_SECTIONS:
            buckets.add("runtime")
        if changed & cls.STRUCTURAL_SECTIONS:
            buckets.add("structural")
        if changed & cls.INFRA_SECTIONS:
            buckets.add("infra")
        if not buckets:
            buckets.add("runtime")
        if len(buckets) > 1:
            return "mixed", "structural" in buckets or "infra" in buckets
        change_type = next(iter(buckets))
        return change_type, change_type in {"structural", "infra"}


class ProductConfigVersionService:
    CREATE_RETRY_LIMIT = 3

    @staticmethod
    def latest_for(workspace_product: WorkspaceProduct) -> ProductConfigVersion | None:
        return workspace_product.config_versions.order_by("-version").first()

    @classmethod
    def create_from_current(
        cls,
        *,
        workspace_product: WorkspaceProduct,
        created_by=None,
        name: str = "",
    ) -> ProductConfigVersion:
        last_error = None
        for _ in range(cls.CREATE_RETRY_LIMIT):
            try:
                return cls._create_from_current_once(
                    workspace_product=workspace_product,
                    created_by=created_by,
                    name=name,
                )
            except IntegrityError as exc:
                last_error = exc
        raise ValueError("Could not allocate a unique config version") from last_error

    @classmethod
    def _create_from_current_once(
        cls,
        *,
        workspace_product: WorkspaceProduct,
        created_by=None,
        name: str = "",
    ) -> ProductConfigVersion:
        with db_transaction.atomic():
            locked_product = (
                WorkspaceProduct.objects.select_for_update()
                .select_related("workspace", "product_definition")
                .get(pk=workspace_product.pk)
            )
            snapshot = ProductConfigSnapshotService.build(locked_product)
            latest = cls.latest_for(locked_product)
            old_snapshot = latest.config_json if latest else None
            diff_summary = ProductConfigDiffService.diff(old_snapshot, snapshot)
            if latest is None:
                change_type, requires_code_patch = "runtime", False
            else:
                change_type, requires_code_patch = ProductConfigClassifier.classify(diff_summary)
            next_version = (
                locked_product.config_versions.aggregate(max_version=Max("version"))["max_version"] or 0
            ) + 1
            config_version = ProductConfigVersion.objects.create(
                workspace_product=locked_product,
                version=next_version,
                name=name.strip() or f"config v{next_version}",
                config_json=snapshot,
                config_hash=stable_config_hash(snapshot),
                change_type=change_type,
                requires_code_patch=requires_code_patch,
                diff_summary=diff_summary,
                created_by=created_by,
            )
            locked_product.draft_config_version = config_version
            locked_product.save(update_fields=["draft_config_version", "updated_at"])
            return config_version

    @classmethod
    def ensure_initial_version(
        cls,
        *,
        workspace_product: WorkspaceProduct,
        created_by=None,
    ) -> ProductConfigVersion:
        latest = cls.latest_for(workspace_product)
        if latest:
            return latest
        return cls.create_from_current(workspace_product=workspace_product, created_by=created_by, name="Initial config")


class ProductReleaseService:
    TESTING_SOURCE_STATUSES = {"draft", "testing"}
    LIVE_SOURCE_STATUSES = {"testing", "live"}
    ROLLBACK_TARGET_STATUSES = {"archived", "rolled_back"}

    @staticmethod
    def _ensure_status(release: ProductRelease, allowed: set[str], action: str) -> None:
        if release.status not in allowed:
            allowed_text = ", ".join(sorted(allowed))
            raise ValueError(f"Cannot {action} release in status '{release.status}'. Allowed statuses: {allowed_text}")

    @staticmethod
    def create_release(
        *,
        workspace_product: WorkspaceProduct,
        config_version: ProductConfigVersion,
        version: str,
        code_ref_type: str = "manual",
        code_ref: str = "",
        release_notes: str = "",
        created_by=None,
    ) -> ProductRelease:
        if config_version.workspace_product_id != workspace_product.pk:
            raise ValueError("Config version does not belong to this product")
        if code_ref_type not in {choice[0] for choice in ProductRelease.CODE_REF_TYPE_CHOICES}:
            raise ValueError("Invalid code_ref_type")
        version = version.strip()
        if not version:
            raise ValueError("Release version is required")
        try:
            return ProductRelease.objects.create(
                workspace_product=workspace_product,
                version=version,
                code_ref_type=code_ref_type,
                code_ref=code_ref.strip(),
                config_version=config_version,
                config_snapshot=config_version.config_json,
                config_hash=config_version.config_hash,
                status="draft",
                release_notes=release_notes,
                created_by=created_by,
            )
        except IntegrityError as exc:
            raise ValueError("Release version already exists for this product") from exc

    @staticmethod
    def publish_testing(release: ProductRelease) -> ProductRelease:
        with db_transaction.atomic():
            release = ProductRelease.objects.select_for_update().get(pk=release.pk)
            workspace_product = WorkspaceProduct.objects.select_for_update().get(pk=release.workspace_product_id)
            ProductReleaseService._ensure_status(
                release,
                ProductReleaseService.TESTING_SOURCE_STATUSES,
                "publish to testing",
            )
            ProductRelease.objects.filter(workspace_product=workspace_product, status="testing").exclude(
                pk=release.pk
            ).update(status="archived")
            release.status = "testing"
            release.published_at = timezone.now()
            release.save(update_fields=["status", "published_at"])
            workspace_product.testing_release = release
            workspace_product.save(update_fields=["testing_release", "updated_at"])
            return release

    @staticmethod
    def publish_live(release: ProductRelease) -> ProductRelease:
        with db_transaction.atomic():
            release = ProductRelease.objects.select_for_update().get(pk=release.pk)
            workspace_product = WorkspaceProduct.objects.select_for_update().get(pk=release.workspace_product_id)
            ProductReleaseService._ensure_status(
                release,
                ProductReleaseService.LIVE_SOURCE_STATUSES,
                "publish to live",
            )
            ProductRelease.objects.filter(workspace_product=workspace_product, status="live").exclude(
                pk=release.pk
            ).update(status="archived")
            release.status = "live"
            release.published_at = timezone.now()
            release.save(update_fields=["status", "published_at"])
            workspace_product.live_release = release
            if workspace_product.testing_release_id == release.pk:
                workspace_product.testing_release = None
                workspace_product.save(update_fields=["testing_release", "live_release", "updated_at"])
            else:
                workspace_product.save(update_fields=["live_release", "updated_at"])
            return release

    @staticmethod
    def rollback_live(*, current_release: ProductRelease, target_release: ProductRelease) -> ProductRelease:
        if current_release.workspace_product_id != target_release.workspace_product_id:
            raise ValueError("Target release does not belong to this product")
        if current_release.pk == target_release.pk:
            raise ValueError("Rollback target must be different from the current live release")
        with db_transaction.atomic():
            current_release = ProductRelease.objects.select_for_update().get(pk=current_release.pk)
            target_release = ProductRelease.objects.select_for_update().get(pk=target_release.pk)
            workspace_product = WorkspaceProduct.objects.select_for_update().get(pk=target_release.workspace_product_id)
            ProductReleaseService._ensure_status(current_release, {"live"}, "rollback from")
            if workspace_product.live_release_id != current_release.pk:
                raise ValueError("Current release is not bound as the live release")
            ProductReleaseService._ensure_status(
                target_release,
                ProductReleaseService.ROLLBACK_TARGET_STATUSES,
                "rollback to",
            )
            ProductRelease.objects.filter(workspace_product=workspace_product, status="live").exclude(
                pk=target_release.pk
            ).update(status="rolled_back")
            target_release.status = "live"
            target_release.published_at = timezone.now()
            target_release.save(update_fields=["status", "published_at"])
            workspace_product.live_release = target_release
            workspace_product.save(update_fields=["live_release", "updated_at"])
            return target_release

    @classmethod
    def ensure_initial_live_release(
        cls,
        *,
        workspace_product: WorkspaceProduct,
        created_by=None,
    ) -> ProductRelease:
        if workspace_product.live_release_id:
            return workspace_product.live_release
        config_version = ProductConfigVersionService.ensure_initial_version(
            workspace_product=workspace_product,
            created_by=created_by,
        )
        release_version = cls._next_initial_release_version(workspace_product)
        release = cls.create_release(
            workspace_product=workspace_product,
            config_version=config_version,
            version=release_version,
            code_ref_type="manual",
            code_ref="initial",
            release_notes="Initial live release generated from current product settings.",
            created_by=created_by,
        )
        release = cls.publish_testing(release)
        return cls.publish_live(release)

    @staticmethod
    def _next_initial_release_version(workspace_product: WorkspaceProduct) -> str:
        base_version = "initial"
        if not ProductRelease.objects.filter(workspace_product=workspace_product, version=base_version).exists():
            return base_version
        suffix = 2
        while ProductRelease.objects.filter(
            workspace_product=workspace_product,
            version=f"{base_version}-{suffix}",
        ).exists():
            suffix += 1
        return f"{base_version}-{suffix}"
