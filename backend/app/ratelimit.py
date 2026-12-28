"""Small in-process fixed-window rate limiter.

The deployment runs one uvicorn worker (the JSON-store fallback is process-local), so a
per-process dict is enough to blunt brute-force/register floods. If the app is ever scaled
horizontally or switched to multiple workers, move these counters to Redis or enforce them
at the edge (Caddy plugin / Cloudflare).

Env:
  STARTER_RATE_LIMIT=0               disable entirely (tests, benchmarks)
  STARTER_RATE_LIMIT_AUTH=20         per 5 min, per IP   (/api/auth/login, /register)
  STARTER_RATE_LIMIT_OAUTH=40        per 5 min, per IP   (/api/auth/oauth/*)  # scaffold:oauth
  STARTER_RATE_LIMIT_AGENT=30        per min, per user/IP (/api/agent/chat, /summary, /insight)  # scaffold:agent
  STARTER_RATE_LIMIT_API=600         per min, per user/IP (everything else under /api/)
  STARTER_RATE_LIMIT_ANALYTICS=120   per min, per IP   (/api/analytics/events)  # scaffold:analytics
  STARTER_RATE_LIMIT_AGENT_TOOL=600  per min, per IP   (/api/agent/tool callbacks)  # scaffold:agent
"""

from __future__ import annotations

import os
import threading
import time

_LOCK = threading.Lock()
_BUCKETS: dict[str, tuple[float, int]] = {}


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


def enabled() -> bool:
    return os.environ.get("STARTER_RATE_LIMIT", "1").strip().lower() not in ("0", "false", "no", "off")


def classify(method: str, path: str) -> tuple[str, int, int]:
    """Return (bucket, limit, window_seconds) for a request path."""
    if path in ("/api/auth/login", "/api/auth/register"):
        return "auth", _env_int("STARTER_RATE_LIMIT_AUTH", 20), 300
    if path.startswith("/api/auth/oauth/"):
        return "oauth", _env_int("STARTER_RATE_LIMIT_OAUTH", 40), 300
    # scaffold:agent:start
    if path in ("/api/agent/chat", "/api/agent/summary", "/api/agent/insight"):
        return "agent", _env_int("STARTER_RATE_LIMIT_AGENT", 30), 60
    # scaffold:agent:end
    # scaffold:analytics:start
    if path == "/api/analytics/events":
        return "analytics", _env_int("STARTER_RATE_LIMIT_ANALYTICS", 120), 60
    # scaffold:analytics:end
    # scaffold:agent:start
    if path == "/api/agent/tool":
        return "agent_tool", _env_int("STARTER_RATE_LIMIT_AGENT_TOOL", 600), 60
    # scaffold:agent:end
    return "api", _env_int("STARTER_RATE_LIMIT_API", 600), 60


def tick(bucket: str, key: str, limit: int, window_seconds: int, now: float | None = None) -> tuple[bool, int]:
    """Count one hit. Returns (allowed, retry_after_seconds)."""
    now = time.monotonic() if now is None else now
    full_key = f"{bucket}:{key}"
    with _LOCK:
        # Opportunistic cleanup so random one-off IPs do not grow the dict forever.
        if len(_BUCKETS) > 4096:
            expired = [k for k, (start, _) in _BUCKETS.items() if now - start >= window_seconds]
            for k in expired:
                _BUCKETS.pop(k, None)
        start, count = _BUCKETS.get(full_key, (now, 0))
        if now - start >= window_seconds:
            start, count = now, 0
        if count >= limit:
            retry_after = max(1, int(window_seconds - (now - start)) + 1)
            return False, retry_after
        _BUCKETS[full_key] = (start, count + 1)
        return True, 0


def reset() -> None:
    with _LOCK:
        _BUCKETS.clear()
