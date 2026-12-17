"""Import of the existing Excel "Operation Directory" workbook.

Two stages:
1. `parse_workbook()` reads the file and returns plain, JSON-serialisable data plus a list
   of issues. Nothing is written to the database.
2. `apply_import()` writes a previously parsed result, idempotently: running the same file
   twice creates nothing new, and a later month's file closes voyages that were open.

The parser locates columns by their header labels, so both sheet layouts of the current
workbook (columns starting at B or at C) are handled. Rows below the data area (footer,
contact details, hidden text) are never read beyond the "T." footer marker.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import REFERENCE_RE, Company, MonthlyNote, Service, Vessel, Voyage

OPEN_MARKERS = {"", "…", "...", "..", "-", "—"}
TEXT_DT_RE = re.compile(r"^\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\s+(\d{1,2}):(\d{2})\s*[zZ]?\s*$")
NOTE_REF_RE = re.compile(r"^=IF\(\s*\$?([A-Z]{1,2})\$?(\d+)\s*=")
MAX_DATA_ROWS = 80
FOOTER_MARKERS = {"T.", "GENERAL NOTES"}
HEADER_LABELS = {
    "Service Provided",
    "Vessel's Name",
    "Reference Number",
    "Departure",
    "Arrival",
    "SOSP Date",
    "EOSP Date",
    "Steaming Days",
    "Remarks",
}


@dataclass
class Issue:
    level: str  # ERROR (row not imported), WARNING (imported, check it), INFO
    sheet: str
    row: int | None
    message: str


@dataclass
class ParsedRow:
    row: int
    service: str
    vessel: str
    reference: str
    departure: str
    arrival: str
    sosp: str | None  # ISO-8601 UTC
    eosp: str | None
    steaming_days: str | None
    remarks: str
    general_note: str = ""


@dataclass
class ParsedSheet:
    sheet: str
    company_name: str
    voyages: list[ParsedRow] = field(default_factory=list)
    placeholders: list[ParsedRow] = field(default_factory=list)  # vessel rows without a voyage
    notes: list[str] = field(default_factory=list)  # general notes not linked to a voyage


@dataclass
class ParseResult:
    sheets: list[ParsedSheet]
    issues: list[Issue]

    def to_json(self) -> dict:
        return {"sheets": [asdict(s) for s in self.sheets], "issues": [asdict(i) for i in self.issues]}

    @property
    def error_count(self):
        return sum(1 for i in self.issues if i.level == "ERROR")


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split())


def _parse_dt(value) -> tuple[datetime | None, bool]:
    """Return (datetime in UTC or None, recognised). Excel times are UTC ("z")."""
    if isinstance(value, datetime):
        # Excel stores times as fractions of a day; round to the nearest minute.
        value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        value = (value + timedelta(seconds=30)).replace(second=0, microsecond=0)
        return value, True
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC), True
    text = _text(value)
    if text in OPEN_MARKERS:
        return None, True
    m = TEXT_DT_RE.match(text)
    if m:
        d, mo, y, h, mi = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        try:
            return datetime(y, mo, d, h, mi, tzinfo=UTC), True
        except ValueError:
            return None, False
    return None, False


def _parse_decimal(value) -> tuple[Decimal | None, bool]:
    if value is None or _text(value) in OPEN_MARKERS:
        return None, True
    try:
        return Decimal(str(value)).quantize(Decimal("0.001")), True
    except (InvalidOperation, ValueError):
        return None, False


def _find_layout(ws):
    """Locate the header cells. Returns dict of column letters + rows, or None if not a customer sheet."""
    company_cell = None
    for row in ws.iter_rows(min_row=1, max_row=10):
        for c in row:
            if _text(c.value) == "Company :":
                company_cell = c
                break
        if company_cell:
            break
    if company_cell is None:
        return None
    labels = {}
    header_row = None
    for row in ws.iter_rows(min_row=company_cell.row + 1, max_row=company_cell.row + 10):
        texts = {c.column_letter: _text(c.value) for c in row if c.value is not None}
        if "Service Provided" in texts.values():
            header_row = row[0].row
            for col, t in texts.items():
                labels[t] = col
            break
    if header_row is None:
        return None
    # The original workbook has a two-row header (dates labelled on the second row);
    # files exported by the application have one header row.
    second_row = {_text(c.value): c.column_letter for c in ws[header_row + 1] if c.value is not None}
    two_row_header = bool(set(second_row) & HEADER_LABELS)
    if two_row_header:
        labels.update(second_row)
    needed = {
        "service": "Service Provided",
        "vessel": "Vessel's Name",
        "reference": "Reference Number",
        "departure": "Departure",
        "arrival": "Arrival",
        "sosp": "SOSP Date",
        "eosp": "EOSP Date",
        "steaming": "Steaming Days",
        "remarks": "Remarks",
    }
    cols = {}
    for key, label in needed.items():
        if label not in labels:
            return None
        cols[key] = labels[label]
    if "General notes" in labels:
        cols["general_note"] = labels["General notes"]
    name_cell = None
    for c in ws[company_cell.row]:
        if c.column > company_cell.column and c.value not in (None, ""):
            name_cell = c
            break
    return {
        "cols": cols,
        "first_row": header_row + (2 if two_row_header else 1),
        "company_name": _text(name_cell.value) if name_cell else "",
    }


def parse_workbook(fileobj) -> ParseResult:
    from openpyxl import load_workbook

    wb_values = load_workbook(fileobj, data_only=True)
    fileobj.seek(0)
    wb_formulas = load_workbook(fileobj, data_only=False)
    services = set(Service.objects.values_list("code", flat=True))
    issues: list[Issue] = []
    sheets: list[ParsedSheet] = []
    seen_headers: dict[str, str] = {}
    seen_keys: dict[tuple[str, str], tuple[str, int, tuple]] = {}

    for ws in wb_values.worksheets:
        if ws.sheet_state != "visible":
            continue
        layout = _find_layout(ws)
        if layout is None:
            issues.append(Issue("INFO", ws.title, None, "Not a company sheet, skipped."))
            continue
        cols = layout["cols"]
        sheet = ParsedSheet(sheet=ws.title, company_name=layout["company_name"])
        header_key = layout["company_name"].upper()
        if header_key and header_key in seen_headers:
            issues.append(
                Issue(
                    "WARNING",
                    ws.title,
                    None,
                    f'The company name in the header "{layout["company_name"]}" is also used by sheet '
                    f'"{seen_headers[header_key]}". Check the name of this company after import.',
                )
            )
        seen_headers.setdefault(header_key, ws.title)

        rows_by_number: dict[int, ParsedRow] = {}
        footer_row = None
        for r in range(layout["first_row"], layout["first_row"] + MAX_DATA_ROWS):
            values = {k: ws[f"{c}{r}"].value for k, c in cols.items()}
            row_texts = {_text(c.value) for c in ws[r] if c.value is not None}
            if row_texts & FOOTER_MARKERS:
                footer_row = r
                break
            if not any(_text(values[k]) for k in ("service", "vessel", "reference")):
                continue
            pr = _parse_row(ws.title, r, values, services, issues)
            if pr is None:
                continue
            if pr.reference:
                key = (pr.reference, pr.vessel)
                fingerprint = (pr.sosp, pr.eosp, pr.service, pr.departure, pr.arrival, pr.steaming_days)
                if key in seen_keys:
                    s0, r0, fp0 = seen_keys[key]
                    what = "identical" if fp0 == fingerprint else "with different values"
                    issues.append(
                        Issue(
                            "WARNING",
                            ws.title,
                            r,
                            f"Duplicate of {s0} row {r0} ({pr.reference}, {pr.vessel}), {what}: not imported.",
                        )
                    )
                    continue
                seen_keys[key] = (ws.title, r, fingerprint)
                sheet.voyages.append(pr)
            else:
                sheet.placeholders.append(pr)
            rows_by_number[r] = pr

        if footer_row is not None:
            _parse_notes(wb_formulas[ws.title], ws, footer_row, rows_by_number, sheet)
        sheets.append(sheet)
    return ParseResult(sheets=sheets, issues=issues)


def _parse_row(sheet, r, values, services, issues) -> ParsedRow | None:
    service = _text(values["service"]).upper()
    vessel = _text(values["vessel"]).upper()
    reference = _text(values["reference"]).upper()
    if not vessel:
        issues.append(Issue("ERROR", sheet, r, "Row without a vessel name: not imported."))
        return None
    if service and service not in services:
        issues.append(Issue("ERROR", sheet, r, f'Unknown service code "{service}": not imported.'))
        return None
    sosp, ok_s = _parse_dt(values["sosp"])
    eosp, ok_e = _parse_dt(values["eosp"])
    steaming, ok_sd = _parse_decimal(values["steaming"])
    remarks = _text(values["remarks"])
    if reference:
        if not service:
            issues.append(Issue("ERROR", sheet, r, "Voyage without a service code: not imported."))
            return None
        if sosp is None:
            issues.append(
                Issue("ERROR", sheet, r, f'SOSP missing or unreadable ("{_text(values["sosp"])}"): not imported.')
            )
            return None
        if not ok_e:
            issues.append(Issue("ERROR", sheet, r, f'EOSP unreadable ("{_text(values["eosp"])}"): not imported.'))
            return None
        if eosp is not None and eosp < sosp:
            issues.append(Issue("ERROR", sheet, r, "EOSP before SOSP: not imported."))
            return None
        if not REFERENCE_RE.match(reference):
            issues.append(Issue("WARNING", sheet, r, f'Reference "{reference}" is not in the usual format.'))
        if not isinstance(values["sosp"], datetime):
            issues.append(Issue("INFO", sheet, r, "SOSP was text in Excel; converted to a date."))
        if not ok_sd:
            issues.append(
                Issue("WARNING", sheet, r, f'Steaming days "{_text(values["steaming"])}" not a number: left empty.')
            )
        elif eosp is None and steaming is not None:
            issues.append(Issue("WARNING", sheet, r, "Steaming days on an open voyage."))
    return ParsedRow(
        row=r,
        service=service,
        vessel=vessel,
        reference=reference,
        departure=_text(values["departure"]),
        arrival=_text(values["arrival"]),
        sosp=sosp.isoformat() if sosp else None,
        eosp=eosp.isoformat() if eosp else None,
        steaming_days=str(steaming) if steaming is not None else None,
        remarks=remarks,
        general_note=_text(values.get("general_note")),
    )


def _parse_notes(ws_f, ws_v, footer_row, rows_by_number, sheet: ParsedSheet):
    """General notes live below the footer: column E, next to formulas mirroring a data row."""
    notes_start = None
    for r in range(footer_row, footer_row + 15):
        if any(_text(c.value) == "GENERAL NOTES" for c in ws_v[r] if c.value is not None):
            notes_start = r + 1
            break
    if notes_start is None:
        return
    for r in range(notes_start, notes_start + MAX_DATA_ROWS):
        text = _text(ws_v[f"E{r}"].value)
        if not text:
            continue
        target = None
        for col in ("D", "C"):
            m = NOTE_REF_RE.match(str(ws_f[f"{col}{r}"].value or ""))
            if m and int(m.group(2)) in rows_by_number:
                target = rows_by_number[int(m.group(2))]
                break
        if target is not None and target.reference:
            target.general_note = (target.general_note + "\n" + text).strip()
        elif target is not None:
            target.remarks = (target.remarks + " / " + text).strip(" /")
        else:
            sheet.notes.append(text)


@dataclass
class ApplySummary:
    companies_created: int = 0
    vessels_created: int = 0
    voyages_created: int = 0
    voyages_closed: int = 0
    voyages_unchanged: int = 0
    notes_created: int = 0
    conflicts: list[str] = field(default_factory=list)


def _company_for(sheet: ParsedSheet, summary: ApplySummary) -> Company:
    name = sheet.sheet.strip()
    for company in Company.objects.all():
        if company.short_name.lower() == name.lower() or name in (company.import_sheet_names or []):
            return company
    company = Company.objects.create(
        short_name=" ".join(name.split()).upper(), name=sheet.company_name or name, import_sheet_names=[name]
    )
    summary.companies_created += 1
    return company


def _vessel_for(name: str, company: Company, summary: ApplySummary) -> Vessel:
    own = Vessel.objects.filter(name__iexact=name, company=company).first()
    if own:
        return own
    elsewhere = Vessel.objects.filter(name__iexact=name).order_by("id").first()
    if elsewhere:
        return elsewhere
    summary.vessels_created += 1
    return Vessel.objects.create(name=name, company=company)


def _dt(value):
    return datetime.fromisoformat(value) if value else None


@transaction.atomic
def apply_import(parsed: dict, month: date) -> ApplySummary:
    summary = ApplySummary()
    services = {s.code: s for s in Service.objects.all()}
    for sd in parsed["sheets"]:
        sheet = ParsedSheet(
            sheet=sd["sheet"],
            company_name=sd["company_name"],
            voyages=[ParsedRow(**r) for r in sd["voyages"]],
            placeholders=[ParsedRow(**r) for r in sd["placeholders"]],
            notes=sd["notes"],
        )
        company = _company_for(sheet, summary)
        for pr in sheet.voyages:
            vessel = _vessel_for(pr.vessel, company, summary)
            steaming = Decimal(pr.steaming_days) if pr.steaming_days is not None else None
            sosp, eosp = _dt(pr.sosp), _dt(pr.eosp)
            existing = Voyage.objects.filter(reference=pr.reference, vessel=vessel).first()
            if existing is None:
                Voyage.objects.create(
                    company=company,
                    vessel=vessel,
                    service=services[pr.service],
                    reference=pr.reference,
                    departure=pr.departure,
                    arrival=pr.arrival,
                    sosp=sosp,
                    eosp=eosp,
                    steaming_days=steaming,
                    remarks=pr.remarks,
                    general_note=pr.general_note,
                )
                summary.voyages_created += 1
                continue
            same = (
                existing.sosp == sosp
                and existing.eosp == eosp
                and existing.service.code == pr.service
                and existing.departure == pr.departure
                and existing.arrival == pr.arrival
                and existing.steaming_days == steaming
            )
            if same:
                changed = False
                if pr.general_note and not existing.general_note:
                    existing.general_note = pr.general_note
                    changed = True
                if pr.remarks and not existing.remarks:
                    existing.remarks = pr.remarks
                    changed = True
                if changed:
                    existing.save()
                summary.voyages_unchanged += 1
            elif existing.eosp is None and eosp is not None and existing.sosp == sosp:
                existing.eosp = eosp
                existing.steaming_days = steaming
                if pr.remarks and not existing.remarks:
                    existing.remarks = pr.remarks
                if pr.general_note and not existing.general_note:
                    existing.general_note = pr.general_note
                existing.save()
                summary.voyages_closed += 1
            else:
                summary.conflicts.append(
                    f"{sheet.sheet} row {pr.row}: {pr.reference} {pr.vessel} differs from the voyage already "
                    f"in the application; not changed."
                )
        for pr in sheet.placeholders:
            vessel = _vessel_for(pr.vessel, company, summary)
            text = pr.remarks or "—"
            _note(company, month, vessel, services.get(pr.service), text, summary)
        for text in sheet.notes:
            _note(company, month, None, None, text, summary)
    return summary


def _note(company, month, vessel, service, text, summary):
    if vessel is None and MonthlyNote.objects.filter(company=company, month=month, text=text).exists():
        return  # same note already present (possibly attached to a vessel in the application)
    _, created = MonthlyNote.objects.get_or_create(
        company=company, month=month, vessel=vessel, text=text, defaults={"service": service}
    )
    if created:
        summary.notes_created += 1
