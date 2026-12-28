#!/usr/bin/env bash
# Operator report for Starter's first-party analytics. Runs on the Droplet:
#
#   ssh root@<droplet> 'cd /opt/agentic-app-starter && ./scripts/analytics-report.sh 7'
#
# Reads STARTER_ANALYTICS_TOKEN from the backend container environment (never prints it) and
# queries the token-protected GET /api/analytics/summary endpoint over the private loopback.
set -euo pipefail

DAYS="${1:-7}"
case "$DAYS" in
  ''|*[!0-9]*) echo "Usage: $0 [days: 1-90]" >&2; exit 2 ;;
esac
cd "${REMOTE_DIR:-/opt/agentic-app-starter}"
[ -f .env ] || { echo ".env not found in $(pwd)" >&2; exit 1; }

docker compose exec -T backend python - "$DAYS" <<'PY'
import json
import os
import sys
import urllib.error
import urllib.request

days = sys.argv[1]
token = os.environ.get("STARTER_ANALYTICS_TOKEN", "").strip()
if not token:
    print("STARTER_ANALYTICS_TOKEN is not set in .env — add it and recreate the backend.", file=sys.stderr)
    sys.exit(1)
url = f"http://127.0.0.1:8000/api/analytics/summary?days={days}"
req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
try:
    with urllib.request.urlopen(req, timeout=10) as res:
        data = json.load(res)
except urllib.error.HTTPError as e:
    print(f"analytics summary failed: HTTP {e.code} {e.read().decode(errors='replace')}", file=sys.stderr)
    sys.exit(1)

print(f"Starter analytics — last {data['days']} day(s) ({data['from']} → {data['to']}, UTC)")
t = data["totals"]
print(f"Visitors: {t['visitors']} · Pageviews: {t['pageviews']} · Product events: {t['events']} · Signed-in events: {t['signedInEvents']}")
print("\nDaily:")
for d in data["daily"]:
    print(f"  {d['date']}  visitors {d['visitors']:>4}  pageviews {d['pageviews']:>4}  events {d['events']:>4}")
if data["pages"]:
    print("\nTop pages:")
    for p in data["pages"]:
        print(f"  {p['pageviews']:>5} views · {p['visitors']:>4} visitors  {p['path']}")
if data["referrers"]:
    print("\nReferrers:")
    for r in data["referrers"]:
        print(f"  {r['pageviews']:>5}  {r['host']}")
if data["eventCounts"]:
    print("\nEvents:")
    for name, count in data["eventCounts"].items():
        print(f"  {count:>5}  {name}")
if data["breakdowns"]:
    print("\nBreakdowns:")
    for ev, props in data["breakdowns"].items():
        bits = []
        for key, values in props.items():
            bits.append(f"{key}: " + ", ".join(f"{v}={n}" for v, n in sorted(values.items(), key=lambda kv: (-kv[1], kv[0]))[:8]))
        print(f"  {ev}: " + " | ".join(bits))
PY
