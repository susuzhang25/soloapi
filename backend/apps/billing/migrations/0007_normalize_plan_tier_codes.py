from decimal import Decimal, InvalidOperation

from django.db import migrations


def yearly_slug(monthly_plan):
    if monthly_plan.slug.endswith("-monthly"):
        return f"{monthly_plan.slug[:-8]}-yearly"
    if monthly_plan.slug.endswith("-month"):
        return f"{monthly_plan.slug[:-6]}-year"
    return f"{monthly_plan.slug}-yearly"


def yearly_price(monthly_price, tier):
    price = monthly_price * Decimal("12")
    price *= Decimal("1") - (tier.annual_discount_percent / Decimal("100"))
    price *= Decimal("1") - (tier.activity_discount_percent / Decimal("100"))
    return price.quantize(Decimal("0.01"))


def normalize_plan_codes(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    MembershipTier = apps.get_model("billing", "MembershipTier")
    tier_codes = set(MembershipTier.objects.values_list("code", flat=True))
    tier_names = {tier.name.strip().lower(): tier.code for tier in MembershipTier.objects.all()}

    for plan in Plan.objects.all():
        metadata = dict(plan.metadata or {})
        current = (plan.plan_code or "").strip().lower()
        next_code = current if current in tier_codes else ""
        tier_name = str(metadata.get("tier_name") or "").strip().lower()
        if not next_code and tier_name in tier_names:
            next_code = tier_names[tier_name]
        if not next_code:
            slug = (plan.slug or "").strip().lower()
            for code in tier_codes:
                if slug == code or slug.startswith(f"{code}-") or slug.startswith(f"{code}_"):
                    next_code = code
                    break
        if next_code and next_code != current:
            plan.plan_code = next_code
            plan.save(update_fields=["plan_code", "updated_at"])


def create_auto_yearly_plans(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    MembershipTier = apps.get_model("billing", "MembershipTier")
    tiers = {tier.code: tier for tier in MembershipTier.objects.all()}

    monthly_plans = Plan.objects.filter(billing_interval="month").exclude(plan_code="")
    for monthly in monthly_plans:
        tier = tiers.get(monthly.plan_code)
        if not tier:
            continue
        if Plan.objects.filter(
            workspace_product=monthly.workspace_product,
            plan_code=monthly.plan_code,
            billing_interval="year",
        ).exists():
            continue
        metadata = dict(monthly.metadata or {})
        try:
            monthly_price = Decimal(str(metadata.get("price_amount") or "0"))
        except (InvalidOperation, ValueError):
            continue
        if monthly_price <= 0:
            continue
        tier_benefits = tier.benefits if isinstance(tier.benefits, list) else []
        Plan.objects.create(
            workspace_product=monthly.workspace_product,
            slug=yearly_slug(monthly),
            name=f"{tier.name} Yearly",
            description=monthly.description or tier.description,
            plan_code=tier.code,
            monthly_credits=monthly.monthly_credits * Decimal("12"),
            billing_interval="year",
            is_active=monthly.is_active,
            sort_order=monthly.sort_order,
            metadata={
                "tier_name": tier.name,
                "benefits": [str(item) for item in tier_benefits if str(item).strip()],
                "badge": tier.badge,
                "highlighted": tier.highlighted,
                "annual_discount_percent": str(tier.annual_discount_percent),
                "activity_discount_percent": str(tier.activity_discount_percent),
                "price_amount": str(yearly_price(monthly_price, tier)),
                "price_currency": str(metadata.get("price_currency") or "USD").upper(),
                "auto_generated_yearly": True,
                "monthly_plan_id": str(monthly.id),
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0006_membershiptier"),
    ]

    operations = [
        migrations.RunPython(normalize_plan_codes, reverse_code=migrations.RunPython.noop),
        migrations.RunPython(create_auto_yearly_plans, reverse_code=migrations.RunPython.noop),
    ]
