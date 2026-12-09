# Deploying to a server

This guide takes one Linux server (2 CPU / 4 GB RAM is enough to start) from nothing to a running platform. Everything runs in
Docker: PostgreSQL (with pgvector), Redis, the web app (gunicorn), a Celery worker, Celery beat (the scheduler) and nginx. Only
nginx is reachable from the internet.

What was and was not checked is listed at the end. Read it before relying on this for real customers.

## 1. Before you start

- A server with Docker and the Docker Compose plugin installed, and ports 80 and 443 open.
- A domain name pointing at the server (for example `api.yourcompany.com`).
- An SMTP account for sending email (verification and password reset). Without working mail, people can still register but never
  receive their links.
- At least one AI provider key (OpenAI, Anthropic or Google). Without one, agents only use the built-in demo model.

## 2. First deploy

```bash
git clone <your repository> ai-platform && cd ai-platform
cp .env.prod.example .env.prod && chmod 600 .env.prod
```

Edit `.env.prod`. Replace every `CHANGE_ME`. Make the three secrets with
`python3 -c "import secrets; print(secrets.token_urlsafe(48))"` (one each for `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`,
`REDIS_PASSWORD`). The app refuses to start while any `CHANGE_ME` is left, or while the settings are unsafe; the container logs say
which one.

**HTTPS. Pick one:**

- *nginx ends HTTPS (default).* Put the certificate files in `deploy/certs/fullchain.pem` and `deploy/certs/privkey.pem`. To get a
  free certificate before the first start (port 80 must be free):
  `sudo certbot certonly --standalone -d api.yourcompany.com`, then
  `sudo cp /etc/letsencrypt/live/api.yourcompany.com/{fullchain,privkey}.pem deploy/certs/`.
  Keep `BEHIND_TLS_PROXY=True` and `NUM_PROXIES=1`.
- *A load balancer or hosting platform ends HTTPS.* Set `NGINX_CONF=./deploy/nginx-behind-proxy.conf`, `BEHIND_TLS_PROXY=True`,
  `NUM_PROXIES=2`, and make sure the balancer sends `X-Forwarded-Proto: https`. No certificate files are needed.

Start it:

```bash
docker compose --env-file .env.prod -f compose.prod.yml up -d --build
docker compose --env-file .env.prod -f compose.prod.yml ps          # all should become "healthy"
docker compose --env-file .env.prod -f compose.prod.yml logs backend # a failed start explains itself here
curl https://api.yourcompany.com/api/v1/health/                      # {"status":"ok","database":"ok","cache":"ok"}
```

The web container runs the safety check, applies database migrations, collects static files and starts gunicorn. The worker and
beat containers wait for it to be healthy.

Create the first platform admin (the person who uses the `/api/v1/platform/` panel):

```bash
docker compose --env-file .env.prod -f compose.prod.yml exec backend python manage.py createsuperuser
```

## 3. Updating

```bash
git pull
docker compose --env-file .env.prod -f compose.prod.yml up -d --build
```

Migrations run automatically on start. Take a backup first (section 5). While the new web container starts, requests may fail for a
few seconds; there is no zero-downtime rollout.

## 4. Running it

| Task | Command (prefix: `docker compose --env-file .env.prod -f compose.prod.yml`) |
|---|---|
| Logs (JSON, one line per request, each with a request id) | `logs -f backend` |
| Worker / scheduler logs | `logs -f worker beat` |
| Restart | `restart backend worker beat` |
| Delete old data now | `exec backend python manage.py purge_old_data` |
| Close forgotten chats now | `exec backend python manage.py close_stale_conversations` |
| Open a Django shell | `exec backend python manage.py shell` |

Housekeeping runs by itself through the beat container: forgotten chats and abandoned calls are closed every 5 minutes and old
data is purged daily (per-organization `retention_days`, and the log limits in `.env.prod`).

When a customer reports an error, ask for the `request_id` in the error answer (or the `X-Request-ID` header) and search the
backend logs for it: the access line and the full traceback share that id.

To see what the app answers to a bad request, nothing needs opening: the answers never include internals.

Django's own `/admin/` site and `/media/` (customer uploads) are closed in nginx on purpose. The platform admin panel is part of the
API. Opening `/admin/` means editing `deploy/nginx.conf` (instructions are in the file) and should be limited to your own address.

