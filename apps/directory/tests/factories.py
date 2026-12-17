"""Synthetic, anonymised test data. Company and vessel names are invented."""

from __future__ import annotations

import io
from datetime import UTC, datetime

from openpyxl import Workbook

from apps.directory.models import Company, Service, Vessel, Voyage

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
]


def dt(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=UTC)


def add_company_sheet(wb, title, company_name, rows, *, first_col=2, notes=(), hidden=False):
    """Add a sheet in the workbook's layout.

    rows: list of tuples (service, vessel, reference, departure, arrival, sosp, eosp, steaming, remarks).
    notes: list of (data_row_index or None, text); index is 0-based into rows.
    first_col: 2 = layout starting at column B, 3 = layout starting at column C.
    """
    ws = wb.create_sheet(title)
    if hidden:
        ws.sheet_state = "hidden"
    c0 = first_col
    ws.cell(row=2, column=c0, value="Company :")
    ws.cell(row=2, column=c0 + 2, value=company_name)
    ws.cell(row=4, column=c0, value="Logo text")
    for i, h in enumerate(HEADERS):
        # Two-row header: the date columns carry their label on the second row.
        target_row = 6 if h in ("SOSP Date", "EOSP Date") else 5
        ws.cell(row=target_row, column=c0 + i, value=h)
    first = 7
    for n, r in enumerate(rows):
        ws.cell(row=first + n, column=c0, value=n + 1)
        for i, value in enumerate(r):
            if isinstance(value, datetime):
                value = value.replace(tzinfo=None)
            ws.cell(row=first + n, column=c0 + 1 + i, value=value)
    footer = first + len(rows) + 2
    ws.cell(row=footer, column=c0, value="T.")
    ws.cell(row=footer + 1, column=c0, value="Fake Street 1, Test City")
    ws.cell(row=footer + 3, column=c0, value="GENERAL NOTES")
    for k, (idx, text) in enumerate(notes):
        r = footer + 4 + k
        if idx is not None:
            ws[f"D{r}"] = f'=IF(D{first + idx}="","",D{first + idx})'
        ws[f"E{r}"] = text
    return ws


def workbook_bytes(build) -> io.BytesIO:
    wb = Workbook()
    wb.active.title = "INDEX"
    wb.active["A1"] = "Contents"
    build(wb)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def company(short="ALPHA", name="Alpha Maritime Test Ltd"):
    return Company.objects.create(short_name=short, name=name)


def vessel(name="TEST STAR", comp=None):
    return Vessel.objects.create(name=name, company=comp or company())


def voyage(v=None, reference="RM-20260000001", sosp=None, eosp=None, service="RM", **kw):
    v = v or vessel()
    return Voyage.objects.create(
        company=kw.pop("company", v.company),
        vessel=v,
        service=Service.objects.get(code=service),
        reference=reference,
        sosp=sosp or dt(2026, 11, 3, 10),
        eosp=eosp,
        **kw,
    )
