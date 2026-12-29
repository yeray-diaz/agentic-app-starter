"""Shared daily email digest: preferences, rendering, sending and per-user scheduling helper.

Apps pass a `build_digest(repo, clock)` callback returning:
  {"subject": str, "preheader": str, "sections": [{"heading": str, "items": [str | {"text": str, "href": str}]}]}
The shared layer handles prefs (enabled/hour/recipient), HTML + text rendering, sending and
once-per-local-day throttling through `workflow_runs`.
"""

from __future__ import annotations

import html as html_lib
import os
from datetime import datetime
from typing import Any, Callable

from ..clock import Clock
from ..repository import Repo
from ..tenancy import current_user_id
from .email import email_config, send_email

PREFS_COLLECTION = "email_prefs"
RUNS_COLLECTION = "workflow_runs"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(f"STARTER_{name}", default).strip()


def default_digest_hour() -> int:
    try:
        return max(0, min(23, int(_env("DAILY_DIGEST_HOUR", "7") or "7")))
    except ValueError:
        return 7


def _clamp_hour(value: Any, default: int) -> int:
    try:
        return max(0, min(23, int(value)))
    except (TypeError, ValueError):
        return default


def get_prefs(repo: Repo, *, default_to: str | None = None) -> dict[str, Any]:
    rows = repo.list(PREFS_COLLECTION)
    row = rows[0] if rows else {}
    return {
        "enabled": bool(row.get("enabled", True)),
        "hour": _clamp_hour(row.get("hour", default_digest_hour()), default_digest_hour()),
        "to": str(row.get("to") or default_to or "").strip()[:200],
    }


def save_prefs(repo: Repo, body: dict[str, Any], *, default_to: str | None = None) -> dict[str, Any]:
    current = get_prefs(repo, default_to=default_to)
    enabled = bool(body.get("enabled", current["enabled"]))
    hour = _clamp_hour(body.get("hour", current["hour"]), current["hour"])
    raw_to = body.get("to") if body.get("to") is not None else current["to"]
    to = str(raw_to or default_to or "").strip()[:200]
    patch = {"enabled": enabled, "hour": hour, "to": to}
    rows = repo.list(PREFS_COLLECTION)
    if rows:
        repo.update(PREFS_COLLECTION, rows[0]["id"], patch)
    else:
        repo.insert(PREFS_COLLECTION, patch)
    return get_prefs(repo, default_to=default_to)


def prefs_payload(repo: Repo, *, default_to: str | None = None) -> dict[str, Any]:
    cfg = email_config()
    prefs = get_prefs(repo, default_to=default_to)
    return {
        **prefs,
        "configured": bool(cfg["provider"] == "smtp" and cfg["host"] and cfg["from"]) or cfg["provider"] == "console",
        "provider": cfg["provider"],
        "fromAddress": cfg["from"],
    }


def _item_view(item: Any) -> tuple[str, str]:
    if isinstance(item, dict):
        return str(item.get("text") or "").strip(), str(item.get("href") or "").strip()
    return str(item or "").strip(), ""