## 5. Backups and restore

```bash
./deploy/backup.sh                 # database + uploaded files into ./backups, newest 14 kept (KEEP=30 to change)
```

Run it daily from cron (`crontab -e`): `15 2 * * * cd /path/to/ai-platform && ./deploy/backup.sh >> backups/backup.log 2>&1`.

**A backup on the same disk is not a backup.** Copy `./backups` to another machine or bucket (`rsync`, `rclone`, your provider's
snapshots). The files are readable only by their owner, and contain customer data: protect the copies the same way.

Restore (this replaces the current data, and stops the app while it runs):

```bash
./deploy/restore.sh backups/db-<time>.dump backups/media-<time>.tar.gz --yes
```

An old backup is brought up to date by the migrations on the next start. Practise a restore on a spare server before you need it.

## 6. Certificates

Let's Encrypt certificates last 90 days. Renew and reload with something like (in cron, monthly):

```bash
sudo certbot renew --webroot -w /path/to/ai-platform/deploy/acme \
  --deploy-hook "cp /etc/letsencrypt/live/api.yourcompany.com/{fullchain,privkey}.pem /path/to/ai-platform/deploy/certs/ && docker compose --env-file /path/to/ai-platform/.env.prod -f /path/to/ai-platform/compose.prod.yml exec nginx nginx -s reload"
```

(For the first certificate use `--standalone` as in section 2; later renewals use the webroot that nginx serves.)

## 7. Security checklist

- `.env.prod` is not in git and is readable only by you (`chmod 600`).
- Only ports 80 and 443 are open in the firewall. The database and Redis publish no ports in `compose.prod.yml`; keep it that way.
- `KNOWLEDGE_ALLOW_PRIVATE_URLS` stays `False` (otherwise customers could make the server fetch internal addresses).
- `NUM_PROXIES` matches your setup (1 with nginx alone, 2 with a balancer in front). A wrong value either lets visitors fake their
  address (too low) or makes everyone look like the balancer (too high).
- Backups are copied off the server, and a restore has been practised.
- Keep the server and the Docker images updated (`docker compose ... pull && ... up -d --build`).

## 7b. The dashboard (React)

`compose.prod.yml` builds `frontend/` into the nginx image, so the dashboard is served from the same address as the API. Nothing to
run separately. Set `FRONTEND_URL=https://your.domain` in `.env.prod` (links in emails point to it). Platform admins open it at
`/platform`. nginx sends `index.html` for any dashboard address, so reloading `/agents` works; `/admin/` and `/media/` stay closed.
Security headers (content security policy, nosniff, referrer and permissions policy) come from `deploy/security_headers.conf`, which
the compose file mounts into nginx; edit it there if you add a script or image host.

## 8. What was checked, and what was not

Checked on a test machine (real PostgreSQL, Redis and nginx 1.24; no Docker daemon was available there):

- The web entrypoint on an empty database: safety check, migrations, static files, gunicorn, health answer, HTTPS redirect,
  HSTS, rejected hosts, JSON access logs, login lockout through a password-protected Redis, Celery worker and beat start and
  register all three scheduled tasks.
- The shipped `.env.prod.example` is refused until its placeholders are replaced.
- Both nginx configurations: redirect, TLS with a self-signed certificate, forged `X-Forwarded-*` headers replaced, static files
  served, `/media/` and `/admin/` closed, upload size limit, rate limits answering 429.
- Backup and restore round trip (data, the pgvector extension and uploaded files), pruning, refusal of empty dumps, `--yes` guard.
- SMTP delivery against a small local SMTP server, and a dead mail server no longer breaks registration.

- The built dashboard behind nginx 1.24 and the real backend, driven by Chromium: deep links and reload, sign-in, settings, API key
  create and use, platform admin pages, account and organization deletion, no console errors or policy violations.

**Not checked:** building the images and running `compose.prod.yml` itself (no Docker daemon was available: expect to fix small
typos on the first real run and tell me what the logs say), the container health checks, the non-root user's file permissions on the
mounted volumes, real SMTP providers, real AI/speech providers, Let's Encrypt, behaviour under heavy load, and multi-server setups.
