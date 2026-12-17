# Installation and operations

Runbook for installing and running the Operation Directory with Docker Compose. Where the
application will run (office server or hosted server) and how many users there will be are
still open; the steps below are the same in both cases.

## 1. Server requirements

- Linux server (Ubuntu 24.04 LTS or Debian 12), 2 vCPU, 4 GB RAM, 40 GB disk is enough for Phase 1.
- Docker Engine with the Compose plugin.
- A DNS name for the application (e.g. `ops.example.gr`). Public name: Caddy obtains a certificate
  automatically. Internal-only name: use a company certificate or Caddy's internal CA (see the
  Caddy documentation, `tls internal`), and install that CA on staff PCs.
- Firewall: only 80/443 open to the users who need the application. PostgreSQL is not exposed.

## 2. First installation

```bash
sudo mkdir -p /opt/primenav-operations && sudo chown "$USER" /opt/primenav-operations
git clone https://github.com/mcnetworkstacks/primenav-operations.git /opt/primenav-operations
cd /opt/primenav-operations

cp .env.example .env
mkdir -p secrets && chmod 700 secrets
openssl rand -hex 24 > secrets/db_password.txt && chmod 600 secrets/db_password.txt
```

Edit `.env`:

| Setting | Value |
|---|---|
| `DJANGO_SECRET_KEY` | output of `openssl rand -base64 48` |
| `DJANGO_ALLOWED_HOSTS` | the DNS name, e.g. `ops.example.gr` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://ops.example.gr` |
| `DATABASE_URL` | `postgres://primenav:<password from secrets/db_password.txt>@db:5432/primenav` |
| `SITE_ADDRESS` | the DNS name (used by Caddy) |
| `DJANGO_DEBUG` | `False` |
| `PRIMENAV_REQUIRE_MFA` | `True` |

`.env` and `secrets/` must never be committed or emailed. Keep a copy of both in the company
password manager: without them a backup cannot be restored to a working installation.

```bash
docker compose up -d --build
docker compose exec web python manage.py createsuperuser   # NetworkStacks administrator only
```

## 3. Users and roles

Create users in `/admin/` (Users → Add). Give each user exactly one group:

| Group | For | Can |
|---|---|---|
| `OPERATIONS` | operations staff | enter and edit companies, vessels, voyages, notes; import and export Excel |
| `ACCOUNTING` | accounting | view everything, export Excel |
| `ADMIN` | office manager | view, export, manage users and services, read the audit log |

At first sign-in each user scans a QR code with an authenticator app (Microsoft Authenticator,
Google Authenticator). If a phone is lost, an administrator deletes the user's TOTP device in
`/admin/` (OTP_TOTP → TOTP devices); the user enrols again at the next sign-in.

## 4. First data load

1. Sign in as an `OPERATIONS` user and open **Import Excel**.
2. Upload the current month's Operation Directory and choose its month.
3. Read the preview: rows not imported (errors) and warnings. Nothing is saved yet.
4. Press **Import now**. Importing the same file again creates nothing new. The next month's file
   closes voyages that were open; differences against data already in the application are listed
   and not overwritten.

## 5. Backups

```bash
chmod +x docker/backup.sh
./docker/backup.sh                       # one manual run to check it works
crontab -e                               # then add:
15 2 * * * cd /opt/primenav-operations && ./docker/backup.sh >> backups/backup.log 2>&1
```

The script keeps 30 days of dumps in `backups/` (change with `BACKUP_KEEP_DAYS`). Copy
`backups/` to a second location every day (NAS or offsite storage).

### Restore (test this once after installation)

```bash
docker compose stop web
docker compose exec -T db dropdb -U primenav primenav
docker compose exec -T db createdb -U primenav primenav
docker compose exec -T db pg_restore -U primenav -d primenav --no-owner < backups/primenav-YYYYMMDD-HHMMSS.dump
docker compose start web
docker compose exec web python manage.py verify_audit_chain
```

`verify_audit_chain` must report "Audit chain OK" after a restore.

## 6. Updates

```bash
cd /opt/primenav-operations
./docker/backup.sh
git pull
docker compose up -d --build              # migrations run automatically when web starts
docker compose logs --tail=50 web
```

## 7. Health and logs

- `https://<name>/healthz` returns `{"status": "ok"}` when the application and database are up.
- `docker compose logs web` (application), `docker compose logs caddy` (HTTPS, access).
- Audit trail: **Audit log** page (ADMIN role) or `python manage.py verify_audit_chain`.
