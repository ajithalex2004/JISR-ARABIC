# Self-hosting JISR Arabic (e.g. Etisalat / e& data centre, UAE)

Runs the whole of JISR on one Linux server with Docker: the web app, the API, a background
worker, PostgreSQL, Redis and HTTPS. Everything is in `docker-compose.prod.yml`; the scripts
are in `scripts/selfhost/`.

| Service  | What it does |
|----------|--------------|
| web      | nginx: HTTPS for `APP_DOMAIN` (the web app) and `API_DOMAIN` (the API, mobile apps, Stripe webhook) |
| certbot  | renews the Let's Encrypt certificate (checks twice a day) |
| api      | the FastAPI backend; also runs the scheduler (AI feature check, weekly parent emails, alerts) |
| worker   | background jobs: reading textbooks, drafting lessons, audio |
| postgres | the database (volume `jisr_postgres_data`) |
| redis    | cache and job queue |

Data lives in Docker volumes: `jisr_postgres_data` (database), `jisr_content` (textbook scans,
OCR text, uploaded PDFs), `jisr_certbot_conf` (certificates).

---

## 1. The server

Ask the data centre for:

- **A VM**: 8 vCPU, 16 GB RAM, 200 GB SSD to start (about 1,000 students), Ubuntu 24.04 LTS.
- **A static public IP**.
- **Firewall**: inbound 80 and 443 from anywhere; 22 (SSH) only from your office/VPN IPs.
- **Outbound HTTPS (443)** to: GitHub, Docker Hub, PyPI and npm (to build updates), Stripe,
  Google Gemini (`generativelanguage.googleapis.com`), your email service (Resend, or SMTP on
  port 587), Azure Speech if used, and Let's Encrypt.
- **Snapshots** of the VM, and somewhere off the server for backups (another server or storage).

Prepare it (as root):

```bash
apt-get update && apt-get -y upgrade
curl -fsSL https://get.docker.com | sh            # Docker Engine + Compose plugin
adduser --disabled-password --gecos "" jisr       # the user that runs JISR
usermod -aG docker jisr
ufw allow 80/tcp && ufw allow 443/tcp && ufw allow from <your office IP> to any port 22 && ufw enable
mkdir -p /opt/jisr && chown jisr:jisr /opt/jisr
```

Give the server read access to the GitHub repository: as `jisr`, run
`ssh-keygen -t ed25519 -f ~/.ssh/github_deploy -N ""` and add `~/.ssh/github_deploy.pub` to
GitHub > repository > Settings > Deploy keys (read only). Then:

```bash
sudo -iu jisr
cat >> ~/.ssh/config <<'EOF'
Host github.com
  IdentityFile ~/.ssh/github_deploy
EOF
git clone git@github.com:ajithalex2004/JISR-ARABIC.git /opt/jisr
cd /opt/jisr
```

## 2. Settings

```bash
cp .env.selfhost.example .env
chmod 600 .env
nano .env
```

Fill in at least: `APP_DOMAIN`, `API_DOMAIN`, `LETSENCRYPT_EMAIL`, `FAHIM_SECRET_KEY` (**the same
value as on Railway**, or everyone is logged out), `POSTGRES_PASSWORD` (letters and digits),
`STRIPE_SECRET_KEY`, `FAHIM_PAYMENT_WEBHOOK_SECRET`, `GEMINI_API_KEY`, and email
(`RESEND_API_KEY` or the SMTP settings). Copy the other values you use on Railway (alert emails,
Azure Speech, AI models): Railway > api service > Variables. The server refuses to start while a
required setting is missing, and says which one.

## 3. First start

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps        # all "healthy" after a minute or two
```

The first build takes 5-10 minutes. Until a real certificate is installed, nginx uses a temporary
self-signed one (browsers warn).

## 4. HTTPS

Point both DNS names (A records) at the server's IP first. Then either:

- **Free Let's Encrypt certificate** (renews automatically):
  `./scripts/selfhost/init-certs.sh`
  (add `STAGING=1` in front for a test certificate while you practise).
- **Your own certificate** (e.g. from Etisalat; it must cover both names):
  `./scripts/selfhost/install-own-cert.sh fullchain.pem privkey.pem`
  and run it again with the new files before it expires.

## 5. Moving from Railway

Practise this first with test names (e.g. `test-app.jisrarabic.com` / `test-api.jisrarabic.com`
in `.env`), then do it for real at the switch-over (section 6).

**Database.** In Railway: Postgres service > Variables > copy `DATABASE_PUBLIC_URL`. On the
server:

```bash
mkdir -p ~/migration
docker run --rm -v ~/migration:/backup postgres:16 \
  pg_dump -Fc -f /backup/railway.dump "<DATABASE_PUBLIC_URL>"
