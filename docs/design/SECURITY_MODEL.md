# SECURITY_MODEL

Status: Draft v0.1.

## 1. Data classification

| Class | Examples | Controls |
|---|---|---|
| Confidential-financial | Prices, invoices, FX used, contracts | RBAC, audit, encryption at rest (disk) and in transit, export restricted |
| Confidential-commercial | Customer list, vessels, voyages | RBAC, audit |
| Personal data (GDPR) | Staff names, captain contact, user accounts | Minimise, retention policy, access only by role |
| Secrets | DB passwords, ERP credentials, agent tokens | Secret store only (Docker secrets / Vault); never in code, Markdown, prompts, payloads, logs |

## 2. Roles and permissions

| Permission | OPS | OPS_LEAD | ACCOUNTING | BILLING_APPROVER | ADMIN | AUDITOR | ERP_AGENT |
|---|---|---|---|---|---|---|---|
| Edit voyages, anchorage, events | ✓ | ✓ | – | – | – | – | – |
| Resolve reconciliation items | ✓ | ✓ | ✓ | – | – | – | – |
| Confirm "no activity" | – | ✓ | – | – | – | – | – |
| Lock/unlock period | – | – | ✓ | ✓ | – | – | – |
| Edit contracts/prices (draft) | – | – | ✓ | ✓ | – | – | – |
| Approve contract versions | – | – | – | ✓ (not own draft) | – | – | – |
| Approve exceptions/proposals | – | – | – | ✓ | – | – | – |
| Authorize ERP issuance | – | – | – | ✓ | – | – | – |
| Record issued invoice / PDF | – | – | ✓ | ✓ | – | – | ✓ (via API, own jobs only) |
| Manage users/roles | – | – | – | – | ✓ | – | – |
| Read audit log | – | – | – | ✓ | ✓ | ✓ | – |

Separation of duties: the author of a contract version or manual override cannot approve it. ADMIN cannot approve billing. ERP_AGENT is a service identity with API scope limited to: read approved payloads of its claimed jobs, post step logs and results. It can never read prices outside a job, change any business data, or authorize issuance.

## 3. Authentication

- Users: Django auth with TOTP MFA mandatory for ACCOUNTING, BILLING_APPROVER, ADMIN; optional Entra ID SSO.
- Agent: per-agent API token (hashed at rest), short-lived (24 h), scoped, IP allow-list; rotation procedure.
- Sessions: secure cookies, 8 h max, idle timeout 30 min for approvers.

## 4. Network

- Application reachable only via office network/VPN or an identity-aware proxy.
- Outbound allow-list: Bank of Greece site, mail relay, backup target.
- If an external agent (Grok Bot) is ever used: dedicated, least-privilege PYLON user restricted to the sales-document function in the test company first; access through a gateway with session recording; never the Accounting user's own credentials.

## 5. Audit

- Append-only `audit_logs` with hash chain; DB role without UPDATE/DELETE.
- Logged: every create/update/delete of business data, logins, failed logins, approvals, lock/unlock, exports, ERP job transitions, agent API calls.
- Monthly export of audit log hash to off-site storage for tamper evidence.

## 6. Secrets handling

- No credentials in repository, Markdown, JSON payloads or agent prompts. The agent runbook refers to "the PYLON credential provided by the secret store".
- `.env` files excluded from git; CI secret scanning (gitleaks).

## 7. Findings to act on now

| ID | Finding | Action |
|---|---|---|
| SEC-01 | Password-like string stored as text in every customer sheet of the Operation Directory (value not reproduced) | Confirm usage, rotate, remove from workbook and older copies |
| SEC-02 | Employee names in hidden PRIMEBULK sheet | Exclude from migration; review retention |
| SEC-03 | Sending invoice data to a third-party AI cloud (Grok Bot beta) | Only after DPA, legal review and explicit approval |

## 8. Backup and recovery

Daily encrypted full backup + WAL archiving; 35-day retention (longer archive for month-end snapshots); quarterly restore test; PDF archive replicated with checksums.
