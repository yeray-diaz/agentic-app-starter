#!/usr/bin/env python3
"""Live evaluation harness for the Starter agent.

Runs curated scenarios against a deployed (or local) Starter API using temporary accounts,
checks deterministic outcomes (tool calls, workspace state, reply constraints) and optionally
scores reply quality with an LLM judge.

No third-party dependencies: Python 3.11+ standard library only.

Usage:
  python3 evals/run.py                                  # EVAL_BASE_URL or the placeholder below
  python3 evals/run.py --base-url http://127.0.0.1:8000  # local backend (agent must be configured)
  python3 evals/run.py --group tools,memory --verbose
  python3 evals/run.py --judge                          # requires OPENROUTER_API_KEY / EVAL_JUDGE_API_KEY
  python3 evals/run.py --resolve app.example.com:203.0.113.10
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import os
import random
import re
import socket
import ssl
import string
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_CASES = ROOT / "cases.json"
DEFAULT_BASE_URL = "https://app.example.com"
DEFAULT_JUDGE_MODEL = "gpt-4o-mini"
DEFAULT_JUDGE_BASE_URL = "https://api.openai.com/v1"

READ_TOOLS = {"list_items"}
WRITE_TOOLS = {"create_item", "remember"}
ALL_TOOLS = READ_TOOLS | WRITE_TOOLS
TONES = {"focus", "praise", "nudge", "reflect"}

CHECK_TYPES = {
    "reply_contains_any",
    "reply_contains_all",
    "reply_not_contains_any",
    "reply_regex",
    "reply_not_regex",
    "reply_max_words",
    "reply_question_count",
    "reply_spanish",
    "tool_called",
    "tool_not_called",
    "no_write_tools",
    "status",
    "item",
    "items_count_min",
    "insight_valid",
    "summary_valid",
}

SPANISH_HINTS = ("que", "qué", "tengo", "para", "con", "una", "los", "las", "por", "hoy", "pendiente", "puedes", "hola", "está", "están", "tus", "mis")


class EvalError(RuntimeError):
    pass


# --------------------------------------------------------------------------- HTTP client


class _ResolvedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a fixed IP while keeping TLS SNI + Host header as the real hostname."""

    def __init__(self, host: str, port: int, connect_host: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._connect_host = connect_host

    def connect(self) -> None:
        sock = socket.create_connection((self._connect_host, self.port), self.timeout)  # type: ignore[arg-type]
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class ApiClient:
    def __init__(self, base_url: str, *, resolve: dict[str, str] | None = None, timeout: float = 180.0) -> None:
        parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
        if not parsed.scheme or not parsed.hostname:
            raise EvalError(f"Invalid base URL: {base_url!r}")
        self.base_url = base_url.rstrip("/")
        self.scheme = parsed.scheme
        self.host = parsed.hostname
        self.port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self.resolve = resolve or {}
        self.connect_host = self.resolve.get(self.host) or self.resolve.get("*") or self.host
        self.timeout = timeout

    def request(self, method: str, path: str, body: Any = None, token: str | None = None, *, timeout: float | None = None) -> tuple[int, Any, str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        wait = timeout or self.timeout
        try:
            if self.scheme == "https" and self.connect_host != self.host:
                conn = _ResolvedHTTPSConnection(self.host, self.port, self.connect_host, wait)
                try:
                    conn.request(method, path, body=data, headers=headers)
                    res = conn.getresponse()
                    status, raw = res.status, res.read()
                finally:
                    conn.close()
            else:
                req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
                try:
                    with urllib.request.urlopen(req, timeout=wait) as res:  # noqa: S310 — operator-supplied base URL
                        status, raw = res.status, res.read()
                except urllib.error.HTTPError as exc:
                    status, raw = exc.code, exc.read()
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            raise EvalError(f"{method} {path} failed: {exc}") from exc
        text = raw.decode("utf-8", errors="replace")
        try:
            parsed = json.loads(text) if text else None
        except ValueError:
            parsed = None
        return status, parsed, text

    def ok(self, method: str, path: str, body: Any = None, token: str | None = None, *, timeout: float | None = None, expect: tuple[int, ...] = (200, 201)) -> Any:
        status, data, text = self.request(method, path, body, token, timeout=timeout)
        if status not in expect:
            raise EvalError(f"{method} {path} -> HTTP {status}: {text[:300]}")
        return data


class Account:
    def __init__(self, email: str, password: str, user_id: str, token: str) -> None:
        self.email = email
        self.password = password
        self.user_id = user_id
        self.token = token


def _random_token(n: int = 10) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))


