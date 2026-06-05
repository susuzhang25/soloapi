import os
from pathlib import Path
from typing import Any
from uuid import UUID

from cryptography import x509
from django.shortcuts import get_object_or_404
from gateway.api.deps import _require_admin
from gateway.models import PlatformDomain
from ninja import Router, Schema
from ninja.errors import HttpError

from apps.products.models import ProductDomain, WorkspaceProduct
from apps.products.services import normalize_domain, product_base_domain

router = Router(tags=["Admin"])


class PlatformDomainIn(Schema):
    domain: str
    domain_type: str = "alias"
    status: str = "active"
    notes: str = ""


class PlatformDomainPatchIn(Schema):
    status: str | None = None
    notes: str | None = None


def _ts(value) -> int | None:
    return int(value.timestamp()) if value else None


def _certificate_dir() -> Path:
    return Path(os.getenv("CADDY_CERTIFICATES_DIR") or "/caddy-data/caddy/certificates")


def _certificate_inventory() -> dict[str, dict[str, Any]]:
    root = _certificate_dir()
    certificates: dict[str, dict[str, Any]] = {}
    if not root.exists():
        return certificates
    for cert_path in root.glob("*/*/*.crt"):
        domain = cert_path.stem.lower().rstrip(".")
        info: dict[str, Any] = {
            "exists": True,
            "issuer": cert_path.parent.parent.name,
            "path": str(cert_path),
            "not_before": None,
            "not_after": None,
            "error": "",
        }
        try:
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
            info["not_before"] = _ts(cert.not_valid_before_utc)
            info["not_after"] = _ts(cert.not_valid_after_utc)
        except Exception as exc:
            info["error"] = str(exc)
        certificates[domain] = info
    return certificates


def _cert_for(domain: str, certificates: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return certificates.get(
        domain,
        {
            "exists": False,
            "issuer": "",
            "path": "",
            "not_before": None,
            "not_after": None,
            "error": "",
        },
    )


def _platform_domain_to_dict(domain: PlatformDomain, certificates: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": str(domain.id),
        "domain": domain.domain,
        "source": "platform_domain",
        "domain_type": domain.domain_type,
        "status": domain.status,
        "editable": True,
        "notes": domain.notes,
        "certificate": _cert_for(domain.domain, certificates),
        "created_at": _ts(domain.created_at),
        "updated_at": _ts(domain.updated_at),
    }


def _derived_domain_to_dict(
    *,
    domain: str,
    source: str,
    domain_type: str,
    status: str = "active",
    notes: str = "",
    certificates: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": "",
        "domain": domain,
        "source": source,
        "domain_type": domain_type,
        "status": status,
        "editable": False,
        "notes": notes,
        "certificate": _cert_for(domain, certificates),
        "created_at": None,
        "updated_at": None,
    }


def _site_domain_payload() -> dict[str, Any]:
    base_domain = product_base_domain()
    certificates = _certificate_inventory()
    items: dict[str, dict[str, Any]] = {
        base_domain: _derived_domain_to_dict(
            domain=base_domain,
            source="environment",
            domain_type="primary",
            notes="PRODUCT_BASE_DOMAIN",
            certificates=certificates,
        )
    }

    for platform_domain in PlatformDomain.objects.order_by("domain"):
        items[platform_domain.domain] = _platform_domain_to_dict(platform_domain, certificates)

    for product_domain in ProductDomain.objects.select_related("workspace_product__product_definition").order_by("domain"):
        items.setdefault(
            product_domain.domain,
            _derived_domain_to_dict(
                domain=product_domain.domain,
                source="product_domain",
                domain_type=product_domain.domain_type,
                status=product_domain.status,
                notes=product_domain.workspace_product.product_definition.slug,
                certificates=certificates,
            ),
        )

    slugs = (
        WorkspaceProduct.objects.select_related("workspace", "product_definition")
        .filter(status="active", workspace__status="active", product_definition__status="active")
        .order_by("product_definition__slug")
        .values_list("product_definition__slug", flat=True)
        .distinct()
    )
    for slug in slugs:
        domain = normalize_domain(f"{slug}.{base_domain}")
        items.setdefault(
            domain,
            _derived_domain_to_dict(
                domain=domain,
                source="product_subdomain",
                domain_type="platform_subdomain",
                notes=str(slug),
                certificates=certificates,
            ),
        )

    return {
        "product_base_domain": base_domain,
        "certificate_path": str(_certificate_dir()),
        "domains": sorted(items.values(), key=lambda item: (item["source"] != "environment", item["domain"])),
    }


@router.get("/admin/site-domains")
@_require_admin
def list_site_domains(request):
    return _site_domain_payload()


@router.post("/admin/site-domains")
@_require_admin
def create_platform_domain(request, payload: PlatformDomainIn):
    try:
        domain = normalize_domain(payload.domain)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    domain_type = (payload.domain_type or "alias").strip().lower()
    if domain_type not in {"primary", "alias"}:
        raise HttpError(400, "Invalid platform domain type")
    status = (payload.status or "active").strip().lower()
    if status not in {"active", "disabled"}:
        raise HttpError(400, "Invalid platform domain status")
    if ProductDomain.objects.filter(domain=domain).exists():
        raise HttpError(400, "Domain is already bound to a product")
    platform_domain, _ = PlatformDomain.objects.update_or_create(
        domain=domain,
        defaults={
            "domain_type": domain_type,
            "status": status,
            "notes": payload.notes or "",
        },
    )
    return _platform_domain_to_dict(platform_domain, _certificate_inventory())


@router.patch("/admin/site-domains/{domain_id}")
@_require_admin
def update_platform_domain(request, domain_id: UUID, payload: PlatformDomainPatchIn):
    domain = get_object_or_404(PlatformDomain, pk=domain_id)
    if payload.status is not None:
        status = payload.status.strip().lower()
        if status not in {"active", "disabled"}:
            raise HttpError(400, "Invalid platform domain status")
        domain.status = status
    if payload.notes is not None:
        domain.notes = payload.notes
    domain.save()
    return _platform_domain_to_dict(domain, _certificate_inventory())


@router.delete("/admin/site-domains/{domain_id}")
@_require_admin
def delete_platform_domain(request, domain_id: UUID):
    domain = get_object_or_404(PlatformDomain, pk=domain_id)
    domain.delete()
    return {"detail": "Platform domain deleted"}
