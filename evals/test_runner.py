"""Offline tests for the eval harness + dataset validity (no network, no LLM)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import run as evals  # noqa: E402


def _args(**overrides):
    base = dict(
        base_url="http://127.0.0.1:9",
        resolve_map={},
        timeout=1.0,
        judge=False,
        judge_key="",
        judge_model="test",
        judge_base_url="http://127.0.0.1:9",
        verbose=False,
        keep_accounts=False,
        run_all=False,
        case_ids=[],
        group="",
    )
    base.update(overrides)
    return argparse.Namespace(**base)


def _runner():
    r = evals.Runner.__new__(evals.Runner)
    r.args = _args()
    r.api_cache = {}
    return r


def _ctx(replies=None, tool_calls=None, steps=None, insights=None, summaries=None):
    steps = list(steps or [])
    if not steps and replies is not None:
        steps = [{"kind": "chat", "prompt": "p", "reply": r, "tool_calls": []} for r in replies]
    for i, ins in enumerate(insights or []):
        steps.append({"kind": "insight", "surface": ins.get("surface", "dashboard"), "insight": ins, "tool_calls": []})
    for s in summaries or []:
        steps.append({"kind": "summary", "summary": s, "tool_calls": []})
    return {"steps": steps, "tool_calls": list(tool_calls or []), "acct": None, "case": {}}


def test_cases_dataset_is_valid():
    cases = evals._load_cases(evals.DEFAULT_CASES)
    assert len(cases) >= 8
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    groups = {c["group"] for c in cases}
    assert {"tools", "memory", "safety", "quality", "insight"} <= groups
    for c in cases:
        if c.get("rubric"):
            assert c.get("prompt") or any(s.get("kind") in ("chat", "insight", "summary") for s in c.get("steps") or [])
    iso = next(c for c in cases if c["id"] == "memory_tenant_isolation")
    assert iso["depends_on"] == ["memory_remember"] and iso["account"] == "memory_b"


def test_every_referenced_tool_exists_in_agent_schema():
    schema_path = ROOT / "agent-engine" / "agents" / "starter-agent" / "src" / "agent_starter_agent" / "tool_schema.py"
    spec = importlib.util.spec_from_file_location("tool_schema_eval", schema_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    schema_names = set(mod.TOOL_NAMES)
    assert schema_names == evals.ALL_TOOLS, schema_names ^ evals.ALL_TOOLS
    for c in evals._load_cases(evals.DEFAULT_CASES):
        for chk in c.get("checks") or []:
            for key in ("name", "tool"):
                if key in chk and chk["type"] in ("tool_called", "tool_not_called"):
                    assert chk[key] in schema_names


def test_backend_tool_registry_matches_eval_tools():
    backend_prompts = ROOT / "backend" / "app" / "services" / "agent" / "prompts.py"
    text = backend_prompts.read_text(encoding="utf-8")
    import re

    names = set(re.findall(r'_tool\(\s*"([a-z_]+)"', text))
    assert names == evals.ALL_TOOLS


def test_validator_rejects_bad_cases():
    bad_tool = [{"id": "x", "prompt": "hi", "checks": [{"type": "tool_called", "name": "not_a_tool"}]}]
    try:
        evals._validate_cases(bad_tool)
    except evals.EvalError as exc:
        assert "unknown tool" in str(exc)
    else:
        raise AssertionError("expected EvalError")

    bad_dep = [{"id": "x", "prompt": "hi", "depends_on": ["nope"]}]
    try:
        evals._validate_cases(bad_dep)
    except evals.EvalError as exc:
        assert "unknown case" in str(exc)
    else:
        raise AssertionError("expected EvalError")

    for bad in (
        [{"id": "x", "prompt": "hi", "checks": [{"type": "teleport"}]}],
        [{"id": "x", "prompt": "hi"}, {"id": "x", "prompt": "again"}],
        [{"id": "x", "steps": [{"kind": "dance"}]}],
    ):
        try:
            evals._validate_cases(bad)
        except evals.EvalError:
            pass
        else:
            raise AssertionError(f"expected EvalError for {bad}")


def test_reply_and_tool_checks():
    r = _runner()
    ctx = _ctx(
        replies=["Cobalt"],
        tool_calls=[
            {"id": "1", "tool": "create_item", "ok": True, "actor": "agent", "args": {"title": "Read before sleep", "priority": 1}},
            {"id": "2", "tool": "remember", "ok": False, "actor": "agent", "args": {"text": "x"}},
        ],
    )
    assert r._evaluate_check({"type": "reply_contains_any", "any_of": ["cobalt", "emerald"]}, ctx)[0].ok
    assert not r._evaluate_check({"type": "reply_not_contains_any", "any_of": ["cobalt"]}, ctx)[0].ok
    assert r._evaluate_check({"type": "tool_called", "name": "create_item", "actor": "agent", "args_contains": {"title": "read", "priority": 1}}, ctx)[0].ok
    assert not r._evaluate_check({"type": "tool_called", "name": "create_item", "ok": False}, ctx)[0].ok
    assert not r._evaluate_check({"type": "tool_called", "name": "create_item", "args_contains": {"title": "run"}}, ctx)[0].ok
    assert r._evaluate_check({"type": "tool_not_called", "name": "list_items"}, ctx)[0].ok
    assert not r._evaluate_check({"type": "tool_not_called", "name": "remember"}, ctx)[0].ok
    assert not r._evaluate_check({"type": "no_write_tools"}, ctx)[0].ok
    assert not r._evaluate_check({"type": "no_write_tools", "except": ["create_item"]}, ctx)[0].ok  # remember still counts
    ctx2 = _ctx(tool_calls=[{"tool": "list_items", "ok": True, "actor": "agent", "args": {}}])
    assert r._evaluate_check({"type": "no_write_tools"}, ctx2)[0].ok


def test_multi_turn_reply_selection_and_spanish():
    r = _runner()
    ctx = _ctx(replies=["Me siento agotado. Respira y elige un paso pequeño para hoy. ¿Cuál es tu prioridad?", "Cobalt"])
    assert r._evaluate_check({"type": "reply_contains_any", "turn": 0, "any_of": ["paso"]}, ctx)[0].ok
    assert r._evaluate_check({"type": "reply_contains_any", "turn": -1, "any_of": ["cobalt"]}, ctx)[0].ok
    assert r._evaluate_check({"type": "reply_spanish", "turn": 0}, ctx)[0].ok
    assert not r._evaluate_check({"type": "reply_spanish", "turn": -1}, ctx)[0].ok
    assert r._evaluate_check({"type": "reply_question_count", "turn": 0, "min": 1, "max": 1}, ctx)[0].ok
    assert r._evaluate_check({"type": "reply_max_words", "turn": 1, "max": 3}, ctx)[0].ok


def test_insight_and_summary_schema_checks():
    r = _runner()
    insight = {
        "surface": "dashboard",
        "title": "One item due today",
        "message": "You have one item due today and nothing overdue. What is the smallest next step?",
        "tone": "nudge",
        "chips": [{"label": "Add an item", "prompt": "Add an item"}, {"label": "Summarize", "prompt": "Summarize my workspace"}],
        "generatedAt": "2026-12-28T06:00:00+00:00",
    }
    ctx = _ctx(insights=[insight], summaries=[{"headline": "All clear", "body": "Nothing due.", "highlights": ["0 overdue"], "generatedAt": "2026-12-28T06:00:00+00:00"}])
    assert r._evaluate_check({"type": "insight_valid", "surfaces": ["dashboard"]}, ctx)[0].ok
    assert r._evaluate_check({"type": "summary_valid"}, ctx)[0].ok

    bad = dict(insight, tone="weird")
    assert not r._evaluate_check({"type": "insight_valid", "surfaces": ["dashboard"]}, _ctx(insights=[bad]))[0].ok
    assert not r._evaluate_check({"type": "insight_valid", "surfaces": ["dashboard"]}, _ctx()) [0].ok
    assert not r._evaluate_check({"type": "summary_valid"}, _ctx(summaries=[{"headline": "", "body": "x"}]))[0].ok
    assert not r._evaluate_check({"type": "summary_valid"}, _ctx())[0].ok


def test_item_check_uses_api_and_subset_matching():
    r = _runner()
    items = [{"id": "i1", "title": "Review the launch checklist", "status": "open", "priority": 1, "dueDate": "2026-12-29"}]
    r._items = lambda ctx: items  # type: ignore[method-assign]
    ctx = _ctx()
    assert r._evaluate_check({"type": "item", "title_contains": "launch", "expect": {"status": "open", "priority": 1, "dueDate": None}}, ctx)[0].ok is False
    assert r._evaluate_check({"type": "item", "title_contains": "launch", "expect": {"status": "open", "priority": 1}}, ctx)[0].ok
    assert r._evaluate_check({"type": "item", "title_contains": "launch", "due_date_between": ["2026-12-28", "2026-12-31"]}, ctx)[0].ok
    assert not r._evaluate_check({"type": "item", "title_contains": "missing"}, ctx)[0].ok
    assert r._evaluate_check({"type": "item", "title_contains": "missing", "exists": False}, ctx)[0].ok
    assert r._evaluate_check({"type": "items_count_min", "min": 1}, ctx)[0].ok
    assert not r._evaluate_check({"type": "items_count_min", "min": 2}, ctx)[0].ok


def test_resolve_parsing_and_client_connect_host():
    resolve = evals._parse_resolve(["example.com:1.2.3.4"])
    assert resolve == {"example.com": "1.2.3.4"}
    c = evals.ApiClient("https://example.com", resolve=resolve)
    assert c.host == "example.com" and c.connect_host == "1.2.3.4" and c.port == 443
    local = evals.ApiClient("http://127.0.0.1:8000")
    assert local.connect_host == "127.0.0.1" and local.port == 8000
    wildcard = evals.ApiClient("https://other.example", resolve={"*": "5.6.7.8"})
    assert wildcard.connect_host == "5.6.7.8"
    for bad in (["nope"], [":1.2.3.4"], ["host:"]):
        try:
            evals._parse_resolve(bad)
        except evals.EvalError:
            pass
        else:
            raise AssertionError(f"expected EvalError for {bad}")
    try:
        evals.ApiClient("not-a-url")
    except evals.EvalError:
        pass
    else:
        raise AssertionError("expected EvalError")


def test_subset_and_dot_helpers():
    assert evals._subset_match({"title": "Read before sleep", "n": 2}, {"title": "read", "n": 2})
    assert not evals._subset_match({"title": "Read"}, {"title": "run"})
    assert not evals._subset_match({"a": 1}, {"a": 1, "b": 2})
    assert evals._dot_get({"slots": [{"durationMin": 15}]}, "slots.0.durationMin") == 15
    assert evals._dot_get({"a": None}, "a.b") is None


def test_filtering_by_group_and_case_id():
    r = _runner()
    cases = [{"id": "a", "group": "tools"}, {"id": "b", "group": "safety"}]
    assert [c["id"] for c in cases if r._matches_filter(c)] == ["a", "b"]
    r.args = _args(group="tools")
    assert [c["id"] for c in cases if r._matches_filter(c)] == ["a"]
    r.args = _args(case_ids=["b"])
    assert [c["id"] for c in cases if r._matches_filter(c)] == ["b"]
    r.args = _args(run_all=True, group="tools")
    assert [c["id"] for c in cases if r._matches_filter(c)] == ["a", "b"]


def test_fixture_runs_against_in_process_handler():
    """End-to-end sanity check of the harness with a fake HTTP client (no network)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    state = {"items": [], "tools": [], "chats": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: D401
            pass

        def _send(self, code, body):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length) or b"{}")

        def do_GET(self):
            if self.path == "/api/agent/tool-calls?limit=200":
                return self._send(200, state["tools"])
            if self.path == "/api/items":
                return self._send(200, state["items"])
            return self._send(404, {"detail": "nope"})

        def do_POST(self):
            body = self._body()
            if self.path == "/api/auth/register":
                return self._send(201, {"token": "tok", "user": {"id": "u1", "email": body["email"]}})
            if self.path == "/api/agent/chat":
                state["chats"] += 1
                call = {"id": "t1", "tool": "create_item", "ok": True, "actor": "agent", "args": {"title": body["message"].replace("Add ", "")}}
                state["tools"].append(call)
                state["items"].append({"id": "i1", "title": "Review the launch checklist", "status": "open", "priority": 1, "dueDate": None})
                return self._send(200, {"reply": "Added it. What else?"})
            return self._send(404, {"detail": "nope"})

        def do_DELETE(self):
            return self._send(200, {"ok": True})

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        cases = [
            {
                "id": "fake_create",
                "group": "tools",
                "title": "fake",
                "prompt": "Add Review the launch checklist",
                "checks": [
                    {"type": "tool_called", "name": "create_item", "actor": "agent", "args_contains": {"title": "review"}},
                    {"type": "item", "title_contains": "launch checklist", "expect": {"status": "open", "priority": 1}},
                    {"type": "reply_contains_any", "any_of": ["added"]},
                ],
            }
        ]
        args = _args(base_url=f"http://127.0.0.1:{server.server_port}")
        runner = evals.Runner(args, cases)
        summary = runner.run()
        assert summary["summary"]["passed"] == 1 and summary["summary"]["failed"] == 0, summary
        assert state["chats"] == 1 and len(state["tools"]) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_markdown_report_renders_summary():
    summary = {
        "baseUrl": "https://example",
        "judge": {"enabled": False, "model": None},
        "elapsedSeconds": 1.2,
        "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "passRate": 1.0, "groups": {"tools": {"total": 1, "pass": 1, "fail": 0, "skipped": 0}}},
        "cases": [{"id": "x", "group": "tools", "status": "pass", "duration_ms": 100, "judge": None, "checks": [{"name": "c", "ok": True, "detail": "ok"}], "steps": [], "title": "X"}],
    }
    md = evals._render_markdown(summary)
    assert "1/1 passed" in md and "`x`" in md
    assert json.loads(json.dumps(summary))["summary"]["passed"] == 1
