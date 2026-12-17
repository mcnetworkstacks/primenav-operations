# SYSTEM_ARCHITECTURE

Status: Draft v0.1 — proposal for approval.

## 1. Recommendation in one paragraph

A single server-rendered **Django 5.2 LTS** application on **PostgreSQL 16**, deployed with **Docker Compose** on a Linux VM, with a Postgres-backed job queue (no Redis), HTMX for interactive screens, and an **ERP adapter interface** whose first implementation is a **manual/assisted adapter** (the application prepares everything, Accounting keys or pastes into PYLON and records the number and PDF). Import/API or UI automation adapters are added only after Epsilon Net and a Grok Bot (or alternative RPA) proof of concept confirm they work safely. This delivers the main value (single source of truth, reconciliation, deterministic proposals, audit) without depending on unverified integrations.

## 2. Stack evaluation

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **Django + PostgreSQL** | Mature ORM/migrations, built-in auth/permissions, admin for back-office config, first-class i18n (Greek/English), `Decimal` native, large talent pool, simple deployment | Server-rendered UI needs HTMX/Alpine for grid-like screens | **Recommended** |
| .NET 8 (ASP.NET Core) + PostgreSQL | Fits Windows-centric office; could host a Windows-side PYLON connector natively | More boilerplate for CRUD/admin; i18n and admin must be built | Good alternative; used for the **Windows ERP connector** only if PYLON offers a .NET SDK |
| Node (NestJS) + React SPA | Rich UI | Two codebases, decimal handling needs care, more ops | Overkill for ~10 users |
| Low-code (Power Apps, Odoo) | Fast forms | Weak determinism/testability of billing; licensing; vendor lock-in | Not recommended |

Supporting choices:

| Concern | Choice |
|---|---|
| UI | Django templates + HTMX + a light grid component (e.g. Tabulator) for voyage entry; Bootstrap 5 |
| Jobs | `procrastinate` or Django-Q2 on PostgreSQL (one fewer service than Celery+Redis) |
| Audit | Append-only `audit_log` table written by a service layer + DB trigger fallback; optional `django-pghistory` for row history |
| Auth | Django auth + TOTP MFA (django-otp); optional Entra ID (Microsoft 365) SSO if Prime Navigation uses it |
| Files | PDF archive on a mounted volume or S3-compatible store (MinIO) with checksums; copy to `Z:\04. INVOICES + PRICING\Invoices` via SMB share if required |
| Reverse proxy | Caddy or nginx with TLS |
| Backups | pgBackRest or `pg_dump` + WAL archiving, encrypted, off-site copy |
| Observability | Structured logs (JSON), Sentry self-hosted or GlitchTip, uptime check |
| Testing | pytest, hypothesis (property tests for billing), factory_boy, Playwright for E2E |

## 3. Component view

```mermaid
flowchart TB
  subgraph Users
    OPS[Operations]
    ACC[Accounting]
    ADM[Admin]
  end
  subgraph App["PrimeNav app (Docker)"]
    WEB[Django web: UI + REST API]
    ENG[Billing engine<br/>pure Python, Decimal]
    REC[Reconciliation service]
    IMP[Excel import service]
    FX[FX service<br/>BoG bulletin capture]
    ERPA[ERP adapter interface]
    Q[Job worker<br/>Postgres queue]
  end
  DB[(PostgreSQL 16)]
  FS[(PDF archive<br/>volume / MinIO)]
  subgraph ERPside["Prime Navigation network"]
    PYLON[PYLON ERP]
    SMB[Z:\ Invoices share]
  end
  BOG[Bank of Greece bulletin]
  AGENT[Automation agent<br/>Grok Bot or RPA - optional]

  OPS --> WEB
  ACC --> WEB
  ADM --> WEB
  WEB --> DB
  WEB --> ENG
  WEB --> REC
  WEB --> IMP
  Q --> FX --> BOG
  Q --> ERPA
  ENG --> DB
  REC --> DB
  ERPA -->|Manual adapter: entry sheet + capture form| ACC
  ERPA -->|Import adapter if supported| PYLON
  ERPA -->|Agent adapter: JSON payload via API| AGENT
  AGENT -->|UI automation| PYLON
  AGENT -->|result JSON + PDF| WEB
  WEB --> FS
  FS -.copy.-> SMB
```

