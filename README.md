# PrimeNav Operation Directory

Web application that replaces the Excel "Operation Directory" of Prime Navigation Shipping & Services. Phase 1 scope: staff enter the same operational data as in the Excel (companies, vessels, voyages, ports, SOSP/EOSP, services, steaming days, remarks). Pricing, billing and PYLON ERP are out of scope for Phase 1. See `docs/design/PHASE1_MVP_PLAN.md`.

## Status

| Step | Content | State |
|---|---|---|
| 1 | Foundation: Django, PostgreSQL, Docker, sign-in with two-step verification, roles, audit log, Greek/English | Done |
| 2 | Companies, vessels, services, voyages, company month view | Done |
| 3 | All-companies view, fleet, vessel page, validations | Done |
| 4 | Excel import (current workbook layouts) and Excel export | Done |
| 5 | Trial import of the November 2026 workbook | Done (locally, data not in the repository) |
| 6 | Installation runbook and backups (`docs/OPERATIONS.md`, `docker/backup.sh`) | Done; installation waits for the hosting decision |

## What the application does (Phase 1)

- **Voyages** (`/directory/`): all voyages active in a month, across companies, with filters (company, service, open only, with warnings, search) and export to Excel.
- **Company month view**: the company's sheet as in Excel. Inline edit and delete of a voyage, new voyage form, notes for the month.
- **Fleet**: companies with active vessels and open voyages; company and vessel pages with their voyage history.
- A voyage is stored once. An open voyage (no EOSP) appears in every month until it is closed, so it is never re-typed.
- **Warnings** (never block saving): reference format, duplicate reference, overlapping voyages of a vessel, vessel of another company, open for more than 60 days, steaming days on an open voyage, steaming days longer than the voyage, SOSP in the future.
- **Excel import**: reads the current workbook (both sheet layouts, text dates, "…" for open voyages, general notes linked by their formulas). Shows a preview first; applying is idempotent and closes open voyages from a later month's file; differences are reported, never overwritten.
- **Excel export**: one sheet per company in the familiar column order plus a FLEET summary. Exported files can be imported back.
- Every change is in the audit log.

## Stack

Django 5.2 LTS · PostgreSQL 16 · HTMX + Bootstrap 5 (vendored, no CDN) · django-otp (TOTP) · WhiteNoise · Gunicorn · Caddy (HTTPS) · Docker Compose.

## Security features in Step 1

- **Two-step verification** (TOTP, any authenticator app) required for every user after password sign-in (`PRIMENAV_REQUIRE_MFA=True`).
- **Roles** as Django groups, created automatically on `migrate`: `OPERATIONS` (edit operational data), `ACCOUNTING` (read/export), `ADMIN` (users, audit log). Defined in `apps/core/roles.py`.
- **Audit log** (`apps/core/audit.py`): every create/update/delete of registered models (users, groups, companies, vessels, services, voyages, notes, imports), group membership changes, sign-in, sign-out, failed sign-in and two-step events, with user, time, IP and request id. Passwords are masked.
  - Append-only: the model refuses updates/deletes and a PostgreSQL trigger blocks `UPDATE`, `DELETE` and `TRUNCATE`.
  - Tamper-evident: each row stores a SHA-256 hash chained to the previous row. Check with `python manage.py verify_audit_chain`.
- No secrets in the repository: configuration via `.env` (not committed) and Docker secrets.

## Local development

Requirements: Python 3.12+, PostgreSQL 16, gettext (only to change translations).

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # then set DJANGO_DEBUG=True, DJANGO_SECURE_COOKIES=False,
                              # DATABASE_URL=postgres://USER@localhost:5432/primenav
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Tests and checks (same as CI):

```bash
ruff check . && ruff format --check .
python manage.py makemigrations --check --dry-run
pytest
```

Translations: UI strings are written in English in the code; Greek is the default language. After changing strings run `python manage.py makemessages -l el --ignore .venv`, translate `locale/el/LC_MESSAGES/django.po`, then `python manage.py compilemessages --ignore .venv` and commit both `.po` and `.mo`.

## Deployment (Docker Compose)

```bash
cp .env.example .env                       # fill in real values
mkdir -p secrets && openssl rand -base64 32 > secrets/db_password.txt
# put the same password (URL-encoded) in DATABASE_URL in .env
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Services: `db` (PostgreSQL 16, volume `pgdata`), `web` (Gunicorn, runs migrations on start), `caddy` (HTTPS on 80/443 for `SITE_ADDRESS`, automatic certificates when the name is public; for an internal name configure Caddy's internal CA or a company certificate).

Full runbook (users and roles, first data load, backups and restore, updates): `docs/OPERATIONS.md`. Daily backups: `docker/backup.sh` from cron.

## Layout

```
config/            settings, urls, wsgi
apps/core/         audit log, roles, sign-in and two-step verification, middleware
apps/directory/    companies, vessels, services, voyages, monthly notes, checks, Excel import/export
templates/         base layout and pages
static/vendor/     Bootstrap, HTMX (vendored)
locale/el/         Greek translation
docker/            entrypoint, Caddyfile, backup script
docs/OPERATIONS.md installation and operations runbook
docs/design/       Phase 1 plan, architecture, schema, security model
```

Operational timestamps (SOSP/EOSP) are stored and shown in UTC, as in the existing Excel.
