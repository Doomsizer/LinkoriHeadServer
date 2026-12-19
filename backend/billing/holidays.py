from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q
from django.utils import timezone

from .models import HolidayCampaign, Plan


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat().replace("+00:00", "Z")


def get_active_holiday_campaign(now=None) -> HolidayCampaign | None:
    now = now or timezone.now()
    return (
        HolidayCampaign.objects.filter(is_active=True)
        .filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gte=now))
        .order_by("-created_at", "-id")
        .first()
    )


def serialize_holiday_campaign(campaign: HolidayCampaign | None) -> dict:
    if campaign is None:
        return {
            "active": False,
            "name": "",
            "theme_enabled": False,
            "banner_title": "",
            "banner_text": "",
            "discount_percent": 0,
            "discount_label": "",
            "starts_at": None,
            "ends_at": None,
        }

    return {
        "active": True,
        "name": campaign.name,
        "theme_enabled": campaign.theme_enabled,
        "banner_title": campaign.banner_title,
        "banner_text": campaign.banner_text,
        "discount_percent": max(0, min(90, int(campaign.discount_percent or 0))),
        "discount_label": campaign.discount_label,
        "starts_at": _iso_utc(campaign.starts_at),
        "ends_at": _iso_utc(campaign.ends_at),
    }


@dataclass(frozen=True)
class PlanPricing:
    base_kopeks: int
    final_kopeks: int
    discount_percent: int
    discount_label: str
    discount_ends_at: datetime | None


def get_plan_pricing(plan: Plan, now=None) -> PlanPricing:
    base_kopeks = int(plan.price_kopeks or 0)
    campaign = get_active_holiday_campaign(now)
    percent = 0
    if campaign is not None and (campaign.include_trial or not plan.is_trial):
        percent = max(0, min(90, int(campaign.discount_percent or 0)))

    if base_kopeks <= 0 or percent <= 0:
        return PlanPricing(
            base_kopeks=base_kopeks,
            final_kopeks=base_kopeks,
            discount_percent=0,
            discount_label="",
            discount_ends_at=None,
        )

    final_kopeks = (base_kopeks * (100 - percent) + 50) // 100
    if final_kopeks >= base_kopeks:
        return PlanPricing(
            base_kopeks=base_kopeks,
            final_kopeks=base_kopeks,
            discount_percent=0,
            discount_label="",
            discount_ends_at=None,
        )

    return PlanPricing(
        base_kopeks=base_kopeks,
        final_kopeks=final_kopeks,
        discount_percent=percent,
        discount_label=(campaign.discount_label or "Скидка").strip(),
        discount_ends_at=campaign.ends_at,
    )
