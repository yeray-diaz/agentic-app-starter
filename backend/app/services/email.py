"""Outbound email sender (SMTP + console dev provider) shared by starter apps.

Configure with SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASSWORD / EMAIL_FROM (and optional
EMAIL_REPLY_TO, EMAIL_PROVIDER=smtp). When no SMTP host is configured the console provider logs
the message instead of sending, so local development and tests work without credentials.
Every attempt is recorded in `email_log` (no bodies in production).
"""

from __future__ import annotations

import logging
import os
import re
import smtplib
import ssl
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

import httpx

from ..repository import Repo, current_repo

log = logging.getLogger("starter.email")
LOG_COLLECTION = "email_log"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(f"STARTER_{name}", default).strip()


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def email_config() -> dict[str, Any]:
    resend_key = os.environ.get("RESEND_API_KEY", "").strip()
    provider = (_env("EMAIL_PROVIDER") or ("resend" if resend_key else ("smtp" if _env("SMTP_HOST") else "console"))).lower()
    try:
        port = int(_env("SMTP_PORT", "587") or "587")
    except ValueError:
        port = 587
    return {
        "provider": provider,
        "from": _env("EMAIL_FROM"),
        "replyTo": _env("EMAIL_REPLY_TO"),
        "host": _env("SMTP_HOST") or ("smtp.resend.com" if resend_key else ""),
        "port": port,
        "user": _env("SMTP_USER") or ("resend" if resend_key else ""),
        "password": _env("SMTP_PASSWORD") or resend_key,
        "starttls": _env("SMTP_STARTTLS", "1").lower() not in ("0", "false", "no", "off"),
        "ssl": _env("SMTP_SSL", "0").lower() in ("1", "true", "yes", "on"),
    }


def configured() -> bool:
    cfg = email_config()
    if cfg["provider"] == "console":
        return True
    if cfg["provider"] == "smtp":
        return bool(cfg["host"] and cfg["from"])
    if cfg["provider"] == "resend":
        return bool(cfg["password"] and cfg["from"])
    return False


def _record(repo: Repo, doc: dict[str, Any]) -> None:
    try:
        repo.insert(LOG_COLLECTION, {"at": _iso_now(), **doc})
    except Exception:  # noqa: BLE001 — logging must never break sending
        log.exception("email_log write failed")


def send_email(to: str, subject: str, html: str, text: str, *, repo: Repo | None = None, kind: str = "generic") -> dict[str, Any]:
    """Send one email. Returns {ok, provider, to, id?, error?}; never raises."""
    store = repo or current_repo()
    recipient = str(to or "").strip()
    subject = str(subject or "").strip()[:240]
    cfg = email_config()
    provider = cfg["provider"]
    if not _EMAIL_RE.match(recipient):
        result = {"ok": False, "provider": provider, "to": recipient, "error": "invalid recipient email"}
        _record(store, {"to": recipient, "subject": subject, "kind": kind, "provider": provider, "ok": False, "error": result["error"]})
        return result
    if provider == "console":
        log.info("email (console provider) to=%s subject=%s", recipient, subject)
        result = {"ok": True, "provider": "console", "to": recipient, "id": f"console-{uuid.uuid4().hex[:12]}"}
        _record(store, {"to": recipient, "subject": subject, "kind": kind, "provider": "console", "ok": True, "error": ""})
        return result
    if provider == "resend":
        if not cfg["password"] or not cfg["from"]:
            result = {"ok": False, "provider": "resend", "to": recipient, "error": "RESEND_API_KEY and EMAIL_FROM are required"}
            _record(store, {"to": recipient, "subject": subject, "kind": kind, "provider": "resend", "ok": False, "error": result["error"]})
            return result
        payload: dict[str, Any] = {"from": cfg["from"], "to": [recipient], "subject": subject, "html": html, "text": text}
        if cfg["replyTo"]:
            payload["reply_to"] = cfg["replyTo"]
        error = ""
        ok = False
        resend_id = ""
        try:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {cfg['password']}", "Content-Type": "application/json", "User-Agent": "agentic-app-starter/1.0"},
                json=payload,
                timeout=20.0,
            )
            if resp.status_code >= 400:
                try:
                    detail = resp.json().get("message") or resp.text[:200]
                except Exception:  # noqa: BLE001
                    detail = resp.text[:200]
                error = f"resend HTTP {resp.status_code}: {detail}"[:300]
            else:
                data = resp.json() if resp.content else {}
                resend_id = str(data.get("id") or f"resend-{uuid.uuid4().hex[:12]}")
                ok = True
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("email send failed to=%s provider=resend: %s", recipient, type(exc).__name__)
        result = {"ok": ok, "provider": "resend", "to": recipient, **({"id": resend_id} if ok else {}), **({"error": error} if error else {})}
        _record(store, {"to": recipient, "subject": subject, "kind": kind, "provider": "resend", "ok": ok, "error": error})
        return result
    if provider != "smtp":
        result = {"ok": False, "provider": provider, "to": recipient, "error": f"unknown email provider {provider}"}
        _record(store, {"to": recipient, "subject": subject, "kind": kind, "provider": provider, "ok": False, "error": result["error"]})
        return result
    if not cfg["host"] or not cfg["from"]:
        result = {"ok": False, "provider": provider, "to": recipient, "error": "SMTP_HOST and EMAIL_FROM are required"}
        _record(store, {"to": recipient, "subject": subject, "kind": kind, "provider": provider, "ok": False, "error": result["error"]})
        return result

    msg = EmailMessage()
    msg["From"] = cfg["from"]
    msg["To"] = recipient
    msg["Subject"] = subject
    if cfg["replyTo"]:
        msg["Reply-To"] = cfg["replyTo"]
    msg.set_content(text or "")
    msg.add_alternative(html or f"<pre>{text or ''}</pre>", subtype="html")

    error = ""
    ok = False
    try:
        if cfg["ssl"]:
            client: smtplib.SMTP = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=20, context=ssl.create_default_context())
        else:
            client = smtplib.SMTP(cfg["host"], cfg["port"], timeout=20)
        try:
            if not cfg["ssl"] and cfg["starttls"]:
                client.starttls(context=ssl.create_default_context())
            if cfg["user"] and cfg["password"]:
                client.login(cfg["user"], cfg["password"])
            client.send_message(msg)
            ok = True
        finally:
            try:
                client.quit()
            except Exception:  # noqa: BLE001
                pass
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("email send failed to=%s provider=smtp: %s", recipient, type(exc).__name__)
    result = {"ok": ok, "provider": "smtp", "to": recipient, **({"id": f"smtp-{uuid.uuid4().hex[:12]}"} if ok else {}), **({"error": error} if error else {})}
    _record(store, {"to": recipient, "subject": subject, "kind": kind, "provider": "smtp", "ok": ok, "error": error})
    return result


__all__ = ["LOG_COLLECTION", "configured", "email_config", "send_email"]