## 4. Module structure (Django apps)

| App | Responsibility |
|---|---|
| `core` | Users, roles, audit, settings, i18n |
| `parties` | Companies, billing entities, contacts |
| `fleet` | Vessels, name history, assignments |
| `contracts` | Contracts, versions, pricing rules, billing groups |
| `operations` | Services, voyages, anchorage periods, vessel events, notes |
| `imports` | Excel import staging and mapping |
| `billing` | Periods, reconciliation, engine, proposals, lines, exceptions, approvals |
| `fx` | Exchange rates and bulletins |
| `erp` | Adapter interface, jobs, execution results, issued invoices, PDF archive, ERP reconciliation |
| `dashboard` | KPIs and worklists |

The billing engine lives in `billing/engine/` with **no Django imports**: it takes plain dataclasses and returns plain dataclasses, so it is unit-testable and replayable.

## 5. ERP adapter interface

```python
class ErpAdapter(Protocol):
    name: str
    def prepare(self, payload: InvoicePayload) -> PrepareResult: ...      # no irreversible action
    def issue(self, job_id: UUID, authorization: IssueAuthorization) -> IssueResult: ...
    def find_existing(self, idempotency_key: str) -> list[ErpDocumentRef]: ...
    def fetch_document(self, erp_ref: ErpDocumentRef) -> IssuedInvoice: ...
```

| Adapter | When | Notes |
|---|---|---|
| `ManualAdapter` | MVP, always available | Generates a per-invoice entry sheet (fields in PYLON order, copy buttons), Accounting records number, uploads PDF; the system validates totals |
| `PylonImportAdapter` | If Epsilon confirms a supported import/API | Preferred automation path; spec pending |
| `AgentAdapter` | If Grok Bot / RPA PoC passes | Exchanges `invoice_payload.json` and `erp_execution_result.json`; agent never computes |

## 6. UI/UX outline

Design for two daily users: Operations (fast data entry) and Accounting (review and control).

| Screen | Key elements |
|---|---|
| Dashboard | Current period status bar (steps 1–17), blocking issues count, USD rate status, proposals by state, open voyages by age |
| Voyages grid | Excel-like grid filtered by company/vessel/month; inline edit; keyboard navigation; paste rows from Excel; open voyages highlighted; duplicate warnings inline |
| Vessel page | Assignment timeline, voyages, anchorage periods, events, billing history |
| Reconciliation | Worklist per company: contracted vessels with activity days, flags, resolve dialog (outcome + evidence) |
| Billing review | Per proposal: lines, rule explanation ("Monthly fee contract v3 rule 12"), exceptions with approve/reject, diff vs last month |
| ERP desk | Queue of approved invoices, entry sheet / agent status, preview checklist, "Authorize issuance" button, number + PDF capture |
| Config | Contracts, versions, pricing rules, billing groups — two-step edit with approval |

Language: UI strings in Greek and English (Django i18n, user preference). Data is stored as entered; Greek ERP labels (ΤΠΥ, form names) are kept verbatim.

## 7. Deployment

```mermaid
flowchart LR
  subgraph VM["Linux VM (Prime Navigation office or EU cloud)"]
    C[Caddy TLS] --> W[web: gunicorn Django]
    W --> P[(postgres 16)]
    K[worker] --> P
    W --> M[(archive volume)]
    B[backup job] --> P
  end
  U[Users via VPN or Entra-protected URL] --> C
  B --> OFF[(Encrypted off-site backup)]
```

Environments: `dev` (synthetic data), `staging` (anonymized copy), `prod`. The PYLON integration is tested only against a **PYLON test company / training database**, never production, until approved.

## 8. Key architecture decisions (ADR summary)

| ADR | Decision | Reason |
|---|---|---|
| 001 | Django + PostgreSQL monolith | Small team, CRUD-heavy, strong admin and i18n |
| 002 | Billing engine pure and snapshot-driven | Determinism, replay, testing |
| 003 | Manual ERP adapter first | No verified PYLON API; value without integration risk |
| 004 | Postgres job queue | Fewer moving parts |
| 005 | Voyage stored once; month activity derived | Cross-month voyages without double billing |
| 006 | No AI in calculation path | Financial correctness and auditability |
