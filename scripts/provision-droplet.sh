#!/usr/bin/env bash
# Create a DigitalOcean Droplet for agentic-app-starter with cloud-init bootstrap.
#
#   brew install doctl && doctl auth init        # one-time, interactive (needs a DO API token)
#   doctl compute ssh-key list                   # find your SSH key fingerprint
#   DO_SSH_KEY=<fingerprint> ./scripts/provision-droplet.sh
#
# Optional overrides: DO_REGION (nyc3), DO_SIZE (s-1vcpu-1gb), DO_NAME (agentic-app-starter),
# DO_IMAGE (ubuntu-24-04-x64), DO_BACKUPS (1 → --enable-backups, ~20% extra; set 0 to skip).
# Use a region near you — e.g. nyc3, sfo3, ams3, fra1, lon1.
set -euo pipefail

command -v doctl >/dev/null || {
  echo "doctl is not installed. Install it with: brew install doctl"
  exit 1
}
doctl account get >/dev/null 2>&1 || {
  echo "doctl is not authenticated. Run: doctl auth init"
  exit 1
}

: "${DO_SSH_KEY:?Set DO_SSH_KEY to an SSH key fingerprint or name (see: doctl compute ssh-key list)}"
REGION="${DO_REGION:-nyc3}"
SIZE="${DO_SIZE:-s-1vcpu-1gb}"
NAME="${DO_NAME:-agentic-app-starter}"
IMAGE="${DO_IMAGE:-ubuntu-24-04-x64}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if doctl compute droplet list --format Name --no-header 2>/dev/null | grep -qx "$NAME"; then
  echo "A Droplet named '$NAME' already exists. Pick another DO_NAME or manage it in the DigitalOcean dashboard."
  exit 1
fi

EXTRA_FLAGS=()
if [ "${DO_BACKUPS:-1}" = "1" ]; then
  EXTRA_FLAGS+=(--enable-backups)  # DigitalOcean weekly backups (~20% of Droplet price)
fi

echo "▸ creating Droplet '$NAME' ($SIZE, $REGION, $IMAGE) with deploy/cloud-init.yaml"
doctl compute droplet create "$NAME" \
  --region "$REGION" \
  --size "$SIZE" \
  --image "$IMAGE" \
  --ssh-keys "$DO_SSH_KEY" \
  "${EXTRA_FLAGS[@]}" \
  --user-data-file "${ROOT}/deploy/cloud-init.yaml" \
  --wait \
  --format ID,Name,PublicIPv4

echo
echo "Next steps:"
echo "  1. Point STARTER_DOMAIN's A record at the PublicIPv4 above (DNS → Droplet)."
echo "  2. Wait for bootstrap: ssh root@<ip> 'cloud-init status --wait'"
echo "  3. ./scripts/deploy-droplet.sh <ip>   # first run syncs code + creates /opt/agentic-app-starter/.env"
echo "  4. Edit /opt/agentic-app-starter/.env on the Droplet (STARTER_DOMAIN, STARTER_APP_URL, STARTER_REQUIRE_AUTH=1, secrets), then re-run deploy."
