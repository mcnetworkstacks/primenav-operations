# DATABASE_SCHEMA

Status: Draft v0.1 — logical design for PostgreSQL 16. Django models will generate the DDL; the SQL below states intent and constraints. Conventions: `uuid` PKs (`gen_random_uuid()`), `created_at/updated_at timestamptz`, `created_by/updated_by` FK users, money `numeric(14,2)`, rates `numeric(18,6)`, half-open date ranges `daterange '[)'`. Extensions: `pgcrypto`, `btree_gist`, `citext`.

## 1. ER diagram

```mermaid
erDiagram
  COMPANIES ||--o{ BILLING_ENTITIES : has
  BILLING_ENTITIES ||--o{ CONTRACTS : signs
  CONTRACTS ||--o{ CONTRACT_VERSIONS : versioned
  CONTRACT_VERSIONS ||--o{ PRICING_RULES : defines
  CONTRACT_VERSIONS ||--o{ BILLING_GROUPS : defines
  BILLING_GROUPS ||--o{ VESSEL_ASSIGNMENTS : contains
  VESSELS ||--o{ VESSEL_ASSIGNMENTS : assigned
  VESSELS ||--o{ VOYAGES : sails
  SERVICES ||--o{ VOYAGES : provided
  SERVICES ||--o{ PRICING_RULES : priced
  VOYAGES ||--o{ VOYAGE_ACTIVITIES : has
  VESSELS ||--o{ ANCHORAGE_PERIODS : has
  VESSELS ||--o{ VESSEL_EVENTS : has
  BILLING_PERIODS ||--o{ MONTHLY_RECONCILIATIONS : contains
  MONTHLY_RECONCILIATIONS ||--o{ RECONCILIATION_ITEMS : lists
  BILLING_PERIODS ||--o{ INVOICE_BATCHES : groups
  INVOICE_BATCHES ||--o{ INVOICE_PROPOSALS : contains
  INVOICE_PROPOSALS ||--o{ INVOICE_LINES : has
  INVOICE_LINES ||--o{ INVOICE_LINE_ADJUSTMENTS : adjusted
  INVOICE_PROPOSALS ||--o{ APPROVAL_RECORDS : approved
  INVOICE_PROPOSALS ||--o{ ERP_INTEGRATION_JOBS : executed
  ERP_INTEGRATION_JOBS ||--o{ ERP_EXECUTION_STEPS : logs
  INVOICE_PROPOSALS ||--o| ISSUED_INVOICES : results
  EXCHANGE_RATES ||--o{ INVOICE_PROPOSALS : used_by
  USERS }o--o{ ROLES : has
  USERS ||--o{ AUDIT_LOGS : performs
```

## 2. Master data

```sql
create table companies (
  id uuid primary key default gen_random_uuid(),
  short_name citext not null unique,          -- "NEWPORT"
  display_name text not null,
  is_active boolean not null default true
);

create table billing_entities (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references companies,
  legal_name text not null,                   -- invoice Title exactly as in PYLON
  erp_customer_code text,                     -- PYLON code; null until mapped (blocks billing)
  currency char(3) not null check (currency in ('EUR','USD')),
  country_code char(2) not null,
  document_series text not null check (document_series in ('ΤΠΥ','ΤΠΥΕ','ΤΠΥΤΧ')),
  vat_exemption_code text,                    -- configured by Accounting, no default
  pic text,
  valid tstzrange not null default tstzrange(now(), null),
  unique (erp_customer_code, currency)
);

create table vessels (
  id uuid primary key default gen_random_uuid(),
  imo_number char(7) unique,                  -- nullable during migration only
  name citext not null,
  status text not null default 'ACTIVE'       -- ACTIVE, SOLD, SCRAPPED
);
create table vessel_name_history (vessel_id uuid references vessels, name citext, valid daterange, primary key (vessel_id, valid));
create table vessel_aliases (alias citext primary key, vessel_id uuid not null references vessels);  -- for imports

create table services (
  id uuid primary key default gen_random_uuid(),
  code text not null unique,                  -- RM, PWR, WRA ...
  name_en text not null, name_el text,
  erp_service_code text                       -- PYLON "Services Provided" value
);
```

