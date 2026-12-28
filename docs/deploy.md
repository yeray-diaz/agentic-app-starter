# Deploy guide

The reference deployment is a single DigitalOcean Droplet (Ubuntu 24.04) running Docker Compose:

```
Internet → Caddy (80/443, automatic TLS, security headers, edge rate limits)
             ├── /api/* → backend  (FastAPI, internal :8000, /data volume or MongoDB)
             └── /*     → frontend (TanStack Start / Nitro, internal :3000)
```

Nothing here creates infrastructure for you: run these commands only when you intend to deploy.

## 1. Provision the Droplet

```sh
brew install doctl && doctl auth init          # one-time, interactive (DigitalOcean API token)
doctl compute ssh-key list                     # find your SSH key fingerprint
DO_SSH_KEY=<fingerprint> DO_REGION=nyc3 DO_NAME=agentic-app-starter ./scripts/provision-droplet.sh
```

`deploy/cloud-init.yaml` sets up swap (2 GB), Docker + compose plugin, key-only SSH, UFW (22/80/443
only), unattended upgrades, fail2ban, fail2ban-friendly logrotate, `/opt/agentic-app-starter`, and a
nightly backup cron entry. Wait for bootstrap and point your domain's A (and optionally AAAA) record
at the Droplet's public IP:

```sh
ssh root@<ip> 'cloud-init status --wait'
```

## 2. First deploy

```sh
./scripts/deploy-droplet.sh <ip>            # optional: [ssh-user] [ssh-key-path]
```

The first run syncs the repository (excluding `.git`, tests, docs, local env, data) to
`/opt/agentic-app-starter`, creates `.env` from `.env.example` (chmod 600) and stops. Edit it on the
server:

```sh
ssh root@<ip> 'nano /opt/agentic-app-starter/.env'
```

Minimum production values:

```sh
STARTER_DOMAIN=app.example.com
STARTER_APP_URL=https://app.example.com
STARTER_REQUIRE_AUTH=1
STARTER_ADMIN_EMAILS=you@example.com
# generated secrets (./scripts/generate-secrets.sh on your machine, paste the lines you need):
STARTER_AGENT_TOOL_SECRET=...
STARTER_ANALYTICS_TOKEN=...
STARTER_TOKEN_KEY=...
# optional: Google/Apple OAuth, MongoDB URI, Agent Engine, VAPID keys, backups
```

Then deploy again:

```sh
./scripts/deploy-droplet.sh <ip>
```

It builds and starts the stack on the Droplet, waits for the backend `/api/ready` and the frontend
`/login` healthchecks, reloads Caddy and reports the URL. Caddy obtains a TLS certificate on first
request once DNS points at the Droplet. Check:

```sh
curl -fsS https://app.example.com/api/health
curl -fsS https://app.example.com/api/ready
curl -sI https://app.example.com/ | grep -i -E 'content-security-policy|strict-transport-security'
```

## 3. CI/CD (GitHub Actions)

`.github/workflows/ci.yml` runs on every push and PR:

| Job | What it does |
|-----|--------------|
| `backend` | backend pytest, evals/agent offline tests, secret scan |
| `frontend` | npm test + production build + typecheck |
| `e2e` | starts backend (`STARTER_OAUTH_DEV=1`, `STARTER_ADMIN_EMAILS=e2e-admin@example.com`) + frontend, runs `e2e/smoke.mjs` with Playwright |
| `mongo-integration` | full backend suite against a single-node MongoDB 7 replica set |
| `compose-smoke` | builds the three containers, starts them behind Caddy on :18080, checks health/headers/auth gate and runs an authenticated API smoke |
| `images` | on main (and manual runs without `image_tag`): builds + pushes `ghcr.io/<owner>/agentic-app-starter-{backend,frontend,caddy}:<sha>` and `:latest` |
| `deploy` | on main / manual: syncs compose + Caddyfile + scripts to the Droplet, pulls the pushed image tags, restarts via `scripts/remote-up.sh`, verifies public `/api/ready` |

Repository **secrets** (Settings → Secrets and variables → Actions):

| Secret | Required | Purpose |
|--------|----------|---------|
| `DROPLET_HOST` | for deploy | Droplet IP/hostname. Without it the deploy job skips with a notice. |
| `DROPLET_SSH_KEY` | for deploy | Private SSH key whose public key is on the Droplet (the `doctl` key). |
| `DROPLET_USER` | optional | Default `root`. |
| `DROPLET_KNOWN_HOSTS` | optional | Pre-pinned `known_hosts` line; otherwise `ssh-keyscan` is used. |

Repository **variables** (Settings → Secrets and variables → Actions → Variables):

| Variable | Purpose |
|----------|---------|
| `APP_URL` | Public URL for `.github/workflows/uptime.yml` (skipped when empty). |
| `EVAL_BASE_URL` | Public URL for live `.github/workflows/evals.yml` runs (offline validation always runs). |

`OPENROUTER_API_KEY` (or `EVAL_JUDGE_API_KEY`) enables optional LLM-as-judge scoring in live evals.

