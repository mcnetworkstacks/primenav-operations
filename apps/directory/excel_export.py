"""Export of one month to Excel, one sheet per company, in the familiar column order."""

from __future__ import annotations

import io
import re
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import Company, MonthlyNote, Voyage, month_bounds

HEADERS = [
    "A/A",
    "Service Provided",
    "Vessel's Name",
    "Reference Number",
    "Departure",
    "Arrival",
    "SOSP Date",
    "EOSP Date",
    "Steaming Days",
    "Remarks",
    "General notes",
]
WIDTHS = [6, 10, 22, 20, 18, 18, 17, 17, 10, 30, 40]
DT_FORMAT = 'dd-mm-yy hh:mm"z"'
HEADER_FILL = PatternFill("solid", fgColor="0B3A5B")
OPEN_MARK = "…"


def _sheet_title(name: str, used: set[str]) -> str:
    title = re.sub(r"[\[\]:*?/\\]", "-", name)[:31] or "Sheet"
    base, n = title, 2
    while title.lower() in used:
        suffix = f" ({n})"
        title = base[: 31 - len(suffix)] + suffix
        n += 1
    used.add(title.lower())
    return title


def _naive(dt):
    # Excel has no time zones; values are UTC, as marked by the "z" in the format.
    return dt.replace(tzinfo=None) if dt else None


def build_month_workbook(month: date, companies=None) -> bytes:
    start, end = month_bounds(month)
    voyages = (
        Voyage.objects.active_in_month(month).select_related("company", "vessel", "service").order_by("sosp", "id")
    )
    notes = MonthlyNote.objects.filter(month=month).select_related("company", "vessel", "service")
    if companies is not None:
        voyages = voyages.filter(company__in=companies)
        notes = notes.filter(company__in=companies)
    by_company: dict[int, list] = {}
    for v in voyages:
        by_company.setdefault(v.company_id, []).append(v)
    notes_by_company: dict[int, list] = {}
    for n in notes:
        notes_by_company.setdefault(n.company_id, []).append(n)
    company_ids = set(by_company) | set(notes_by_company)
    company_list = list(Company.objects.filter(pk__in=company_ids))

    wb = Workbook()
    summary = wb.active
    summary.title = "FLEET"
    summary.append([f"Operation Directory {month:%B %Y}"])
    summary["A1"].font = Font(bold=True, size=14)
    summary.append([])
    summary.append(
        ["Company (short)", "Company name", "Vessels with voyages", "Voyages", "Open voyages", "Vessels in fleet"]
    )
    for c in summary[3]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEADER_FILL
    for company in company_list:
        vs = by_company.get(company.pk, [])
        summary.append(
            [
                company.short_name,
                company.name,
                len({v.vessel_id for v in vs}),
                len(vs),
                sum(1 for v in vs if v.eosp is None),
                company.vessels.filter(status="ACTIVE").count(),
            ]
        )
    for i, w in enumerate([18, 45, 20, 10, 14, 16], start=1):
        summary.column_dimensions[get_column_letter(i)].width = w

    used = {"fleet"}
    for company in company_list:
        ws = wb.create_sheet(_sheet_title(company.short_name, used))
        ws.append(["Company :", company.name])
        ws.append(["Month :", f"{month:%m/%Y}", "", "Charges :", "Per Month"])
        ws.append([f"Exported (UTC times). Voyages active between {start:%d-%m-%Y} and {end:%d-%m-%Y} (exclusive)."])
        ws.append([])
        ws.append(HEADERS)
        ws["A1"].font = ws["A2"].font = Font(bold=True)
        for c in ws[5]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = HEADER_FILL
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for i, v in enumerate(by_company.get(company.pk, []), start=1):
            ws.append(
                [
                    i,
                    v.service.code,
                    v.vessel.name,
                    v.reference,
                    v.departure,
                    v.arrival,
                    _naive(v.sosp),
                    _naive(v.eosp) if v.eosp else OPEN_MARK,
                    float(v.steaming_days) if v.steaming_days is not None else None,
                    v.remarks,
                    v.general_note,
                ]
            )
            r = ws.max_row
            ws.cell(r, 7).number_format = DT_FORMAT
            if v.eosp:
                ws.cell(r, 8).number_format = DT_FORMAT
            ws.cell(r, 11).alignment = Alignment(wrap_text=True)
        company_notes = notes_by_company.get(company.pk, [])
        if company_notes:
            ws.append([])
            ws.append(["GENERAL NOTES"])
            ws.cell(ws.max_row, 1).font = Font(bold=True)
            for n in company_notes:
                # Note text in column E, as in the original workbook (the importer reads it there).
                ws.append(["", n.service.code if n.service else "", n.vessel.name if n.vessel else "", "", n.text])
        for i, w in enumerate(WIDTHS, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A6"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
