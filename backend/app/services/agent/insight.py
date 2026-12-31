"""LLM-generated proactive insight for the dashboard rail (via Atlas Agent Engine).

This is the structured-JSON task pattern with per-user caching: a signature of the screen +
workspace state + 6-hour time bucket decides whether a cached insight can be reused. The agent
is asked for JSON; FastAPI validates it and caches the result in `agent_insights`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from ...clock import clock
from ...errors import ServiceUnavailable
from ...repository import Repo, current_repo
from .chat import parse_json_object
from .context import context
from .engine import agent_engine, ensure_configured
from .remote import build_payload

SURFACES = ("dashboard", "items", "settings")
SURFACE_FOCUS = {
    "dashboard": "an overall workspace pattern, risk or next action — not a generic status summary",
    "items": "the item list: a specific item, due date, priority, overdue/completion pattern",
    "settings": "profile, timezone, reminders, notifications, integrations or account setup — not task advice",
}
INSIGHT_CACHE_SECONDS = 45
RECENT_INSIGHT_LIMIT = 8
SURFACE_LABELS = {
    "dashboard": "Dashboard",
    "items": "Items",
    "settings": "Settings",
}
TONES = {"focus", "praise", "nudge", "reflect"}
DEFAULT_CHIPS = [
    {"label": "What should I focus on?", "prompt": "What should I focus on?"},
    {"label": "Summarize my workspace", "prompt": "Summarize my workspace."},
]
COLLECTION = "agent_insights"


def _surface_data(ctx: dict[str, Any], surface: str, entity_id: str | None, day: str | None) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if surface == "items" and entity_id:
        extra["item"] = next((i for i in ctx["items"]["rows"] if i.get("id") == entity_id), None)
    extra["day"] = day or ctx["today"]
    return {"surface": surface, "surfaceLabel": SURFACE_LABELS[surface], "surfaceData": extra, "workspace": ctx}


def _parse_insight(raw: str) -> dict[str, Any]:
    data = parse_json_object(raw)
    title = str(data.get("title") or "").strip()[:120]
    message = str(data.get("message") or "").strip()[:600]
    if not title or not message:
        raise ValueError("insight missing title/message")
    tone = str(data.get("tone") or "focus").strip().lower()
    if tone not in TONES:
        tone = "focus"
    chips = []
    for c in (data.get("chips") or [])[:3]:
        if isinstance(c, dict) and str(c.get("label") or "").strip():
            label = str(c["label"]).strip()[:60]
            chips.append({"label": label, "prompt": str(c.get("prompt") or label).strip()[:200]})
    return {"title": title, "message": message, "tone": tone, "chips": chips or DEFAULT_CHIPS}


def _insight_signature(ctx: dict[str, Any], surface: str, entity_id: str | None, day: str | None, local_now: datetime) -> str:
    """Stable fingerprint of everything that should change the insight.

    Includes the local date + 6-hour time bucket and the workspace snapshot (minus the live hour
    counter), so repeated requests within the same bucket/state are served from cache and a new
    insight is generated only after meaningful data changes or the next time-of-day window.
    """
    stable_ctx = {k: v for k, v in ctx.items() if k != "hour"}
    payload = {
        "surface": surface,
        "entityId": entity_id or "",
        "day": day or "",
        "date": ctx.get("today"),
        "bucket": int(getattr(local_now, "hour", 0)) // 6,
        "context": stable_ctx,
    }
    blob = json.dumps(payload, default=str, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def _recent_insights(store: Repo, limit: int = RECENT_INSIGHT_LIMIT) -> list[dict[str, Any]]:
    """Recent insights already shown to this user across screens and previous generations."""
    entries: list[dict[str, Any]] = []
    for row in store.list(COLLECTION):
        insight = row.get("insight") if isinstance(row.get("insight"), dict) else {}
        if insight.get("title") and insight.get("message"):
            entries.append(
                {
                    "surface": str(row.get("surface") or ""),
                    "title": str(insight.get("title") or ""),
                    "message": str(insight.get("message") or ""),
                    "at": str(row.get("cachedAt") or insight.get("generatedAt") or ""),
                }
            )
        for old in row.get("history") or []:
            if isinstance(old, dict) and old.get("title") and old.get("message"):
                entries.append(
                    {
                        "surface": str(old.get("surface") or ""),
                        "title": str(old.get("title") or ""),
                        "message": str(old.get("message") or ""),
                        "at": str(old.get("cachedAt") or old.get("generatedAt") or ""),
                    }
                )
    entries.sort(key=lambda e: e.get("at") or "", reverse=True)
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for entry in entries:
        key = (_norm(entry["title"]), _norm(entry["message"])[:160])
        if key in seen:
            continue
        seen.add(key)
        out.append(entry)
        if len(out) >= limit:
            break
    return out


def _recent_block(recent: list[dict[str, Any]]) -> str:
    if not recent:
        return ""
    lines = [f"- [{r['surface'] or 'insight'}] {r['title']} — {r['message'][:180]}" for r in recent]
    return (
        "\nAlready shown to this user (do NOT repeat these topics, facts, titles, opening lines or phrasing; "
        "pick a genuinely different observation and angle for this screen):\n" + "\n".join(lines) + "\n"
    )


def _cached_row(store: Repo, surface: str, entity_id: str | None, day: str | None) -> dict[str, Any] | None:
    key_entity = entity_id or ""
    key_date = day or ""
    return next(
        (
            r
            for r in store.list(COLLECTION)
            if r.get("surface") == surface and r.get("entityId") == key_entity and r.get("dateKey") == key_date
        ),
        None,
    )


def _cached_insight(
    store: Repo,
    surface: str,
    entity_id: str | None,
    day: str | None,
    signature: str,
    now_utc: datetime,
) -> dict[str, Any] | None:
    row = _cached_row(store, surface, entity_id, day)
    if not row or row.get("signature") != signature or not isinstance(row.get("insight"), dict):
        return None
    cached_at = row.get("cachedAt")
    if not cached_at:
        return None
    try:
        cached_dt = datetime.fromisoformat(str(cached_at))
    except ValueError:
        return None
    if cached_dt.tzinfo is None:
        cached_dt = cached_dt.replace(tzinfo=timezone.utc)
    if (now_utc - cached_dt).total_seconds() > INSIGHT_CACHE_SECONDS:
        return None
    insight = dict(row["insight"])
    insight["surface"] = surface
    insight["surfaceLabel"] = SURFACE_LABELS[surface]
    return insight


def surface_insight(
    surface: str = "dashboard",
    entity_id: str | None = None,
    day: str | None = None,
    now: datetime | None = None,
    store: Repo | None = None,
) -> dict[str, Any]:
    repo = store or current_repo()
    ensure_configured()
    if surface not in SURFACES:
        surface = "dashboard"
    local_now = now or clock.now(repo)
    now_utc = datetime.now(timezone.utc)
    ctx = context(local_now, repo)
    signature = _insight_signature(ctx, surface, entity_id, day, local_now)
    cached = _cached_insight(repo, surface, entity_id, day, signature, now_utc)
    if cached is not None:
        return cached
    data = _surface_data(ctx, surface, entity_id, day)
    recent = _recent_block(_recent_insights(repo))
    message = (
        f"Screen: {SURFACE_LABELS[surface]} ({surface}). "
        f"Focus on {SURFACE_FOCUS.get(surface, 'this screen only')}. "
        f"Screen context (JSON): {json.dumps(data['surfaceData'], default=str)}\n"
        f"{recent}"
        'Return ONLY a JSON object with keys "title" (<= 60 chars), "message" (2 short sentences, <= 55 words, '
        'grounded in real numbers from the snapshot, ending with one curious question), "tone" '
        '("focus"|"praise"|"nudge"|"reflect") and "chips" (2-3 objects {"label","prompt"}). Never shame the user.'
    )
    session_id = f"insight-{uuid.uuid4().hex[:20]}"
    payload = build_payload(message, task="insight", snapshot=ctx, session_id=session_id, turn_id=uuid.uuid4().hex)
    raw = agent_engine.invoke(payload, timeout=45.0, session_id=session_id)
    try:
        parsed = _parse_insight(raw)
    except Exception as exc:  # noqa: BLE001
        raise ServiceUnavailable(f"Agent insight was invalid — please try again. ({exc})") from None
    insight = {
        "surface": surface,
        "surfaceLabel": SURFACE_LABELS[surface],
        **parsed,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    existing = _cached_row(repo, surface, entity_id, day)
    history: list[dict[str, Any]] = list((existing or {}).get("history") or [])
    prev = (existing or {}).get("insight")
    if isinstance(prev, dict) and prev.get("title") and prev.get("message"):
        history.append(
            {
                "surface": surface,
                "title": prev.get("title"),
                "message": prev.get("message"),
                "tone": prev.get("tone"),
                "cachedAt": (existing or {}).get("cachedAt") or prev.get("generatedAt") or "",
            }
        )
    history = history[-12:]
    repo.upsert_by(
        COLLECTION,
        {"surface": surface, "entityId": entity_id or "", "dateKey": day or ""},
        {
            "surface": surface,
            "entityId": entity_id or "",
            "dateKey": day or "",
            "signature": signature,
            "insight": insight,
            "cachedAt": now_utc.isoformat(timespec="seconds"),
            "history": history,
        },
    )
    return insight
