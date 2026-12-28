# Deploy runbook (Droplet + CI/CD)

Only run cloud steps with the user's explicit confirmation. Replace `PREFIX_` with the env prefix,
`<slug>` with the Compose project name, `<domain>` with your host, `<ip>` with the Droplet IP.

## 0. Pre-flight

```sh
./scripts/check.sh                 # all local checks green
./scripts/verify-no-secrets.sh     # clean
git status --short                 # clean working tree, no .env/data/build artifacts
```

Local compose smoke (optional but recommended before the first deploy):

```sh
cat > .env <<'EOF'
PREFIX_DOMAIN=:80
PREFIX_APP_URL=http://localhost
PREFIX_REQUIRE_AUTH=1
PREFIX_HTTP_PORT=18080
PREFIX_HTTPS_PORT=18443
EOF
docker compose up -d --build
curl -fsS http://127.0.0.1:18080/api/health
curl -fsS http://127.0.0.1:18080/api/ready
curl -sI http://127.0.0.1:18080/ | grep -i content-security-policy
docker compose down -v && rm .env
```

## 1. Provision the Droplet (DigitalOcean)

```sh
brew install doctl && doctl auth init
doctl compute ssh-key list
DO_SSH_KEY=<fingerprint> DO_REGION=nyc3 DO_NAME=<slug> ./scripts/provision-droplet.sh
```

`deploy/cloud-init.yaml` configures swap, Docker, key-only SSH, UFW (22/80/443), unattended upgrades,
fail2ban, `/opt/<slug>` and the nightly backup cron. Point `<domain>`'s A record at the public IP:

```sh
ssh root@<ip> 'cloud-init status --wait'
dig +short <domain>          # must equal <ip> before Caddy can issue TLS
```

## 2. First deploy + server env

```sh
./scripts/deploy-droplet.sh <ip>
ssh root@<ip> 'nano /opt/<slug>/.env'
```

Fill in (values never leave the server / your password manager):

```sh
PREFIX_DOMAIN=<domain>
PREFIX_APP_URL=https://<domain>
PREFIX_REQUIRE_AUTH=1
PREFIX_ADMIN_EMAILS=<owner-email>
# from ./scripts/generate-secrets.sh:
PREFIX_AGENT_TOOL_SECRET=<random-32-byte-hex>
PREFIX_ANALYTICS_TOKEN=<random-hex>
PREFIX_TOKEN_KEY=<fernet-key>
# optional:
# PREFIX_API_TOKEN=<random-hex>            only if scripts need the local workspace
# MONGODB_URI / MONGODB_DB                 MongoDB Atlas instead of the JSON volume
# PREFIX_GOOGLE_CLIENT_ID/SECRET/REDIRECT_URI
# PREFIX_APPLE_CLIENT_ID/TEAM_ID/KEY_ID/PRIVATE_KEY_PATH/REDIRECT_URI
# PREFIX_AGENT_ENGINE_* + PREFIX_AGENT_TOOL_ENDPOINT=https://<domain>/api/agent/tool
# PREFIX_VAPID_PUBLIC_KEY / _PRIVATE_KEY / _SUBJECT=mailto:<email>
```

```sh
chmod 600 /opt/<slug>/.env
./scripts/deploy-droplet.sh <ip>         # builds + starts, waits for health, reloads Caddy
curl -fsS https://<domain>/api/health
curl -fsS https://<domain>/api/ready
curl -sI https://<domain>/ | grep -i -E 'content-security-policy|strict-transport-security|permissions-policy'
```

Manual rebuild without CI uses the same script. `scripts/remote-up.sh` is the image-tag deploy path
used by CI (runs on the Droplet).

## 3. Backups (do this right after first deploy)

```sh
ssh root@<ip>
apt-get install -y age                    # + rclone for offsite
cd /opt/<slug>
age-keygen -o .backup-age-key && chmod 600 .backup-age-key
age-keygen -y .backup-age-key             # recipient age1...
cat > .backup-env <<'EOF'
BACKUP_AGE_RECIPIENT=age1...
BACKUP_AGE_IDENTITY=/opt/<slug>/.backup-age-key
# BACKUP_RCLONE_REMOTE=remote:<bucket>
EOF
chmod 600 .backup-env
./scripts/backup-data.sh                  # ad hoc; cron runs it nightly at 03:15 UTC
ls -la /var/backups/<slug>/
```

Store `.backup-age-key` in a password manager; without it encrypted archives cannot be restored.
Restore: `./scripts/restore-data.sh <archive>` (JSON volume) or `./scripts/restore-mongo.sh <archive>`
(MongoDB) — see `docs/deploy.md` §4.

## 4. GitHub repo + CI/CD

```sh
gh repo create <owner>/<slug> --public --source=. --remote=origin --push
gh secret set DROPLET_HOST --body '<ip>'
gh secret set DROPLET_SSH_KEY < ~/.ssh/<deploy-key>     # private key whose public key is on the Droplet
# optional:
gh secret set DROPLET_USER --body 'root'
gh secret set DROPLET_KNOWN_HOSTS --body "$(ssh-keyscan -H <ip> 2>/dev/null)"
# variables for uptime + live evals:
gh variable set APP_URL --body 'https://<domain>'
gh variable set EVAL_BASE_URL --body 'https://<domain>'
```

On push to `main`: tests → Playwright e2e → real-Mongo integration → compose smoke → build/push
`ghcr.io/<owner>/<repo>-{backend,frontend,caddy}:<sha>` → SSH deploy (`remote-up.sh`) → public
`/api/ready` check. Without `DROPLET_HOST`/`DROPLET_SSH_KEY` the deploy job skips with a notice.
Manual rollback: `gh workflow run ci-cd.yml -f image_tag=<previous-sha>`.

## 5. Post-deploy verification

```sh
curl -fsS https://<domain>/api/ready
curl -s https://<domain>/api/auth/providers | python3 -m json.tool
curl -s -o /dev/null -w '%{http_code}\n' https://<domain>/api/items          # 401 when auth required
curl -s -o /dev/null -w '%{http_code}\n' https://<domain>/admin              # 200 (page), APIs 403/401 anon
ssh root@<ip> 'cd /opt/<slug> && ./scripts/analytics-report.sh 7'            # needs PREFIX_ANALYTICS_TOKEN
python3 evals/run.py --base-url https://<domain> --group tools --verbose     # if agent configured
```

Then in the UI: register an account (email + Google/Apple if configured), add an item, open Settings
(profile, account, notifications, calendar, privacy), sign in as the admin account for `/admin`,
enable a push reminder and send a test (if VAPID set), connect Google Calendar (if configured).

## 6. Day-2 operations

- Logs: `ssh root@<ip> 'cd /opt/<slug> && docker compose logs -f --tail=100 backend'`.
- Update env: edit `/opt/<slug>/.env`, then `docker compose up -d backend` (or `caddy` if `PREFIX_DOMAIN` changed).
- Rotate secrets: update `.env`, recreate affected containers. Rotating `PREFIX_TOKEN_KEY` requires
  calendar reconnect; rotating `PREFIX_AGENT_TOOL_SECRET` invalidates in-flight tool tokens.
- Disk: `df -h`, `docker system df`; old images can be pruned (`docker image prune -af`).
- Scaling out: move to MongoDB first, then disable the in-process reminder loop on extra workers and
  move rate limiting to the edge/Redis.