## 3. Contracts, pricing, groups

```sql
create table contracts (
  id uuid primary key default gen_random_uuid(),
  billing_entity_id uuid not null references billing_entities,
  reference text not null,                    -- contract number / file reference
  document_path text,                         -- link to signed contract
  unique (billing_entity_id, reference)
);

create table contract_versions (
  id uuid primary key default gen_random_uuid(),
  contract_id uuid not null references contracts,
  version_no int not null,
  effective daterange not null,
  grouping_policy text not null check (grouping_policy in ('CONSOLIDATED','PER_VESSEL','GROUPS')),
  bill_when_idle text not null default 'ASK' check (bill_when_idle in ('YES','NO','ASK')),
  status text not null default 'DRAFT' check (status in ('DRAFT','APPROVED','RETIRED')),
  approved_by uuid, approved_at timestamptz,
  unique (contract_id, version_no),
  exclude using gist (contract_id with =, effective with &&) where (status = 'APPROVED')
);

create table pricing_rules (
  id uuid primary key default gen_random_uuid(),
  contract_version_id uuid not null references contract_versions,
  rule_type text not null check (rule_type in ('MONTHLY_FEE','PER_VOYAGE_FEE','MINIMUM_CHARGE','ANCHORAGE_DISCOUNT','FIXED_DISCOUNT')),
  service_id uuid references services,        -- null = all services
  vessel_id uuid references vessels,          -- null = contract default
  amount numeric(14,2),                       -- for fees/minimums
  percentage numeric(7,4),                    -- for discounts
  params jsonb not null default '{}',         -- e.g. {"threshold_days":20,"comparison":"GTE","measurement":"..."}
  requires_approval boolean not null default true,
  priority int not null default 100
);

create table billing_groups (
  id uuid primary key default gen_random_uuid(),
  contract_version_id uuid not null references contract_versions,
  name text not null,                         -- "Group A"
  unique (contract_version_id, name)
);

create table vessel_assignments (
  id uuid primary key default gen_random_uuid(),
  vessel_id uuid not null references vessels,
  billing_entity_id uuid not null references billing_entities,
  billing_group_id uuid references billing_groups,
  valid daterange not null,
  source text,                                -- 'O:\ folder', 'manual'
  exclude using gist (vessel_id with =, valid with &&)   -- one payer per vessel per day
);
```

## 4. Operations

```sql
create table voyages (
  id uuid primary key default gen_random_uuid(),
  vessel_id uuid not null references vessels,
  service_id uuid not null references services,
  voyage_ref text not null,
  departure_port_text text, arrival_port_text text,
  sosp_at timestamptz not null,
  eosp_at timestamptz,
  status text not null check (status in ('PLANNED','OPEN','CLOSED','CANCELLED','TRANSFERRED')),
  reported_steaming_days numeric(8,3),
  ops_remarks text,
  check (eosp_at is null or eosp_at >= sosp_at),
  check ((status = 'CLOSED') = (eosp_at is not null) or status in ('CANCELLED','TRANSFERRED')),
  unique (voyage_ref, vessel_id)
);
create index on voyages (vessel_id, sosp_at);
create index voyages_active on voyages using gist (vessel_id, tstzrange(sosp_at, coalesce(eosp_at, 'infinity')));

-- Per-leg detail or service changes within a voyage (e.g. RM -> PWR, ownership transfer mid-voyage)
create table voyage_activities (
  id uuid primary key default gen_random_uuid(),
  voyage_id uuid not null references voyages,
  service_id uuid not null references services,
  period tstzrange not null,
  billing_entity_id uuid references billing_entities,  -- override when transferred
  note text
);

create table anchorage_periods (
  id uuid primary key default gen_random_uuid(),
  vessel_id uuid not null references vessels,
  location_text text,
  period tstzrange not null,
  kind text not null check (kind in ('ANCHORAGE','DRIFTING','PORT','DRY_DOCK','IDLE')),
  source text not null,                        -- noon report, captain, AIS
  exclude using gist (vessel_id with =, period with &&)
);

create table vessel_events (id uuid primary key default gen_random_uuid(), vessel_id uuid not null references vessels,
  event_type text not null check (event_type in ('SOLD','TRANSFERRED','SERVICES_STOPPED','SERVICES_STARTED','DRY_DOCK')),
  occurred_at timestamptz not null, details text);

create table voyage_notes (id uuid primary key default gen_random_uuid(), voyage_id uuid references voyages,
  kind text not null check (kind in ('OPS','BILLING')), body text not null);
```