./scripts/selfhost/restore.sh ~/migration/railway.dump
```

Delete `~/migration/railway.dump` once the restore is checked: it holds children's personal data.

**Content** (textbook page images and OCR, about 3 GB). From the PC that holds the original
folders, upload them to the new server the same way they went to Railway:

```cmd
python scripts\upload_content.py --api https://<API_DOMAIN>
```

Textbook PDFs uploaded through the admin screens since then are also on Railway's volume; copy
`/app/content/uploads` from the Railway api service (Railway CLI: `railway ssh`) into the
server's content volume if you need them.

**Check**: sign in as admin, parent and student; open lessons, the scanned textbook, booklets,
Foundation; make a Stripe **test** payment; look at Admin > System health.

## 6. Switch-over (about 30 minutes, at a quiet time)

1. A day before: set the DNS TTL of both names to 300 seconds.
2. Put the final domains in `.env` (`APP_DOMAIN=app.jisrarabic.com`,
   `API_DOMAIN=api.jisrarabic.com`) and rebuild the web app, which has the API address built
   in: `docker compose -f docker-compose.prod.yml up -d --build`.
3. Stop Railway taking changes: in Railway, scale the api service down (or remove its domain).
4. Take the final database copy and restore it (section 5, database).
5. Change both DNS A records to the server's IP. When they resolve to it
   (`dig +short api.jisrarabic.com`), run `./scripts/selfhost/init-certs.sh`.
6. Check the site (section 5, Check). The Stripe webhook URL is unchanged
   (`https://api.jisrarabic.com/api/payments/webhook`); send a test event from Stripe >
   Developers > Webhooks to confirm it reaches the new server.
7. Keep Railway for 1-2 weeks in case you need to switch back, then delete it.

## 7. Automatic updates

So that merging a pull request updates the server (as Railway does today), in GitHub >
Settings > Secrets and variables > Actions:

- Variables: `SELFHOST_DEPLOY` = `true`; `SELFHOST_APP_DIR` = `/opt/jisr`
- Secrets: `SELFHOST_HOST` (server IP), `SELFHOST_USER` (`jisr`), `SELFHOST_SSH_KEY` (a private
  key whose public key is in `/home/jisr/.ssh/authorized_keys`), `SELFHOST_KNOWN_HOSTS` (output
  of `ssh-keyscan <server IP>`), and `SELFHOST_PORT` if SSH isn't on 22.

After CI passes on `main`, the "Deploy to own server" workflow runs
`scripts/selfhost/deploy.sh` on the server: fetch, rebuild, restart, wait until healthy. Then
disconnect Railway from GitHub so only one place deploys. To update by hand:
`./scripts/selfhost/deploy.sh`.

## 8. Backups

Every night at 02:30 (as root: `crontab -e`):

```
30 2 * * * /opt/jisr/scripts/selfhost/backup.sh >> /var/log/jisr-backup.log 2>&1
```

It keeps `BACKUP_KEEP_DAYS` days of database backups and the 3 newest content archives in
`BACKUP_DIR`, and copies them to `BACKUP_RSYNC_TARGET` (another server, over SSH) when set.
Backups hold children's personal data: keep them private. **Test a restore every few months**
(on a spare VM): `./scripts/selfhost/restore.sh <db-dump> [<content-archive>]`.

## 9. Everyday operations

```bash
cd /opt/jisr
docker compose -f docker-compose.prod.yml ps                  # status
docker compose -f docker-compose.prod.yml logs -f --tail 100 api   # API logs (also web, worker)
docker compose -f docker-compose.prod.yml restart api         # restart one service
df -h && docker system df                                     # disk space
```

- **Roll back** a bad update: `git log --oneline -5`, then
  `git checkout <previous commit> && docker compose -f docker-compose.prod.yml up -d --build`;
  return with `git checkout main && ./scripts/selfhost/deploy.sh`.
- **Monitoring**: Admin > System health in the app, plus failure alerts by email. Add an outside
  uptime check on `https://<API_DOMAIN>/api/health`.
- **Security updates**: `apt-get update && apt-get -y upgrade` monthly (or unattended-upgrades),
  and `./scripts/selfhost/deploy.sh` (it pulls updated base images).

## 10. Data residency

On this server, the database, student records and files stay in the UAE. These services still
receive some data outside the server: Google Gemini (students' questions to Ask Fahim, word
lookups), Stripe (card payments), Resend (emails, USA; an SMTP provider in the UAE can replace
it) and Azure Speech (set `FAHIM_AZURE_SPEECH_REGION=uaenorth` to keep it in the UAE).

## Troubleshooting

| Problem | Check |
|---------|-------|
| A service keeps restarting | `docker compose -f docker-compose.prod.yml logs --tail 50 <service>` |
| "required variable ... is missing" | that setting is empty in `.env` |
| Browser certificate warning | DNS points here and `init-certs.sh` ran; `docker compose ... logs certbot` |
| Emails don't arrive | Admin > System health > "Send test alert"; outbound 587/443 allowed? |
| Payments not unlocking | Stripe > Webhooks shows the event delivered with 200; `FAHIM_PAYMENT_WEBHOOK_SECRET` matches |
