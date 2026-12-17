"""Data-quality warnings for voyages.

Warnings never block saving and never change data. They tell Operations what to look at,
mirroring the problems found in the Excel workbook.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.utils.translation import gettext as _

from .models import REFERENCE_RE, Voyage

OPEN_TOO_LONG_DAYS = 60


@dataclass(frozen=True)
class Warning:
    code: str
    message: str


def check_voyages(voyages, now: datetime | None = None) -> dict[int, list[Warning]]:
    """Return warnings per voyage id for an iterable of voyages.

    Duplicate and overlap checks look at all voyages in the database for the same
    references/vessels, not only the ones passed in.
    """
    now = now or datetime.now(UTC)
    voyages = list(voyages)
    result: dict[int, list[Warning]] = defaultdict(list)
    if not voyages:
        return {}

    refs = {v.reference for v in voyages}
    vessel_ids = {v.vessel_id for v in voyages}
    by_ref = defaultdict(list)
    for other in Voyage.objects.filter(reference__in=refs).only("id", "reference"):
        by_ref[other.reference].append(other.id)
    by_vessel = defaultdict(list)
    for other in Voyage.objects.filter(vessel_id__in=vessel_ids).only("id", "vessel_id", "sosp", "eosp"):
        by_vessel[other.vessel_id].append(other)

    for v in voyages:
        w = result[v.id]
        if not REFERENCE_RE.match(v.reference or ""):
            w.append(Warning("REF_FORMAT", _("Reference number is not in the usual format (RM-/WR- and 11 digits).")))
        if len(by_ref[v.reference]) > 1:
            w.append(Warning("DUPLICATE_REF", _("The same reference number is used by another voyage.")))
        end = v.eosp or datetime.max.replace(tzinfo=UTC)
        for o in by_vessel[v.vessel_id]:
            if o.id == v.id:
                continue
            o_end = o.eosp or datetime.max.replace(tzinfo=UTC)
            if v.sosp < o_end and o.sosp < end:
                w.append(Warning("OVERLAP", _("Overlaps in time with another voyage of the same vessel.")))
                break
        if v.vessel.company_id != v.company_id:
            w.append(Warning("OTHER_COMPANY", _("The vessel belongs to company %(c)s.") % {"c": v.vessel.company}))
        if v.is_open and now - v.sosp > timedelta(days=OPEN_TOO_LONG_DAYS):
            w.append(
                Warning("OPEN_LONG", _("Open for more than %(d)s days: is EOSP missing?") % {"d": OPEN_TOO_LONG_DAYS})
            )
        if v.is_open and v.steaming_days is not None:
            w.append(Warning("STEAMING_ON_OPEN", _("Steaming days filled in although the voyage is open.")))
        if v.eosp and v.steaming_days is not None:
            calendar_days = Decimal((v.eosp - v.sosp).total_seconds()) / Decimal(86400)
            if v.steaming_days > calendar_days + 1:
                w.append(Warning("STEAMING_TOO_HIGH", _("Steaming days exceed the days between SOSP and EOSP.")))
        if v.sosp > now + timedelta(days=1):
            w.append(Warning("FUTURE_SOSP", _("SOSP is in the future.")))
    return {k: v for k, v in result.items() if v}