def render_digest(digest: dict[str, Any], *, app_name: str = "", app_url: str = "") -> tuple[str, str]:
    subject = str(digest.get("subject") or "Daily digest").strip()[:240]
    preheader = str(digest.get("preheader") or "").strip()[:240]
    sections = digest.get("sections") if isinstance(digest.get("sections"), list) else []
    esc = html_lib.escape
    base_url = (app_url or _env("APP_URL")).rstrip("/")
    html_parts = [
        '<!doctype html><html><body style="margin:0;padding:0;background:#f4f5f7;font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#111827">',
        f'<span style="display:none;visibility:hidden;opacity:0;color:transparent;height:0;width:0;overflow:hidden">{esc(preheader)}</span>',
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="padding:24px 12px"><tr><td align="center">',
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border-radius:12px;padding:24px;border:1px solid #e5e7eb">',
        f'<tr><td style="font-size:12px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#6366f1;padding-bottom:6px">{esc(app_name or "Daily digest")}</td></tr>',
        f'<tr><td style="font-size:22px;font-weight:800;line-height:1.25;padding-bottom:14px">{esc(subject)}</td></tr>',
    ]
    text_lines = [subject, ""]
    for section in sections:
        if not isinstance(section, dict):
            continue
        heading = str(section.get("heading") or "").strip()
        items = section.get("items") if isinstance(section.get("items"), list) else []
        if heading:
            html_parts.append(f'<tr><td style="padding-top:14px;padding-bottom:6px;font-size:13px;font-weight:800;color:#111827">{esc(heading)}</td></tr>')
            text_lines.extend([heading])
        for item in items:
            text, href = _item_view(item)
            if not text:
                continue
            if href:
                link = href if href.startswith(("http://", "https://", "mailto:")) else (base_url + href if base_url else href)
                html_parts.append(f'<tr><td style="padding:4px 0;font-size:14px;line-height:1.5;color:#374151">• <a href="{esc(link)}" style="color:#4f46e5;text-decoration:underline">{esc(text)}</a></td></tr>')
                text_lines.append(f"- {text}: {link}")
            else:
                html_parts.append(f'<tr><td style="padding:4px 0;font-size:14px;line-height:1.5;color:#374151">• {esc(text)}</td></tr>')
                text_lines.append(f"- {text}")
        text_lines.append("")
    footer = str(digest.get("footer") or "You are receiving this daily digest because it is enabled in your settings.").strip()
    settings_url = f"{base_url}/settings" if base_url else ""
    html_parts.append(f'<tr><td style="padding-top:18px;border-top:1px solid #e5e7eb;font-size:11.5px;line-height:1.5;color:#9ca3af">{esc(footer)}')
    if settings_url:
        html_parts.append(f' <a href="{esc(settings_url)}" style="color:#6b7280">Manage email preferences</a>')
    html_parts.append('</td></tr></table></td></tr></table></body></html>')
    text_lines.append(footer + (f" ({settings_url})" if settings_url else ""))
    return "".join(html_parts), "\n".join(text_lines).strip()


def _iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _has_run(repo: Repo, key: str) -> bool:
    return any(r.get("key") == key for r in repo.list(RUNS_COLLECTION))


def _record_run(repo: Repo, key: str, status: str = "ok") -> None:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    repo.upsert_by(RUNS_COLLECTION, {"key": key}, {"key": key, "status": status, "ranAt": now, "updatedAt": now})


def user_email(repo: Repo, user_id: str) -> str:
    for row in repo.list_global("users"):
        if str(row.get("id")) == user_id:
            return str(row.get("email") or "").strip()
    return ""


def run_daily_email(
    repo: Repo,
    clock: Clock,
    build_digest: Callable[[Repo, Clock], dict[str, Any] | None],
    *,
    app_name: str = "",
    app_url: str = "",
) -> dict[str, Any] | None:
    """Send today's digest for the current tenant if due and non-empty. Returns result or None."""
    uid = current_user_id()
    prefs = get_prefs(repo, default_to=user_email(repo, uid))
    if not prefs["enabled"]:
        return None
    recipient = prefs["to"]
    if not recipient:
        return None
    local_now = clock.now(repo)
    if local_now.hour < prefs["hour"]:
        return None
    today = local_now.date().isoformat()
    key = f"daily_email:{today}"
    if _has_run(repo, key):
        return None
    try:
        digest = build_digest(repo, clock)
        if not digest or not digest.get("sections"):
            return None
        html, text = render_digest(digest, app_name=app_name, app_url=app_url)
        result = send_email(recipient, str(digest.get("subject") or "Daily digest"), html, text, repo=repo, kind="daily_digest")
        _record_run(repo, key, "ok" if result.get("ok") else "failed")
        return {"to": recipient, "subject": str(digest.get("subject") or "Daily digest"), **result}
    except Exception as exc:  # noqa: BLE001 — best-effort; record failure to avoid retry loops
        _record_run(repo, key, "failed")
        return {"ok": False, "to": recipient, "error": f"{type(exc).__name__}: {exc}"[:300]}


def sample_digest(app_name: str = "Starter") -> dict[str, Any]:
    return {
        "subject": f"{app_name} — daily digest test",
        "preheader": "Your daily email digest is configured correctly.",
        "sections": [
            {
                "heading": "It works",
                "items": [
                    "This is a test email from your daily digest.",
                    {"text": "Open settings to change the delivery hour", "href": "/settings"},
                ],
            }
        ],
    }


__all__ = [
    "PREFS_COLLECTION",
    "default_digest_hour",
    "get_prefs",
    "prefs_payload",
    "render_digest",
    "run_daily_email",
    "sample_digest",
    "save_prefs",
    "user_email",
]