## 5. Billing

```sql
create table billing_periods (
  id uuid primary key default gen_random_uuid(),
  period_month date not null unique check (extract(day from period_month) = 1),
  status text not null,                       -- see TO_BE_PROCESS §2
  locked_at timestamptz, locked_by uuid,
  config_snapshot jsonb,                      -- frozen contracts/rules used
  activity_snapshot jsonb                     -- frozen activity used
);

create table monthly_reconciliations (
  id uuid primary key default gen_random_uuid(),
  billing_period_id uuid not null references billing_periods,
  run_no int not null, run_kind text not null check (run_kind in ('MID_MONTH','CUT_OFF','AD_HOC')),
  run_at timestamptz not null, unique (billing_period_id, run_no)
);

create table reconciliation_items (
  id uuid primary key default gen_random_uuid(),
  reconciliation_id uuid not null references monthly_reconciliations,
  vessel_id uuid references vessels, billing_entity_id uuid references billing_entities,
  item_type text not null,                    -- NO_ACTIVITY, NOT_CONTRACTED, OPEN_VOYAGE, DUPLICATE, MISSING_PRICE, MISSING_ERP_CODE, ...
  severity text not null check (severity in ('BLOCKING','WARNING','INFO')),
  activity_days int,
  resolution text, resolution_evidence text, resolved_by uuid, resolved_at timestamptz
);

create table invoice_batches (
  id uuid primary key default gen_random_uuid(),
  billing_period_id uuid not null references billing_periods,
  currency char(3) not null, status text not null,
  engine_version text not null                -- git sha of engine
);

create table invoice_proposals (
  id uuid primary key default gen_random_uuid(),
  batch_id uuid not null references invoice_batches,
  billing_entity_id uuid not null references billing_entities,
  billing_group_id uuid references billing_groups,
  vessel_id uuid references vessels,          -- set for PER_VESSEL
  grouping_key text not null,                 -- e.g. "2026-11|BE:..|GRP:..|USD"
  version_no int not null,
  currency char(3) not null,
  status text not null,
  total_net numeric(14,2) not null,
  exchange_rate_id uuid references exchange_rates,
  idempotency_key text not null unique,       -- sha256(grouping_key|version_no)
  supersedes_id uuid references invoice_proposals,
  unique (grouping_key, version_no)
);
-- only one live proposal per grouping key
create unique index one_live_proposal on invoice_proposals (grouping_key)
  where status not in ('REJECTED','SUPERSEDED','CANCELLED');

create table invoice_lines (
  id uuid primary key default gen_random_uuid(),
  proposal_id uuid not null references invoice_proposals,
  line_no int not null,
  vessel_id uuid not null references vessels,
  service_id uuid not null references services,
  line_type text not null,                    -- MONTHLY_FEE, PER_VOYAGE_FEE
  service_period_start date not null, service_period_end date not null,
  remark text,                                -- 'Monthly Basis' on line 1
  base_amount numeric(14,2) not null,
  amount numeric(14,2) not null,
  pricing_rule_id uuid not null references pricing_rules,
  explanation jsonb not null,                 -- inputs + rule versions
  unique (proposal_id, line_no)
);
-- one fee per vessel/service/period across live proposals (dup prevention)
create table billed_units (
  billing_period_id uuid not null references billing_periods,
  vessel_id uuid not null, service_id uuid not null, line_type text not null,
  invoice_line_id uuid not null references invoice_lines,
  primary key (billing_period_id, vessel_id, service_id, line_type)
);

create table invoice_line_adjustments (
  id uuid primary key default gen_random_uuid(),
  invoice_line_id uuid not null references invoice_lines,
  kind text not null check (kind in ('MINIMUM_CHARGE','ANCHORAGE_DISCOUNT','MANUAL_OVERRIDE','FIXED_DISCOUNT')),
  amount_delta numeric(14,2) not null, reason text not null,
  pricing_rule_id uuid references pricing_rules,
  status text not null check (status in ('PROPOSED','APPROVED','REJECTED'))
);

create table approval_records (
  id uuid primary key default gen_random_uuid(),
  subject_type text not null, subject_id uuid not null,   -- proposal, batch, adjustment, contract_version, issuance
  decision text not null check (decision in ('APPROVED','REJECTED','AUTHORIZED_ISSUE')),
  decided_by uuid not null, decided_at timestamptz not null default now(),
  comment text, subject_hash text not null                -- hash of what was approved
);
```

