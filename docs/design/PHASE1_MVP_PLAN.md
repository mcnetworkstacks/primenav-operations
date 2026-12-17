# PHASE1_MVP_PLAN — Operation Directory web application

Status: v0.2 (2026-12-17). Supersedes the phase order in IMPLEMENTATION_ROADMAP.md v0.1 at Michael's request: **Phase 1 replaces the Excel Operation Directory only.** Staff enter the same data they enter today, in one shared web application. Pricing, billing, invoices, exchange rates and PYLON are out of scope until Phase 1 is in use.

## 1. Scope

| In Phase 1 | Not in Phase 1 (later phases) |
|---|---|
| Companies (customers) | Prices, minimums, discounts |
| Vessels per company (with IMO when known) | Billing entities, invoice grouping, currencies |
| Services list (RM, WR, WRA, SC, PVA, BNG, PWR, YCS) | Billing periods, reconciliation, proposals |
| Voyages: service, vessel, reference number, departure, arrival, SOSP, EOSP (UTC), steaming days, remarks | Exchange rates, PYLON, Grok Bot |
| Open voyages (no EOSP yet) instead of "…" | Anchorage periods (only if Ops wants to start recording them) |
| General notes per voyage | Performance-calculation sheets |
| Monthly view per company that looks like today's sheet | |
| Export to Excel in today's layout, so Accounting keeps working as now | |
| Import of the current workbook (November / December) | |
| Users, roles (Operations editor, Accounting read-only, Admin), audit log of every change | |
| Greek and English interface | |

Phase 1 keeps the same fields as the Excel. It only adds what stops the known errors: dropdowns instead of free text for company, vessel and service; real date/time fields; duplicate warnings.

## 2. Data model (Phase 1 subset)

| Table | Fields |
|---|---|
| companies | short name (e.g. NEWPORT), full name as shown on the sheet, active |
| vessels | name, IMO (optional), company, active from / to, status (active, sold) |
| services | code, name EN/EL |
| voyages | company, vessel, service, reference number, departure, arrival, SOSP, EOSP (empty = open), steaming days, remarks, created/updated by |
| voyage_notes | voyage, text |
| users, roles, audit_log | standard |

Designed so the later billing tables (DATABASE_SCHEMA.md) can be added without changing these. A voyage is stored once; the monthly view shows every voyage active in that month, which is how cross-month voyages appear today without being copied.

## 3. Screens

1. **Company month view** — choose company + month; table with the same columns as the Excel sheet (A/A, Service, Vessel, Reference, Departure, Arrival, SOSP, EOSP, Steaming Days, Remarks). Add/edit rows inline, keyboard-friendly. Open voyages highlighted.
2. **All companies month view** — the whole Directory for a month on one screen with filters (replaces flipping through sheets).
3. **Fleet** — companies and their vessels (replaces the FLEET sheet, counts are calculated, never typed).
4. **Vessel page** — voyage history of one vessel.
5. **Export** — download the month as an Excel file with one sheet per company in today's layout.
6. **Import** — upload a workbook, see what will be imported and the problems found, then confirm.
7. **Admin** — users, roles, services list, audit log.

## 4. Validation (warnings, never silent changes)

- Same reference number twice → warning.
- Two voyages of the same vessel overlapping in time → warning.
- EOSP before SOSP → error.
- Reference number not in the usual format (`RM-` or `WR-` + 11 digits, optional suffix) → warning.
- Vessel recorded under a company it does not belong to → warning (e.g. today's Volundio vessel on the Veritas sheet).

## 5. Technology

As proposed in SYSTEM_ARCHITECTURE.md, reduced to what Phase 1 needs: Django 5.2 LTS, PostgreSQL 16, HTMX for the inline-edit tables, Docker Compose, Caddy for HTTPS, daily backups. No job queue and no external integrations in Phase 1.

## 6. Delivery steps

| Step | Result | Est. |
|---|---|---|
| 1 | Repository, Docker setup, login, roles, audit log, Greek/English | 1 week |
| 2 | Companies, vessels, services, voyages + company month view | 1.5 weeks |
| 3 | All-companies view, fleet, vessel page, validations | 1 week |
| 4 | Excel import (layouts A and B of the current workbook) and Excel export | 1 week |
| 5 | Demo on test server with the November data, corrections from Operations | 1 week |
| 6 | Installation on the chosen server, December data loaded, staff start using it; Excel kept read-only for one month | 1 week |

About 6–7 weeks for one developer.

## 7. Acceptance criteria

1. Operations can enter a full month of voyages without using Excel.
2. The November 2026 workbook imports completely; every problem row is listed, nothing is dropped silently.
3. The Excel export of a month contains the same rows and values as the data entered.
4. Several users can work at the same time; every change shows who made it and when.
5. Accounting can view and export the month without edit rights.

## 8. Questions needed for Phase 1 only

| ID | Question |
|---|---|
| P1-01 | Where will it run: a server at Prime Navigation's office, or a cloud server managed by NetworkStacks? |
| P1-02 | How many users, and who edits vs who only views? |
| P1-03 | Do they use Microsoft 365 accounts (for sign-in with existing accounts)? |
| P1-04 | Should the export keep exactly today's sheet layout (logo, header, footer), or is a plain table enough? |
| P1-05 | Should the hidden password-like text in the workbook be removed and the password changed? (security finding, see EXCEL_ANALYSIS.md §4.1) |

All other questions in OPEN_QUESTIONS.md stay open for the billing phases and are not needed now.
