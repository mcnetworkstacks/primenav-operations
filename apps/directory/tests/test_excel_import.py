from datetime import date
from decimal import Decimal

import pytest

from apps.directory.excel_import import apply_import, parse_workbook
from apps.directory.models import Company, MonthlyNote, Vessel, Voyage

from .factories import add_company_sheet, dt, workbook_bytes

pytestmark = pytest.mark.django_db
NOV = date(2026, 11, 1)


def _november(wb):
    add_company_sheet(
        wb,
        "ALPHA",
        "Alpha Maritime Test Ltd",
        [
            (
                "RM",
                "Test Star",
                "RM-20260000001",
                "PIRAEUS",
                "SINGAPORE",
                dt(2026, 11, 2, 8),
                dt(2026, 11, 20, 6),
                17.9,
                "",
            ),
            ("WR", "TEST STAR", "WR-20260000002", "SINGAPORE", "BUSAN", dt(2026, 11, 21, 12), "…", None, "awaiting"),
            ("RM", "TEST MOON", "RM-20260000003", "ROTTERDAM", "SANTOS", "10-11-2026 11:00z", "...", None, ""),
            ("RM", "TEST MOON", "", "", "", None, None, None, "No voyage this month"),
        ],
        notes=[(0, "Same reference due to repairs"), (None, "Invoice details sent separately")],
    )
    add_company_sheet(
        wb,
        "BETA",
        "Beta Shipping Test SA",
        [
            ("RM", "TEST RIVER", "RM-20260000004", "HOUSTON", "LAGOS", dt(2026, 10, 28, 0), "..", None, ""),
            ("RM", "TEST RIVER", "RM-20260000004", "HOUSTON", "LAGOS", dt(2026, 10, 28, 0), "..", None, ""),
            ("XX", "TEST LAKE", "RM-20260000005", "A", "B", dt(2026, 11, 1), None, None, ""),
            ("RM", "TEST LAKE", "RM-20260000006", "A", "B", "not a date", None, None, ""),
            ("RM", "TEST LAKE", "BAD REF", "A", "B", dt(2026, 11, 5), dt(2026, 11, 4), None, ""),
        ],
        first_col=3,
    )
    add_company_sheet(
        wb, "HIDDEN", "Hidden Test Co", [("RM", "X", "RM-1", "", "", dt(2026, 11, 1), None, None, "")], hidden=True
    )


def _parse(build=_november):
    return parse_workbook(workbook_bytes(build))


def test_parse_both_layouts_and_skips_hidden_and_index():
    result = _parse()
    assert [s.sheet for s in result.sheets] == ["ALPHA", "BETA"]
    assert any(i.sheet == "INDEX" and i.level == "INFO" for i in result.issues)
    alpha, beta = result.sheets
    assert alpha.company_name == "Alpha Maritime Test Ltd"
    assert [v.reference for v in alpha.voyages] == ["RM-20260000001", "WR-20260000002", "RM-20260000003"]
    assert [v.reference for v in beta.voyages] == ["RM-20260000004"]


def test_parse_values():
    alpha = _parse().sheets[0]
    first, second, third = alpha.voyages
    assert first.vessel == "TEST STAR"
    assert first.sosp == "2026-11-02T08:00:00+00:00" and first.eosp == "2026-11-20T06:00:00+00:00"
    assert first.steaming_days == "17.900"
    assert second.eosp is None and second.remarks == "awaiting"
    assert third.sosp == "2026-11-10T11:00:00+00:00" and third.eosp is None


def test_parse_notes_and_placeholders():
    alpha = _parse().sheets[0]
    assert alpha.voyages[0].general_note == "Same reference due to repairs"
    assert alpha.notes == ["Invoice details sent separately"]
    assert [p.vessel for p in alpha.placeholders] == ["TEST MOON"]


def test_parse_reports_problems_per_row():
    issues = _parse().issues
    beta = [(i.level, i.row, i.message) for i in issues if i.sheet == "BETA"]
    levels = [lvl for lvl, _, _ in beta]
    assert levels.count("ERROR") == 3  # unknown service, unreadable SOSP, EOSP before SOSP
    assert any("Duplicate" in m for _, _, m in beta)
    assert any("Unknown service" in m for _, _, m in beta)


def test_parse_warns_on_shared_header_name():
    def build(wb):
        add_company_sheet(wb, "ONE", "Same Name Test", [])
        add_company_sheet(wb, "TWO", "Same Name Test", [])

    issues = _parse(build).issues
    assert any(i.level == "WARNING" and i.sheet == "TWO" and "also used" in i.message for i in issues)


def test_parse_excel_time_rounded_to_minute():
    def build(wb):
        add_company_sheet(
            wb,
            "ALPHA",
            "Alpha",
            [("RM", "V", "RM-20260000001", "", "", dt(2026, 11, 2, 7, 59).replace(second=59), None, None, "")],
        )

    assert _parse(build).sheets[0].voyages[0].sosp == "2026-11-02T08:00:00+00:00"


def test_apply_creates_everything_and_is_idempotent():
    parsed = _parse().to_json()
    s1 = apply_import(parsed, NOV)
    assert (s1.companies_created, s1.vessels_created, s1.voyages_created) == (2, 3, 4)
    assert s1.notes_created == 2
    assert Voyage.objects.filter(eosp__isnull=True).count() == 3
    alpha = Company.objects.get(short_name="ALPHA")
    assert alpha.import_sheet_names == ["ALPHA"]
    assert MonthlyNote.objects.filter(company=alpha, vessel__name="TEST MOON").exists()

    s2 = apply_import(_parse().to_json(), NOV)
    assert (s2.companies_created, s2.vessels_created, s2.voyages_created, s2.notes_created) == (0, 0, 0, 0)
    assert s2.voyages_unchanged == 4 and not s2.conflicts
    assert Voyage.objects.count() == 4


def test_next_month_closes_open_voyage_and_reports_conflicts():
    apply_import(_parse().to_json(), NOV)

    def december(wb):
        add_company_sheet(
            wb,
            "ALPHA",
            "Alpha Maritime Test Ltd",
            [
                (
                    "WR",
                    "TEST STAR",
                    "WR-20260000002",
                    "SINGAPORE",
                    "BUSAN",
                    dt(2026, 11, 21, 12),
                    dt(2026, 12, 3, 9),
                    11.5,
                    "",
                ),
                ("RM", "TEST MOON", "RM-20260000003", "ROTTERDAM", "SANTOS", dt(2026, 11, 11, 11), "…", None, ""),
            ],
        )

    summary = apply_import(_parse(december).to_json(), date(2026, 12, 1))
    assert summary.voyages_closed == 1
    closed = Voyage.objects.get(reference="WR-20260000002")
    assert closed.eosp == dt(2026, 12, 3, 9) and closed.steaming_days == Decimal("11.500")
    assert len(summary.conflicts) == 1 and "RM-20260000003" in summary.conflicts[0]
    assert Voyage.objects.get(reference="RM-20260000003").sosp == dt(2026, 11, 10, 11)


def test_existing_company_matched_by_sheet_name_and_vessel_reused():
    c = Company.objects.create(short_name="ALPHA SHIPPING", name="Alpha", import_sheet_names=["ALPHA"])
    Vessel.objects.create(name="TEST STAR", company=c)
    summary = apply_import(_parse().to_json(), NOV)
    assert summary.companies_created == 1  # only BETA
    assert Vessel.objects.filter(name="TEST STAR").count() == 1
    assert Voyage.objects.filter(company=c).count() == 3
