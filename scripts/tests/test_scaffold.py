"""Tests for scripts/scaffold.py and the template's scaffold markers.

These tests live only in the starter repo (the generated app deletes scripts/tests) and are run by
./scripts/check.sh and CI. They generate real sample apps in tmp dirs and assert the deterministic
renames, marker stripping, integration removal and leftover scan.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("scaffold", ROOT / "scripts" / "scaffold.py")
assert _spec and _spec.loader
scaffold = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scaffold)

INTEGRATIONS = ("analytics", "admin", "agent", "calendar", "push", "oauth")
SKIP = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".output", ".nitro", ".tanstack", "dist", "build"}


def _text_files(base: Path):
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for name in filenames:
            path = Path(dirpath) / name
            if path.suffix.lower() in {".png", ".jpg", ".ico", ".pyc"}:
                continue
            try:
                yield path, path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue


# ---------------------------------------------------------------- unit tests


def test_parse_simple_yaml_handles_copier_answers():
    text = """# comment
_commit: abc123
_src_path: /tmp/template
app_name: "Acme Tracker"
slug: acme-tracker
prefix: ''
remove:
- agent
- push
git_init: true
"""
    data = scaffold.parse_simple_yaml(text)
    assert data["_commit"] == "abc123"
    assert data["app_name"] == "Acme Tracker"
    assert data["slug"] == "acme-tracker" and data["prefix"] == ""
    assert data["remove"] == ["agent", "push"]
    assert data["git_init"] is True


def test_normalize_prefix_and_remove():
    assert scaffold.normalize_prefix(None, "acme-tracker") == "ACME_TRACKER_"
    assert scaffold.normalize_prefix("acme", "acme-tracker") == "ACME_"
    assert scaffold.normalize_prefix(None, "123-app") == "APP_123_APP_"
    with pytest.raises(scaffold.ScaffoldError):
        scaffold.normalize_prefix("123app", "x")  # must start with a letter
    with pytest.raises(scaffold.ScaffoldError):
        scaffold.normalize_prefix("bad prefix!", "x")

    assert scaffold.normalize_remove("") == set()
    assert scaffold.normalize_remove("oauth") == {"oauth", "calendar"}  # removing OAuth implies Calendar
    assert scaffold.normalize_remove("push, admin") == {"push", "admin"}
    assert scaffold.normalize_remove("all") == set(INTEGRATIONS)
    with pytest.raises(scaffold.ScaffoldError):
        scaffold.normalize_remove("telepathy")


def test_replacements_rename_every_placeholder(tmp_path):
    cfg = {
        "name": "Acme Tracker",
        "slug": "acme-tracker",
        "prefix": "ACME_",
        "package": "acme_tracker",
        "db_name": "acme_tracker",
        "domain": "app.acme.example",
    }
    sample = tmp_path / "sample.txt"
    sample.write_text(
        "\n".join(
            [
                "# agentic-app-starter — Starter",
                "STARTER_APP_URL=https://app.example.com",
                "starter-backend starter-data-20260101 starter-shell-v1 starter-test-push starter-evals",
                "key = 'starter:token'; vid = 'starter:vid'; opt = 'starter:analyticsOptOut'; prefs = 'starter:notifyPrefs'",
                'MONGODB_DB="starter"',
                "MONGODB_DB=starter",
                "starter_unit_test starter_test",
                'logging.getLogger("starter.http")',
                "com.example.starter.web",
                "  - starter_data:/data",
                "volumes:\n  starter_data:\n",
                "agentic-app-starter_starter_data",
                "starter_deploy starter_user_id starter_auth_mode starter_request_id starter_current_repo",
                "healthy starter prose stays",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    changed, total, _breakdown = scaffold.apply_replacements(tmp_path, cfg)
    out = sample.read_text(encoding="utf-8")
    assert changed == 1 and total > 15
    for expected in [
        "# acme-tracker — Acme Tracker",
        "ACME_APP_URL=https://app.acme.example",
        "acme-tracker-backend acme-tracker-data-20260101 acme-tracker-shell-v1 acme-tracker-test-push acme-tracker-evals",
        "key = 'acme-tracker:token'; vid = 'acme-tracker:vid'; opt = 'acme-tracker:analyticsOptOut'; prefs = 'acme-tracker:notifyPrefs'",
        'MONGODB_DB="acme_tracker"',
        "MONGODB_DB=acme_tracker",
        "acme_tracker_unit_test acme_tracker_test",
        'logging.getLogger("acme_tracker.http")',
        "com.example.acme-tracker.web",
        "  - data:/data",
        "volumes:\n  data:\n",
        "acme-tracker_data",
        "acme-tracker_deploy acme_tracker_user_id acme_tracker_auth_mode acme_tracker_request_id acme_tracker_current_repo",
        "healthy starter prose stays",
    ]:
        assert expected in out, expected
    assert "STARTER_" not in out and "app.example.com" not in out and 'logging.getLogger("starter.' not in out


def test_marker_stripping_supports_all_comment_styles():
    text = "\n".join(
        [
            "keep top # scaffold:agent",
            "drop top # scaffold:push",
            "keep double // scaffold:calendar",
            "drop double // scaffold:agent",
            "keep jsx <A /> {/* scaffold:calendar */}",
            "drop jsx <B /> {/* scaffold:agent */}",
            "| keep row | <!-- scaffold:calendar -->",
            "| drop row | <!-- scaffold:agent -->",
            "# scaffold:agent:start",
            "inside agent",
            "# scaffold:calendar:start",
            "inside nested calendar",
            "# scaffold:calendar:end",
            "# scaffold:agent:end",
            "# scaffold:push:start",
            "inside push",
            "# scaffold:push:end",
            "keep always",
            "",
        ]
    )
    out, changed = scaffold.strip_markers(text, {"push"})
    assert changed > 0
    assert "drop top" not in out and "inside push" not in out and "scaffold:" not in out
    assert "keep top" in out and "keep double" in out and "keep jsx" in out and "keep row" in out
    assert "drop double" in out and "drop jsx" in out and "drop row" in out  # agent-tagged lines stay
    assert "inside agent" in out and "inside nested calendar" in out
    # Removing calendar only strips the calendar-tagged lines and nested block; agent/push stay.
    out2, _ = scaffold.strip_markers(text, {"calendar"})
    assert "inside nested calendar" not in out2 and "keep double" not in out2 and "keep row" not in out2
    assert "inside agent" in out2 and "inside push" in out2
    # Removing every integration leaves only untagged lines.
    out3, _ = scaffold.strip_markers(text, set(INTEGRATIONS))
    assert out3.strip().splitlines() == ["keep always"]


def test_markers_are_balanced_in_the_template_repo():
    """Every :start marker must have a matching :end marker (catches half-removed blocks)."""
    problems: list[str] = []
    checked = 0
    for path, text in _text_files(ROOT):
        rel = path.relative_to(ROOT).as_posix()
        if rel in {"scripts/scaffold.py", "package-lock.json"} or rel.startswith("backend/.venv") or rel.endswith(".lock"):
            continue
        if "scaffold:" not in text:
            continue
        stack: list[str] = []
        for lineno, line in enumerate(text.splitlines(), 1):
            m = scaffold.MARKER_ONLY.match(line)
            if not m:
                continue
            name, kind = m.group("int"), m.group("kind")
            checked += 1
            if kind == "start":
                stack.append(name)
            elif kind == "end":
                if not stack or stack[-1] != name:
                    problems.append(f"{rel}:{lineno}: unexpected scaffold:{name}:end (stack={stack})")
                else:
                    stack.pop()
        if stack:
            problems.append(f"{rel}: unclosed markers {stack}")
    assert checked > 40, "expected scaffold markers in the template"
    assert problems == [], "\n".join(problems)


def test_integration_paths_only_reference_existing_files_or_dirs():
    missing = []
    for integration, paths in scaffold.INTEGRATION_PATHS.items():
        for rel in paths:
            if not (ROOT / rel).exists():
                missing.append(f"{integration}: {rel}")
    assert missing == [], missing
    missing = [rel for rel in scaffold.STARTER_ONLY_PATHS if not (ROOT / rel).exists()]
    assert missing == [], missing


# ---------------------------------------------------------------- end-to-end scaffolding in tmp dirs


def _scaffold(dest: Path, *extra: str) -> int:
    return scaffold.main(["--name", "Sample App", "--slug", "sample-app", "--domain", "app.sample.example", "--dest", str(dest), "--quiet", *extra])


def _assert_clean_generated(dest: Path) -> None:
    assert scaffold.find_leftovers(dest) == []
    for path, text in _text_files(dest):
        rel = path.relative_to(dest).as_posix()
        if rel == "scripts/scaffold.py":
            continue  # the kept helper documents the marker syntax and placeholder rules
        for line in text.splitlines():
            is_marker = bool(
                scaffold.MARKER_ONLY.match(line)
                or scaffold.TRAILING_HASH.match(line)
                or scaffold.TRAILING_JSX.match(line)
                or scaffold.TRAILING_HTML.match(line)
            )
            assert not is_marker, f"leftover scaffold marker line in {rel}: {line[:100]}"
        assert "STARTER_" not in text, f"leftover STARTER_ in {rel}"
        assert "agentic-app-starter" not in text, f"leftover starter name in {rel}"
        assert "app.example.com" not in text, f"leftover domain placeholder in {rel}"


def test_full_scaffold_keeps_everything_and_renames(tmp_path):
    dest = tmp_path / "full"
    assert _scaffold(dest) == 0
    _assert_clean_generated(dest)

    # Starter-only tooling is gone; scaffold.py stays for `copier update` and answers file is absent here.
    for gone in ("SKILL.md", "skills", "copier.yml", "scripts/scaffold.sh", "scripts/tests", ".starter-template", "{{ _copier_conf.answers_file }}.jinja"):
        assert not (dest / gone).exists(), gone
    assert (dest / "scripts/scaffold.py").is_file()
    assert (dest / "agent-engine/agents/app-agent/src/agent_app/main.py").is_file()
    assert (dest / "evals/cases.json").is_file()

    readme = (dest / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# sample-app")
    assert "Scaffolding a new app" not in readme and "copier.yml" not in readme

    backend_env = (dest / "backend/.env.example").read_text(encoding="utf-8")
    assert "SAMPLE_APP_GOOGLE_CLIENT_ID" in backend_env and "SAMPLE_APP_AGENT_ENGINE_PROJECT_ID" in backend_env
    assert "SAMPLE_APP_ADMIN_EMAILS=you@example.com" in backend_env
    assert "STARTER_" not in backend_env

    config = (dest / "backend/app/config.py").read_text(encoding="utf-8")
    assert 'APP_NAME = "sample-app"' in config and 'os.environ.get("MONGODB_DB", "sample_app")' in config
    compose = (dest / "compose.yaml").read_text(encoding="utf-8")
    assert "name: sample-app" in compose and "- data:/data" in compose and "volumes:\n  data:" in compose
    backup = (dest / "scripts/backup-data.sh").read_text(encoding="utf-8")
    assert "sample-app_data" in backup and "sample-app-mongo-$STAMP" in backup
    e2e = (dest / "e2e/smoke.mjs").read_text(encoding="utf-8")
    assert "https://app.sample.example" in e2e and "SAMPLE_APP_URL=" in e2e and "SAMPLE_APP_E2E_API_URL" not in e2e
    check = (dest / "scripts/check.sh").read_text(encoding="utf-8")
    assert '"service":"sample-app"' in check and "SAMPLE_APP_E2E_API_URL" in check and "SAMPLE_APP_URL=" in check and "evals/test_runner.py" in check
    seo = (dest / "frontend/src/lib/seo.ts").read_text(encoding="utf-8")
    assert "https://app.sample.example" in seo
    assert "STARTER_" not in (dest / "frontend/vite.config.ts").read_text(encoding="utf-8")
    assert "SAMPLE_APP_API" in (dest / "frontend/vite.config.ts").read_text(encoding="utf-8")
    token = (dest / "frontend/src/lib/token.ts").read_text(encoding="utf-8")
    assert "'sample-app:token'" in token
    agent_yaml = (dest / "agent-engine/agents/app-agent/agent.yaml").read_text(encoding="utf-8")
    assert "entrypoint: agent_app.main:app" in agent_yaml and "fqdn: app.sample.example" in agent_yaml
    assert "SAMPLE_APP_" in (dest / "agent-engine/README.md").read_text(encoding="utf-8")


def test_scaffold_remove_all_deletes_integrations_cleanly(tmp_path):
    dest = tmp_path / "core"
    assert _scaffold(dest, "--remove", "all") == 0
    _assert_clean_generated(dest)

    for gone in (
        "backend/app/services/analytics.py",
        "backend/app/routers/analytics.py",
        "backend/app/services/admin.py",
        "backend/app/admin_access.py",
        "backend/app/services/agent",
        "backend/app/routers/agent.py",
        "agent-engine",
        "evals",
        ".github/workflows/evals.yml",
        "backend/app/services/google_calendar.py",
        "backend/app/services/crypto.py",
        "backend/app/services/reminders.py",
        "backend/app/services/oauth.py",
        "backend/app/routers/calendar.py",
        "backend/app/routers/push.py",
        "backend/scripts/generate-vapid-keys.py",
        "frontend/src/lib/analytics.ts",
        "frontend/src/lib/push.ts",
        "frontend/src/lib/notifications.ts",
        "frontend/src/components/AgentPanel.tsx",
        "frontend/src/components/GoogleCalendarSettings.tsx",
        "frontend/src/components/PushSettings.tsx",
        "frontend/src/components/OAuthButtons.tsx",
        "frontend/src/routes/admin.tsx",
        "scripts/analytics-report.sh",
        "backend/tests/test_agent.py",
        "backend/tests/test_admin.py",
        "backend/tests/test_analytics.py",
        "backend/tests/test_calendar.py",
        "backend/tests/test_push.py",
        "backend/tests/test_oauth.py",
    ):
        assert not (dest / gone).exists(), gone

    for kept in (
        "backend/app/routers/items.py",
        "backend/app/services/items.py",
        "backend/app/services/auth.py",
        "backend/tests/test_items.py",
        "frontend/src/routes/settings.tsx",
        "frontend/src/lib/query.ts",
        "frontend/src/lib/query.test.ts",
        "frontend/src/lib/token.ts",
        "e2e/smoke.mjs",
        "scripts/check.sh",
    ):
        assert (dest / kept).exists(), kept

    main = (dest / "backend/app/main.py").read_text(encoding="utf-8")
    for token in ("analytics", "agent_router", "reminders", "oauth_service", "calendar_router", "push.router", "admin.router"):
        assert token not in main, token
    deps = (dest / "backend/app/dependencies.py").read_text(encoding="utf-8")
    for token in ("AdminUseCases", "AnalyticsUseCases", "OAuthUseCases", "AgentUseCases", "require_admin", "is_admin_email"):
        assert token not in deps, token
    db = (dest / "backend/app/db.py").read_text(encoding="utf-8")
    for token in ("analytics_events", "agent_tool_calls", "calendar_accounts", "push_subscriptions", "oauth_states", "notification_prefs"):
        assert token not in db, token
    settings = (dest / "frontend/src/routes/settings.tsx").read_text(encoding="utf-8")
    for token in ("PushSettings", "GoogleCalendarSettings", "analyticsOn", "analytics-settings", "track("):
        assert token not in settings, token
    dashboard = (dest / "frontend/src/components/Dashboard.tsx").read_text(encoding="utf-8")
    assert "AgentPanel" not in dashboard and "track(" not in dashboard
    login = (dest / "frontend/src/routes/login.tsx").read_text(encoding="utf-8")
    assert "OAuthButtons" not in login and "OAUTH_ERRORS" not in login and "track(" not in login and "oauth_token" not in login
    check = (dest / "scripts/check.sh").read_text(encoding="utf-8")
    assert "evals/test_runner.py" not in check and "agent-engine" not in check
    ci = (dest / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "evals/test_runner.py" not in ci and "E2E_ADMIN_EMAIL" not in ci and "/api/analytics/events" not in ci and "analytics-report.sh" not in ci and "scripts/tests" not in ci
    uptime = (dest / ".github/workflows/uptime.yml").read_text(encoding="utf-8")
    assert "/api/admin" not in uptime and "/admin" not in uptime.split("landing=")[0]
    env = (dest / "backend/.env.example").read_text(encoding="utf-8")
    for token in ("SAMPLE_APP_AGENT_ENGINE", "SAMPLE_APP_VAPID", "SAMPLE_APP_ANALYTICS", "SAMPLE_APP_GOOGLE", "SAMPLE_APP_APPLE", "SAMPLE_APP_OAUTH_DEV", "SAMPLE_APP_ADMIN_EMAILS", "SAMPLE_APP_TOKEN_KEY"):
        assert token not in env, token
    reqs = (dest / "backend/requirements.txt").read_text(encoding="utf-8")
    assert "pywebpush" not in reqs and "agent-engine-sdk-memory" not in reqs
    privacy = (dest / "frontend/src/routes/privacy.tsx").read_text(encoding="utf-8")
    assert "analytics" not in privacy.lower()
    admin_refs = (dest / "frontend/src/routes/privacy.tsx").read_text(encoding="utf-8")
    assert "/admin" not in admin_refs


def test_scaffold_partial_removal_keeps_dependents_consistent(tmp_path):
    dest = tmp_path / "partial"
    assert _scaffold(dest, "--remove", "agent,calendar") == 0
    _assert_clean_generated(dest)
    assert (dest / "backend/app/services/analytics.py").is_file() and (dest / "backend/app/services/admin.py").is_file()
    assert not (dest / "agent-engine").exists() and not (dest / "evals").exists()
    assert not (dest / "backend/app/services/google_calendar.py").exists()
    # OAuth stays and must not reference the calendar flow or calendar module.
    oauth = (dest / "backend/app/services/oauth.py").read_text(encoding="utf-8")
    assert "calendar" not in oauth.lower().replace("google calendar", "")  # only prose mentions may remain
    auth_router = (dest / "backend/app/routers/auth.py").read_text(encoding="utf-8")
    assert "calendar" not in auth_router.lower()
    admin_page = (dest / "frontend/src/routes/admin.tsx").read_text(encoding="utf-8")
    assert "admin-tool-calls" not in admin_page and "AdminToolCall" not in admin_page
    assert "admin-analytics" in admin_page
    push = (dest / "frontend/src/components/PushSettings.tsx").read_text(encoding="utf-8")
    assert "agentStatus" not in push and "Atlas Agent Engine" not in push
    admin_tests = (dest / "backend/tests/test_admin.py").read_text(encoding="utf-8")
    assert "tool_calls" not in admin_tests and "analytics" in admin_tests
    e2e = (dest / "e2e/smoke.mjs").read_text(encoding="utf-8")
    assert "admin console" in e2e and "OAuth (dev mode" in e2e and "agent panel" not in e2e and "calendar-settings" not in e2e


def test_scaffold_oauth_removal_implies_calendar(tmp_path):
    dest = tmp_path / "no-oauth"
    assert _scaffold(dest, "--remove", "oauth") == 0
    _assert_clean_generated(dest)
    assert not (dest / "backend/app/services/oauth.py").exists()
    assert not (dest / "backend/app/services/google_calendar.py").exists()
    assert not (dest / "frontend/src/components/OAuthButtons.tsx").exists()
    main = (dest / "backend/app/main.py").read_text(encoding="utf-8")
    assert "oauth_service" not in main
    snapshot_test = (dest / "backend/tests/test_agent.py").read_text(encoding="utf-8")
    assert 'snap["calendar"]' not in snapshot_test
    assert (dest / "backend/tests/test_agent.py").is_file() and (dest / "agent-engine").is_dir()


def test_in_place_refuses_starter_repo_but_is_idempotent_in_a_copy(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    assert scaffold.main(["--in-place", "--name", "Nope", "--slug", "nope", "--quiet"]) == 2

    dest = tmp_path / "copy"
    assert _scaffold(dest) == 0
    # Simulate Copier's answers file and re-run the in-place task (as `copier update` does).
    (dest / ".copier-answers.yml").write_text(
        "app_name: Sample App\nslug: sample-app\ndomain: app.sample.example\npackage: ''\nprefix: ''\nremove: ''\n",
        encoding="utf-8",
    )
    before = {p.relative_to(dest).as_posix(): p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    monkeypatch.chdir(dest)
    assert scaffold.main(["--in-place", "--from-answers", "--quiet"]) == 0
    after = {p.relative_to(dest).as_posix(): p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    assert set(before) == set(after), set(before) ^ set(after)
    assert before == after, "re-running the scaffold task on an already generated app must be a no-op"
    assert scaffold.find_leftovers(dest) == []
