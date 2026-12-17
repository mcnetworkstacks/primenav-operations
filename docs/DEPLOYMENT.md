# Installation and operations

Runbook for installing and running the Operation Directory with Docker Compose on a
NetworkStacks cloud VM (decided by Michael, 2026-12-17). Moving later to a server at the office
uses the same steps plus a backup/restore (section 5).

## 1. Cloud VM

| Item | Value |
|---|---|
| OS | Ubuntu 24.04 LTS |
| Size | 2 vCPU, 4 GB RAM, 40 GB disk (enough for Phase 1) |
| Location | EU data centre (customer data stays in the EU) |
| DNS | an A record for the application, e.g. `ops.<domain>`, pointing to the VM's public IP |
| Inbound firewall / security group | 443 and 80 (80 only for the certificate and redirect to HTTPS); 22 only from NetworkStacks admin IPs. If Prime Navigation has fixed office IPs, allow 80/443 only from those. |
| PostgreSQL | never exposed; reachable only inside Docker |
| Snapshots | daily VM snapshot at the provider, in addition to the database backups below |

Base hardening (once):

```bash
sudo apt update && sudo apt -y upgrade
sudo apt -y install unattended-upgrades ufw
sudo dpkg-reconfigure -plow unattended-upgrades
# SSH: key-only sign-in
sudo sed -i 's/^#\?PasswordAuthentication .*/PasswordAuthentication no/; s/^#\?PermitRootLogin .*/PermitRootLogin no/' /etc/ssh/sshd_config
sudo systemctl reload ssh
sudo ufw allow from <networkstacks-admin-ip> to any port 22 proto tcp
sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
sudo ufw enable
# Docker Engine + Compose plugin: follow https://docs.docker.com/engine/install/ubuntu/
sudo usermod -aG docker "$USER"   # sign out and in again
```

Note: ports published by Docker bypass ufw rules. Restricting 80/443 to office IPs must be
done in the cloud provider's firewall / security group, not in ufw.

## 2. First installation

```bash
sudo mkdir -p /opt/primenav-operations && sudo chown "$USER" /opt/primenav-operations
git clone https://github.com/mcnetworkstacks/primenav-operations.git /opt/primenav-operations
cd /opt/primenav-operations
./docker/init-env.sh ops.<domain>          # creates .env and secrets/db_password.txt
docker compose up -d --build
docker compose logs -f caddy               # wait for "certificate obtained successfully"
docker compose exec web python manage.py createsuperuser   # NetworkStacks administrator only
```

The repository is private: on the VM use a read-only GitHub deploy key for `git clone`.

`.env` and `secrets/` must never be committed or emailed. Store a copy of both in the
NetworkStacks password manager: without them a backup cannot be restored to a working
installation.

Check: `https://ops.<domain>/healthz` returns `{"status": "ok"}` and the sign-in page opens
in Greek.

## 3. Users and roles

Create users in `/admin/` (Users → Add). Give each user exactly one group:

| Group | For | Can |
|---|---|---|
| `USER` | operations staff | enter and edit companies, vessels, voyages, notes; import and export Excel |
| `ACCOUNTING` | accounting | view everything, export Excel |
| `ADMIN` | administrator | view, export, manage users and services, read the audit log |

At first sign-in each user scans a QR code with an authenticator app (Microsoft Authenticator,
Google Authenticator). If a phone is lost, an administrator deletes the user's TOTP device in
`/admin/` (OTP_TOTP → TOTP devices); the user enrols again at the next sign-in.

## 4. First data load

1. Sign in as a `USER` and open **Import Excel**.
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
`backups/` every day to storage outside this VM (for example NetworkStacks backup storage or an
S3-compatible bucket with encryption), so a lost VM does not lose the backups too.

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
