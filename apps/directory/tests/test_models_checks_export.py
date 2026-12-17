import io
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from openpyxl import load_workbook

from apps.directory.checks import check_voyages
from apps.directory.excel_export import build_month_workbook
from apps.directory.excel_import import apply_import, parse_workbook
from apps.directory.models import MonthlyNote, Vessel, Voyage, validate_imo

from .factories import company, dt, vessel, voyage

pytestmark = pytest.mark.django_db
NOV = date(2026, 11, 1)


def test_imo_checksum():
    validate_imo("9074729")  # textbook example of a valid IMO number
    with pytest.raises(ValidationError):
        validate_imo("9074728")
    with pytest.raises(ValidationError):
        validate_imo("12345")


def test_vessel_name_uppercased_and_unique_per_company():
    c = company()
    v = Vessel.objects.create(name="Test Star", company=c)
    assert v.name == "TEST STAR"
    with pytest.raises(IntegrityError), transaction.atomic():
        Vessel.objects.create(name="test star", company=c)


def test_eosp_before_sosp_rejected_by_database():
    with pytest.raises(IntegrityError), transaction.atomic():
        voyage(sosp=dt(2026, 11, 5), eosp=dt(2026, 11, 4))


def test_active_in_month():
    v = vessel()
    oct_only = voyage(v, "RM-20260000001", dt(2026, 10, 1), dt(2026, 10, 31, 23, 59))
    spans = voyage(v, "RM-20260000002", dt(2026, 10, 20), dt(2026, 11, 1, 0, 0))
    open_ = voyage(v, "RM-20260000003", dt(2026, 11, 15))
    dec = voyage(v, "RM-20260000004", dt(2026, 12, 1))
    nov = set(Voyage.objects.active_in_month(NOV))
    assert nov == {spans, open_}
    assert set(Voyage.objects.active_in_month(date(2026, 12, 1))) == {open_, dec}
    assert oct_only in Voyage.objects.active_in_month(date(2026, 10, 1))


def test_checks():
    alpha, beta = company(), company("BETA", "Beta Test")
    v = vessel("TEST STAR", alpha)
    a = voyage(v, "RM-20260000001", dt(2026, 11, 1), dt(2026, 11, 10), steaming_days=Decimal("30"))
    b = voyage(v, "RM-20260000001", dt(2026, 11, 5), company=beta)
    c = voyage(vessel("TEST MOON", alpha), "bad", dt(2026, 8, 1), steaming_days=Decimal("2"))
    w = check_voyages([a, b, c], now=dt(2026, 11, 20))
    codes = {k: {x.code for x in v} for k, v in w.items()}
    assert {"DUPLICATE_REF", "OVERLAP", "STEAMING_TOO_HIGH"} <= codes[a.id]
    assert {"DUPLICATE_REF", "OVERLAP", "OTHER_COMPANY"} <= codes[b.id]
    assert {"REF_FORMAT", "OPEN_LONG", "STEAMING_ON_OPEN"} <= codes[c.id]
    assert check_voyages([voyage(vessel("CLEAN", alpha), "RM-20260000009", dt(2026, 11, 2))], now=dt(2026, 11, 3)) == {}


def test_export_round_trip():
    v = vessel()
    voyage(
        v,
        "RM-20260000001",
        dt(2026, 11, 2, 8),
        dt(2026, 11, 20, 6),
        steaming_days=Decimal("17.9"),
        departure="PIRAEUS",
        arrival="SINGAPORE",
        general_note="Test note",
    )
    voyage(v, "WR-20260000002", dt(2026, 11, 21, 12), service="WR")
    MonthlyNote.objects.create(company=v.company, month=NOV, text="Unlinked test note")
    data = build_month_workbook(NOV)

    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames[0] == "FLEET" and "ALPHA" in wb.sheetnames
    values = [c.value for row in wb["ALPHA"].iter_rows() for c in row if c.value is not None]
    assert "RM-20260000001" in values and "…" in values and "Unlinked test note" in values

    # The exported file can be imported back without changes.
    parsed = parse_workbook(io.BytesIO(data))
    assert not parsed.error_count
    summary = apply_import(parsed.to_json(), NOV)
    assert summary.voyages_created == 0 and summary.voyages_unchanged == 2 and not summary.conflicts
    assert summary.notes_created == 0