The Droplet must already have `/opt/agentic-app-starter/.env` filled in (from step 2) and the stack
started once. The deploy job logs in to GHCR with the workflow token; if your GHCR packages are
private, make sure the Droplet can pull (the job logs in on every deploy, so this works out of the
box). A manual `workflow_dispatch` with `image_tag=<sha>` deploys an existing tag without rebuilding.

## 4. Backups & restore

`deploy/cloud-init.yaml` installs `/etc/cron.d/starter-backup`, which runs
`scripts/backup-data.sh` nightly at 03:15 UTC to `/var/backups/agentic-app-starter/` (14 kept):

- `MONGODB_URI` set in `.env` → `starter-mongo-<stamp>.archive.gz` via `mongodump` (mongo:7 container).
- Otherwise → `starter-data-<stamp>.tar.gz` from the `agentic-app-starter_starter_data` volume.

Encryption and offsite copies are configured in `/opt/agentic-app-starter/.backup-env` (chmod 600):

```sh
# On the Droplet:
apt-get install -y age                  # or install rclone too for offsite
age-keygen -o /opt/agentic-app-starter/.backup-age-key && chmod 600 /opt/agentic-app-starter/.backup-age-key
age-keygen -y /opt/agentic-app-starter/.backup-age-key   # prints age1... public recipient
cat > /opt/agentic-app-starter/.backup-env <<'EOF'
BACKUP_AGE_RECIPIENT=age1...
BACKUP_AGE_IDENTITY=/opt/agentic-app-starter/.backup-age-key
# BACKUP_RCLONE_REMOTE=remote:starter-backups
EOF
chmod 600 /opt/agentic-app-starter/.backup-env
```

Keep the age identity somewhere safe (password manager) — without it, encrypted backups cannot be
restored. Run a backup ad hoc with `cd /opt/agentic-app-starter && ./scripts/backup-data.sh`.

Restore (take a fresh backup first if current data matters):

```sh
# JSON-store volume
cd /opt/agentic-app-starter && ./scripts/restore-data.sh /var/backups/agentic-app-starter/starter-data-<stamp>.tar.gz.age
# MongoDB
cd /opt/agentic-app-starter && ./scripts/restore-mongo.sh /var/backups/agentic-app-starter/starter-mongo-<stamp>.archive.gz.age
```

The uptime workflow checks that the newest backup is < 30 hours old, non-empty, encrypted (`.age`)
and that disk usage is below 85%. If you do not configure age encryption, that job will report the
backup as unencrypted — either configure encryption or adjust `.github/workflows/uptime.yml`.

## 5. Operations

```sh
# Operator analytics report (reads STARTER_ANALYTICS_TOKEN from the backend container; never prints it)
ssh root@<ip> 'cd /opt/agentic-app-starter && ./scripts/analytics-report.sh 7'

# Logs / status
ssh root@<ip> 'cd /opt/agentic-app-starter && docker compose ps && docker compose logs -f --tail=100 backend'

# Restart manually with the pinned images
ssh root@<ip> 'cd /opt/agentic-app-starter && docker compose up -d --no-build'
```

- **Rotating secrets**: update `/opt/agentic-app-starter/.env`, then
  `docker compose up -d backend` (recreates the container with the new env). Rotating
  `STARTER_TOKEN_KEY` invalidates stored calendar tokens (users reconnect); rotating
  `STARTER_AGENT_TOOL_SECRET` only affects in-flight agent invocations.
- **Scaling out**: the JSON store is single-process/single-host. Switch to MongoDB
  (`MONGODB_URI`/`MONGODB_DB`) before raising `--workers` or running multiple backend replicas;
  in-process rate limiting and the reminder loop then need to move to Caddy/Redis and a single
  scheduler instance respectively (`STARTER_REMINDER_LOOP=0` on extra workers).
- **Admin access**: change `STARTER_ADMIN_EMAILS` in `.env` and recreate the backend.

## 6. Local compose smoke

```sh
cat > .env <<'EOF'
STARTER_DOMAIN=:80
STARTER_APP_URL=http://localhost
STARTER_REQUIRE_AUTH=1
STARTER_HTTP_PORT=18080
STARTER_HTTPS_PORT=18443
EOF
docker compose up -d --build
curl -fsS http://127.0.0.1:18080/api/health
curl -fsS http://127.0.0.1:18080/api/ready
docker compose logs --tail=50
docker compose down -v && rm .env
```

`.env` and the volumes are gitignored; remove the local `.env` afterwards.

## 7. Rollback

Every deploy pins image tags in `/opt/agentic-app-starter/.env` (`BACKEND_IMAGE`, `FRONTEND_IMAGE`,
`CADDY_IMAGE`). To roll back, run a manual `workflow_dispatch` with `image_tag=<previous-sha>`, or on
the Droplet:

```sh
cd /opt/agentic-app-starter
BACKEND_IMAGE=ghcr.io/<owner>/agentic-app-starter-backend:<sha> \
FRONTEND_IMAGE=ghcr.io/<owner>/agentic-app-starter-frontend:<sha> \
CADDY_IMAGE=ghcr.io/<owner>/agentic-app-starter-caddy:<sha> bash scripts/remote-up.sh
```

Data migrations are forward-only; restore a backup if a rollback needs the previous data shape.