## 6. FX, ERP, archive

```sql
create table exchange_rates (
  id uuid primary key default gen_random_uuid(),
  source text not null default 'BANK_OF_GREECE_BULLETIN',
  bulletin_date date not null, currency char(3) not null,
  rate_column text not null check (rate_column in ('BUY','MID','SELL')),
  units_per_eur numeric(18,6) not null,
  retrieved_at timestamptz not null, retrieved_by text not null,
  document_url text, document_sha256 text,
  status text not null check (status in ('CAPTURED','VERIFIED')),
  unique (source, bulletin_date, currency, rate_column)
);

create table erp_integration_jobs (
  id uuid primary key default gen_random_uuid(),
  proposal_id uuid not null references invoice_proposals,
  adapter text not null,                       -- MANUAL, IMPORT, AGENT
  idempotency_key text not null,
  attempt_no int not null,
  status text not null,                        -- TO_BE_PROCESS §4
  payload jsonb not null, payload_sha256 text not null,
  lease_until timestamptz,
  result jsonb,
  unique (idempotency_key, attempt_no)
);
create unique index one_active_job on erp_integration_jobs (idempotency_key)
  where status in ('PENDING','CLAIMED','RUNNING','AWAITING_APPROVAL','NEEDS_HUMAN');

create table erp_execution_steps (id bigserial primary key, job_id uuid not null references erp_integration_jobs,
  step_code text not null, at timestamptz not null, outcome text not null, screenshot_path text, detail jsonb);

create table issued_invoices (
  id uuid primary key default gen_random_uuid(),
  proposal_id uuid not null unique references invoice_proposals,
  erp_document_number text not null,
  document_series text not null,
  issue_date date not null,
  currency char(3) not null, total_net numeric(14,2) not null, total_gross numeric(14,2) not null,
  exchange_rate numeric(18,6),
  pdf_path text, pdf_sha256 text, archived_name text,
  reconciliation_status text not null default 'PENDING',
  unique (document_series, erp_document_number)
);
```

## 7. Security and audit

```sql
create table roles (id serial primary key, code text unique not null);   -- OPS, OPS_LEAD, ACCOUNTING, BILLING_APPROVER, ADMIN, AUDITOR, ERP_AGENT
-- users: Django auth_user; user_roles via Django groups

create table audit_logs (
  id bigserial primary key,
  at timestamptz not null default now(),
  actor_type text not null check (actor_type in ('USER','SYSTEM','AGENT')),
  actor_id text not null,
  action text not null, entity text not null, entity_id text not null,
  before jsonb, after jsonb,
  request_id text, ip inet,
  prev_hash text, row_hash text not null      -- hash chain for tamper evidence
);
-- app DB role has INSERT/SELECT only on audit_logs; no UPDATE/DELETE
```

## 8. How cross-month voyages avoid double billing

1. A voyage is one row with `[sosp_at, eosp_at)`.
2. For period P, the engine computes `activity_days(vessel, P)` from the intersection of voyage ranges with P.
3. Billing produces at most one `MONTHLY_FEE` per (period, vessel, service), enforced by the `billed_units` primary key, filled in the same transaction as line creation.
4. Next month the same voyage contributes activity again, legitimately, to a different period key.

## 9. History tracking

| Data | Mechanism |
|---|---|
| Contracts/prices | `contract_versions` + approval, never updated after APPROVED |
| Assignments | `daterange` rows, closed not deleted |
| Vessel names | `vessel_name_history` |
| Voyages | row history via audit log (before/after) |
| Proposals | versions + `supersedes_id` |
| Period inputs | `config_snapshot`, `activity_snapshot` on lock |