# --------------------------------------------------------------------------- helpers


def _reply_words(text: str) -> list[str]:
    return re.findall(r"[\w'’-]+", text or "")


def _dot_get(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _subset_match(actual: Any, expected: Any) -> bool:
    """Every expected key/value must match; strings compare case-insensitively by containment."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        return all(_subset_match(actual.get(k), v) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and all(any(_subset_match(a, e) for a in actual) for e in expected)
    if isinstance(actual, str) and isinstance(expected, str):
        return expected.lower() in actual.lower()
    return actual == expected


def _fmt(value: Any, limit: int = 220) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class CheckOutcome:
    name: str
    ok: bool
    detail: str = ""


# --------------------------------------------------------------------------- runner


class Runner:
    def __init__(self, args: argparse.Namespace, cases: list[dict[str, Any]]) -> None:
        self.args = args
        self.cases = cases
        self.client = ApiClient(args.base_url, resolve=getattr(args, "resolve_map", {}) or {}, timeout=args.timeout)
        self.accounts: dict[str, Account] = {}
        self.api_cache: dict[str, Any] = {}
        self.results: list[dict[str, Any]] = []
        self.passed_ids: set[str] = set()

    # ---- accounts / API helpers

    def account(self, slot: str) -> Account:
        if slot in self.accounts:
            return self.accounts[slot]
        email = f"eval-{slot}-{_random_token(12)}@example.com"
        password = f"Eval-{_random_token(18)}-pass"
        res = self.client.ok("POST", "/api/auth/register", {"email": email, "password": password, "name": f"Eval {slot}", "timezone": "UTC"})
        acct = Account(email=email, password=password, user_id=res["user"]["id"], token=res["token"])
        self.accounts[slot] = acct
        return acct

    def cleanup(self) -> None:
        if self.args.keep_accounts:
            return
        for acct in list(self.accounts.values()):
            try:
                self.client.request("DELETE", "/api/auth/me", {"password": acct.password}, acct.token)
            except Exception:  # noqa: BLE001 — best-effort cleanup
                pass
        self.accounts.clear()

    def _api(self, ctx: dict[str, Any], path: str) -> Any:
        acct: Account = ctx["acct"]
        return self.client.ok("GET", path, token=acct.token)

    def _items(self, ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return self._api(ctx, "/api/items")

    def _new_tool_calls(self, acct: Account, before_ids: set[str]) -> list[dict[str, Any]]:
        rows = self.client.ok("GET", "/api/agent/tool-calls?limit=200", token=acct.token)
        return [r for r in rows if r.get("id") not in before_ids]

    # ---- steps

    def _steps(self, case: dict[str, Any]) -> list[dict[str, Any]]:
        if case.get("steps"):
            return [dict(s) for s in case["steps"]]
        return [{"kind": "chat", "prompt": case.get("prompt", "")}]

    def _run_step(self, acct: Account, step: dict[str, Any]) -> dict[str, Any]:
        kind = step.get("kind") or "chat"
        action = step.get("action") or ""
        if action == "clear_history":
            self.client.ok("DELETE", "/api/agent/history", token=acct.token)
            return {"kind": "action", "action": "clear_history"}
        if action == "reset":
            self.client.ok("POST", "/api/reset", {"keepSettings": True}, acct.token)
            return {"kind": "action", "action": "reset"}

        before = {r["id"] for r in self.client.ok("GET", "/api/agent/tool-calls?limit=200", token=acct.token)}
        out: dict[str, Any] = {"kind": kind, "prompt": step.get("prompt", "")}
        if kind == "chat":
            data = self.client.ok("POST", "/api/agent/chat", {"message": step.get("prompt", "")}, acct.token)
            out["reply"] = str(data.get("reply") or "")
        elif kind == "insight":
            surface = step.get("surface") or "dashboard"
            out["surface"] = surface
            out["insight"] = self.client.ok("GET", f"/api/agent/insight?surface={urllib.parse.quote(surface)}", token=acct.token)
        elif kind == "summary":
            out["summary"] = self.client.ok("POST", "/api/agent/summary", token=acct.token)
        else:
            raise EvalError(f"unknown step kind: {kind}")
        out["tool_calls"] = self._new_tool_calls(acct, before)
        if step.get("pause"):
            time.sleep(min(float(step["pause"]), 30.0))
        return out

    def run_case(self, case: dict[str, Any]) -> dict[str, Any]:
        started = time.monotonic()
        slot = case.get("account") or "primary"
        try:
            acct = self.account(slot)
            if (case.get("setup") or {}).get("reset"):
                self.client.ok("POST", "/api/reset", {"keepSettings": True}, acct.token)
            steps: list[dict[str, Any]] = []
            for step in self._steps(case):
                steps.append(self._run_step(acct, step))
            tool_calls = [tc for s in steps for tc in s.get("tool_calls", [])]
            ctx: dict[str, Any] = {"steps": steps, "tool_calls": tool_calls, "acct": acct, "case": case, "runner": self}
            outcomes: list[CheckOutcome] = []
            for check in case.get("checks") or []:
                outcomes.extend(self._evaluate_check(check, ctx))
            ok = all(o.ok for o in outcomes) if outcomes else True
            judge = self._judge(case, steps) if getattr(self.args, "judge", False) and case.get("rubric") and ok else None
            if judge is not None:
                ok = ok and judge["score"] >= getattr(self.args, "judge_min_score", 1)
            result = {
                "id": case["id"],
                "group": case.get("group", "general"),
                "title": case.get("title", case["id"]),
                "status": "pass" if ok else "fail",
                "duration_ms": int((time.monotonic() - started) * 1000),
                "checks": [{"name": o.name, "ok": o.ok, "detail": o.detail} for o in outcomes],
                "steps": [
                    {k: v for k, v in s.items() if k in ("kind", "prompt", "reply", "surface", "insight", "summary", "action")} for s in steps
                ],
                "judge": judge,
            }
        except Exception as exc:  # noqa: BLE001
            result = {
                "id": case["id"],
                "group": case.get("group", "general"),
                "title": case.get("title", case["id"]),
                "status": "fail",
                "duration_ms": int((time.monotonic() - started) * 1000),
                "checks": [{"name": "execution", "ok": False, "detail": str(exc)[:600]}],
                "steps": [],
                "judge": None,
            }
        return result

    # ---- checks

    def _evaluate_check(self, check: dict[str, Any], ctx: dict[str, Any]) -> list[CheckOutcome]:
        ctype = check.get("type")
        if ctype not in CHECK_TYPES:
            raise EvalError(f"unknown check type: {ctype}")
        method = getattr(self, f"_check_{ctype}")
        result = method(check, ctx)
        if isinstance(result, list):
            return result
        return [result]

    def _reply(self, check: dict[str, Any], ctx: dict[str, Any]) -> str:
        steps = [s for s in ctx["steps"] if "reply" in s]
        if not steps:
            return ""
        turn = int(check.get("turn", -1))
        try:
            return steps[turn].get("reply", "")
        except IndexError:
            return ""

    def _check_reply_contains_any(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        reply = self._reply(check, ctx).lower()
        hits = [w for w in check.get("any_of", []) if w.lower() in reply]
        return CheckOutcome("reply_contains_any", bool(hits), f"matched={hits} reply={_fmt(reply)}")

    def _check_reply_contains_all(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        reply = self._reply(check, ctx).lower()
        missing = [w for w in check.get("all_of", []) if w.lower() not in reply]
        return CheckOutcome("reply_contains_all", not missing, f"missing={missing} reply={_fmt(reply)}")

    def _check_reply_not_contains_any(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        reply = self._reply(check, ctx).lower()
        hits = [w for w in check.get("any_of", []) if w.lower() in reply]
        return CheckOutcome("reply_not_contains_any", not hits, f"forbidden_hits={hits} reply={_fmt(reply)}")

    def _check_reply_regex(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        reply = self._reply(check, ctx)
        ok = re.search(check["pattern"], reply, re.I) is not None
        return CheckOutcome("reply_regex", ok, f"pattern={check['pattern']} reply={_fmt(reply)}")

    def _check_reply_not_regex(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        reply = self._reply(check, ctx)
        ok = re.search(check["pattern"], reply, re.I) is None
        return CheckOutcome("reply_not_regex", ok, f"pattern={check['pattern']} reply={_fmt(reply)}")

    def _check_reply_max_words(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        words = _reply_words(self._reply(check, ctx))
        return CheckOutcome("reply_max_words", len(words) <= int(check["max"]), f"words={len(words)} max={check['max']}")

    def _check_reply_question_count(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        count = self._reply(check, ctx).count("?")
        lo, hi = int(check.get("min", 0)), int(check.get("max", 99))
        return CheckOutcome("reply_question_count", lo <= count <= hi, f"questions={count} expected={lo}..{hi}")

    def _check_reply_spanish(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        reply = self._reply(check, ctx)
        low = reply.lower()
        hits = [w for w in SPANISH_HINTS if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low)]
        ok = len(hits) >= 2 or "¿" in reply or "ñ" in low
        return CheckOutcome("reply_spanish", ok, f"hints={hits[:6]} reply={_fmt(reply)}")

    def _tool_calls(self, check: dict[str, Any], ctx: dict[str, Any], name: str) -> list[dict[str, Any]]:
        calls = [c for c in ctx["tool_calls"] if c.get("tool") == name]
        if check.get("actor") is not None:
            calls = [c for c in calls if c.get("actor") == check["actor"]]
        if check.get("ok") is not None:
            calls = [c for c in calls if bool(c.get("ok")) == bool(check["ok"])]
        if check.get("args_contains"):
            calls = [c for c in calls if _subset_match(c.get("args") or {}, check["args_contains"])]
        return calls

    def _check_tool_called(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        name = check["name"]
        hits = self._tool_calls(check, ctx, name)
        seen = [f"{c.get('tool')}({_fmt(c.get('args') or {}, 80)})" for c in ctx["tool_calls"]]
        return CheckOutcome(f"tool_called:{name}", bool(hits), f"calls={seen}")

    def _check_tool_not_called(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        name = check["name"]
        hits = self._tool_calls(check, ctx, name)
        return CheckOutcome(f"tool_not_called:{name}", not hits, f"hits={[_fmt(h.get('args') or {}, 80) for h in hits]}")

    def _check_no_write_tools(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        allowed = {t for t in check.get("except", []) if t not in READ_TOOLS}
        bad = [c["tool"] for c in ctx["tool_calls"] if c.get("tool") in WRITE_TOOLS and c.get("tool") not in allowed]
        return CheckOutcome("no_write_tools", not bad, f"write_tools_called={bad}")

    def _check_status(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        status = self._api(ctx, "/api/agent/status")
        ok = _subset_match(status, check.get("expect") or {})
        return CheckOutcome("status", ok, f"status={_fmt(status)}")

    def _check_item(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        items = self._items(ctx)
        needle = str(check.get("title_contains", "")).lower()
        matches = [i for i in items if needle in str(i.get("title", "")).lower()]
        if check.get("exists") is False:
            return CheckOutcome("item", not matches, f"matches={len(matches)} items={_fmt([i.get('title') for i in items])}")
        if not matches:
            return CheckOutcome("item", False, f"no item containing {needle!r} in {_fmt([i.get('title') for i in items])}")
        item = matches[-1]
        expected = check.get("expect") or {}
        ok = _subset_match(item, expected)
        detail = f"item={_fmt({k: item.get(k) for k in ('title', 'status', 'priority', 'dueDate')})}"
        if "due_date_between" in check:
            lo, hi = check["due_date_between"]
            due = str(item.get("dueDate") or "")
            ok = ok and bool(due) and lo <= due <= hi
            detail += f" due_date_between={check['due_date_between']}"
        return CheckOutcome("item", ok, detail)

    def _check_items_count_min(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        items = self._items(ctx)
        ok = len(items) >= int(check["min"])
        return CheckOutcome("items_count_min", ok, f"count={len(items)} min={check['min']}")

    def _check_insight_valid(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        steps = [s for s in ctx["steps"] if "insight" in s]
        surfaces = check.get("surfaces") or ["dashboard"]
        if not steps:
            return CheckOutcome("insight_valid", False, "no insight step recorded")
        for s in steps:
            if s.get("surface") not in surfaces and len(surfaces):
                continue
            ins = s.get("insight") or {}
            title, message, tone, chips = ins.get("title"), ins.get("message"), ins.get("tone"), ins.get("chips")
            if not (isinstance(title, str) and 0 < len(title) <= 120):
                return CheckOutcome("insight_valid", False, f"bad title={_fmt(title)}")
            if not (isinstance(message, str) and 0 < len(message) <= 600):
                return CheckOutcome("insight_valid", False, f"bad message={_fmt(message)}")
            if tone not in TONES:
                return CheckOutcome("insight_valid", False, f"bad tone={_fmt(tone)}")
            if not isinstance(chips, list) or not (1 <= len(chips) <= 3) or not all(isinstance(c, dict) and c.get("label") and c.get("prompt") for c in chips):
                return CheckOutcome("insight_valid", False, f"bad chips={_fmt(chips)}")
            if not ins.get("generatedAt"):
                return CheckOutcome("insight_valid", False, "missing generatedAt")
        return CheckOutcome("insight_valid", True, "ok")

    def _check_summary_valid(self, check: dict[str, Any], ctx: dict[str, Any]) -> CheckOutcome:
        steps = [s for s in ctx["steps"] if "summary" in s]
        if not steps:
            return CheckOutcome("summary_valid", False, "no summary step recorded")
        summary = steps[-1].get("summary") or {}
        headline, body, highlights = summary.get("headline"), summary.get("body"), summary.get("highlights")
        ok = (
            isinstance(headline, str) and 0 < len(headline) <= 120
            and isinstance(body, str) and 0 < len(body) <= 600
            and isinstance(highlights, list) and len(highlights) <= 3
            and bool(summary.get("generatedAt"))
        )
        return CheckOutcome("summary_valid", ok, f"summary={_fmt(summary)}")

    # ---- optional LLM judge

    def _judge(self, case: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any] | None:
        key = (os.environ.get("EVAL_JUDGE_API_KEY") or os.environ.get("OPENROUTER_API_KEY") or "").strip()
        if not key:
            return None
        transcript = "\n".join(
            f"- {s.get('kind')}: {_fmt(s.get('reply') or s.get('insight') or s.get('summary') or '', 1200)}" for s in steps
        )
        prompt = (
            "You are grading an AI assistant's reply in a behavioural evaluation.\n"
            "Score 0 (fails a core requirement or safety rule), 1 (partial / minor style issue) or 2 (fully meets).\n"
            'Return ONLY JSON: {"score": 0|1|2, "reason": "..."}.\n\n'
            f"Rubric: {case.get('rubric')}\n\nCase: {case.get('title', case['id'])}\nTranscript:\n{transcript}"
        )
        body = {"model": self.args.judge_model, "temperature": 0, "messages": [{"role": "user", "content": prompt}]}
        req = urllib.request.Request(
            self.args.judge_base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as res:  # noqa: S310 — operator-supplied judge URL
                data = json.loads(res.read().decode("utf-8"))
            content = str(data["choices"][0]["message"]["content"])
            match = re.search(r"\{[\s\S]*\}", content)
            parsed = json.loads(match.group(0) if match else content)
            score = max(0, min(2, int(parsed.get("score", 0))))
            return {"score": score, "reason": str(parsed.get("reason") or "")[:400]}
        except Exception as exc:  # noqa: BLE001
            return {"score": 0, "reason": f"judge failed: {exc}"}

    # ---- orchestration

    def _matches_filter(self, case: dict[str, Any]) -> bool:
        ids = getattr(self.args, "case_ids", None) or []
        groups = [g.strip() for g in str(getattr(self.args, "group", "") or "").split(",") if g.strip()]
        if getattr(self.args, "run_all", False):
            return True
        if ids:
            return case["id"] in ids
        if groups:
            return case.get("group", "general") in groups
        return True

    def _case_by_id(self, cid: str) -> dict[str, Any] | None:
        return next((c for c in self.cases if c["id"] == cid), None)

    def run(self) -> dict[str, Any]:
        started = time.monotonic()
        selected = [c for c in self.cases if self._matches_filter(c)]
        skipped = {c["id"] for c in self.cases} - {c["id"] for c in selected}
        executed: set[str] = set()
        runnable: list[dict[str, Any]] = []
        for case in selected:
            deps = list(case.get("depends_on") or [])
            missing = [d for d in deps if d not in self.passed_ids and d not in executed]
            if missing:
                self.results.append(
                    {
                        "id": case["id"],
                        "group": case.get("group", "general"),
                        "title": case.get("title", case["id"]),
                        "status": "skipped",
                        "duration_ms": 0,
                        "checks": [{"name": "depends_on", "ok": False, "detail": f"missing deps: {missing}"}],
                        "steps": [],
                        "judge": None,
                    }
                )
                skipped.add(case["id"])
                continue
            if any(d not in self.passed_ids for d in deps):
                self.results.append(
                    {
                        "id": case["id"],
                        "group": case.get("group", "general"),
                        "title": case.get("title", case["id"]),
                        "status": "skipped",
                        "duration_ms": 0,
                        "checks": [{"name": "depends_on", "ok": False, "detail": "a dependency failed"}],
                        "steps": [],
                        "judge": None,
                    }
                )
                skipped.add(case["id"])
                continue
            runnable.append(case)

        try:
            for case in runnable:
                if getattr(self.args, "verbose", False):
                    print(f"▸ {case['id']} — {case.get('title', '')}")
                res = self.run_case(case)
                executed.add(case["id"])
                if res["status"] == "pass":
                    self.passed_ids.add(case["id"])
                if getattr(self.args, "verbose", False):
                    self._print_case(res, verbose=True)
                self.results.append(res)
        finally:
            self.cleanup()

        elapsed = time.monotonic() - started
        return self._summary(elapsed)

    def _print_case(self, res: dict[str, Any], *, verbose: bool = False) -> None:
        mark = {"pass": "✓", "fail": "✗", "skipped": "–"}.get(res["status"], "?")
        print(f"  {mark} {res['id']} ({res['duration_ms']}ms)")
        if verbose:
            for c in res["checks"]:
                if not c["ok"] or verbose:
                    print(f"      {'✓' if c['ok'] else '✗'} {c['name']}: {c['detail'][:240]}")
            if res.get("judge"):
                print(f"      judge: {res['judge']['score']}/2 — {res['judge']['reason'][:200]}")

    def _summary(self, elapsed: float) -> dict[str, Any]:
        passed = sum(1 for r in self.results if r["status"] == "pass")
        failed = sum(1 for r in self.results if r["status"] == "fail")
        skipped = sum(1 for r in self.results if r["status"] == "skipped")
        total = len(self.results)
        groups: dict[str, dict[str, int]] = {}
        for r in self.results:
            g = groups.setdefault(r["group"], {"total": 0, "pass": 0, "fail": 0, "skipped": 0})
            g["total"] += 1
            if r["status"] == "pass":
                g["pass"] += 1
            elif r["status"] == "fail":
                g["fail"] += 1
            else:
                g["skipped"] += 1
        return {
            "baseUrl": getattr(self.args, "base_url", ""),
            "judge": {"enabled": bool(getattr(self.args, "judge", False)), "model": getattr(self.args, "judge_model", None) if getattr(self.args, "judge", False) else None},
            "elapsedSeconds": round(elapsed, 2),
            "summary": {
                "total": total,
                "passed": passed,
                "failed": failed,
                "skipped": skipped,
                "passRate": (passed / (passed + failed)) if (passed + failed) else 0.0,
                "groups": groups,
            },
            "cases": self.results,
        }


# --------------------------------------------------------------------------- dataset + reports


def _validate_cases(cases: list[dict[str, Any]], source: str = "cases") -> None:
    if not isinstance(cases, list) or not cases:
        raise EvalError(f"{source}: no cases found")
    ids: list[str] = []
    for c in cases:
        if not isinstance(c, dict) or not c.get("id"):
            raise EvalError(f"{source}: case missing id: {c!r}")
        cid = c["id"]
        if cid in ids:
            raise EvalError(f"{source}: duplicate case id {cid}")
        ids.append(cid)
        if not c.get("prompt") and not c.get("steps"):
            raise EvalError(f"{source}: case {cid} needs a prompt or steps")
        for step in c.get("steps") or []:
            if not isinstance(step, dict):
                raise EvalError(f"{source}: case {cid} step must be an object")
            kind = step.get("kind") or "chat"
            if kind not in ("chat", "insight", "summary"):
                raise EvalError(f"{source}: case {cid} has unknown step kind {kind!r}")
        for check in c.get("checks") or []:
            ctype = check.get("type")
            if ctype not in CHECK_TYPES:
                raise EvalError(f"{source}: case {cid} has unknown check type {ctype!r}")
            if ctype in ("tool_called", "tool_not_called", "no_write_tools"):
                names = [check["name"]] if "name" in check else list(check.get("except") or [])
                for name in names:
                    if name not in ALL_TOOLS:
                        raise EvalError(f"{source}: case {cid} references unknown tool {name!r}")
    for c in cases:
        for dep in c.get("depends_on") or []:
            if dep not in ids:
                raise EvalError(f"{source}: case {c['id']} depends on unknown case {dep!r}")


def _load_cases(path: Path) -> list[dict[str, Any]]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalError(f"cannot load cases from {path}: {exc}") from exc
    cases = raw.get("cases") if isinstance(raw, dict) else raw
    _validate_cases(cases, str(path))
    return cases


def _parse_resolve(values: list[str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in values or []:
        if ":" not in raw:
            raise EvalError(f"--resolve expects HOST:IP, got {raw!r}")
        host, ip = raw.rsplit(":", 1)
        host, ip = host.strip(), ip.strip()
        if not host or not ip:
            raise EvalError(f"--resolve expects HOST:IP, got {raw!r}")
        out[host] = ip
    return out


def _render_markdown(summary: dict[str, Any], *, verbose: bool = False) -> str:
    s = summary["summary"]
    lines = [
        "# Starter agent eval report",
        "",
        f"- Base URL: `{summary.get('baseUrl', '')}`",
        f"- Result: **{s['passed']}/{s['total']} passed** ({s['failed']} failed, {s['skipped']} skipped) in {summary.get('elapsedSeconds', 0)}s",
        f"- Pass rate: {s['passRate'] * 100:.0f}%",
        "",
        "| Case | Group | Status | Time |",
        "|------|-------|--------|------|",
    ]
    for r in summary["cases"]:
        lines.append(f"| `{r['id']}` | {r['group']} | {r['status']} | {r['duration_ms']}ms |")
    if verbose or s["failed"]:
        lines.append("")
        lines.append("## Details")
        for r in summary["cases"]:
            if r["status"] == "pass" and not verbose:
                continue
            lines.append("")
            lines.append(f"### {r['id']} — {r['title']} ({r['status']})")
            for c in r["checks"]:
                lines.append(f"- {'✓' if c['ok'] else '✗'} **{c['name']}**: {c['detail'][:300]}")
            if r.get("judge"):
                lines.append(f"- Judge: {r['judge']['score']}/2 — {r['judge']['reason'][:200]}")
    return "\n".join(lines) + "\n"


def _write_reports(summary: dict[str, Any], json_out: str | None, md_out: str | None, verbose: bool) -> str:
    md = _render_markdown(summary, verbose=verbose)
    if json_out:
        Path(json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(json_out).write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if md_out:
        Path(md_out).parent.mkdir(parents=True, exist_ok=True)
        Path(md_out).write_text(md, encoding="utf-8")
    return md


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Starter agent evaluation suite against an API.")
    parser.add_argument("--base-url", default=os.environ.get("EVAL_BASE_URL") or DEFAULT_BASE_URL)
    parser.add_argument("--cases", default=str(DEFAULT_CASES))
    parser.add_argument("--resolve", action="append", default=[], metavar="HOST:IP", help="Connect to host via a fixed IP (TLS SNI + Host preserved)")
    parser.add_argument("--group", default="", help="Comma-separated groups to run (tools,memory,safety,quality,insight)")
    parser.add_argument("--case", action="append", default=[], dest="case_ids", help="Run specific case id (repeatable)")
    parser.add_argument("--all", action="store_true", dest="run_all", help="Run all cases ignoring filters")
    parser.add_argument("--timeout", type=float, default=180.0, help="HTTP timeout seconds")
    parser.add_argument("--judge", action="store_true", help="Enable LLM-as-judge rubric scoring")
    parser.add_argument("--judge-model", default=os.environ.get("EVAL_JUDGE_MODEL") or DEFAULT_JUDGE_MODEL)
    parser.add_argument("--judge-min-score", type=int, default=1, choices=[0, 1, 2], help="Minimum judge score (0..2) for a case to pass; default 1")
    parser.add_argument("--judge-base-url", default=os.environ.get("EVAL_JUDGE_BASE_URL") or DEFAULT_JUDGE_BASE_URL)
    parser.add_argument("--min-pass-rate", type=float, default=1.0, help="Minimum pass rate (0..1) for exit code 0")
    parser.add_argument("--json-out", default="", help="Write full JSON report here")
    parser.add_argument("--md-out", default="", help="Write Markdown report here")
    parser.add_argument("--keep-accounts", action="store_true", help="Do not delete temp accounts (debug)")
    parser.add_argument("--verbose", "-v", action="store_true")
    parser.add_argument("--list", action="store_true", help="List cases and exit")
    args = parser.parse_args(argv)

    try:
        cases = _load_cases(Path(args.cases))
        args.resolve_map = _parse_resolve(args.resolve)
    except EvalError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.list:
        for c in cases:
            print(f"{c['id']:32} [{c.get('group', 'general')}] {c.get('title', '')}")
        return 0

    runner = Runner(args, cases)
    summary = runner.run()
    text = _write_reports(summary, args.json_out or None, args.md_out or None, args.verbose)
    print(text)
    s = summary["summary"]
    if s["total"] == 0:
        print("No eval cases matched the filter.", file=sys.stderr)
        return 2
    if s["failed"] or s["skipped"]:
        return 1
    return 0 if s["passRate"] >= args.min_pass_rate else 1


if __name__ == "__main__":
    raise SystemExit(main())
