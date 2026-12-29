#!/usr/bin/env python3
"""Turn agentic-app-starter into a new, renamed, production-ready app.

Two ways to use it:

  # Standalone: copy this starter to a new directory and transform the copy
  ./scripts/scaffold.sh --name "Acme Tracker" --slug acme-tracker --dest ../acme-tracker \
      [--prefix ACME_] [--package acme_tracker] [--db-name acme_tracker] \
      [--domain app.acme.example] [--remove calendar,push,agent,admin,analytics,oauth] \
      [--git-init] [--git-name "Your Name"] [--git-email "you@users.noreply.github.com"]

  # In place (used by the Copier template task; reads .copier-answers.yml in the current directory)
  python3 scripts/scaffold.py --in-place --from-answers

What it does (deterministic, stdlib only, idempotent):
  1. Deletes starter-only files (SKILL.md, skills/, copier.yml, ...).
  2. Strips scaffold markers: lines/blocks/comments tagged with an integration that is removed, and
     always strips the markers themselves so the generated app contains no scaffold noise.
  3. Renames module/package/brand/env/volume/db/localStorage/domain placeholders everywhere.
  4. Optionally deletes the files owned by removed integrations and initialises git.

Marker syntax (comments are stripped from generated apps):
  Python/YAML/sh/env/TS:  # scaffold:<integration>            (drops this line)
                          // scaffold:<integration>           (drops this line)
                          # scaffold:<integration>:start      ... # scaffold:<integration>:end
  JSX/TSX:                {/* scaffold:<integration> */}      (drops this line)
                          {/* scaffold:<integration>:start */} ... {/* scaffold:<integration>:end */}
  Markdown/HTML:          <!-- scaffold:<integration>:start --> ... <!-- scaffold:<integration>:end -->
  A trailing marker is allowed: `<code>  # scaffold:<integration>` keeps the code when the
  integration is kept and drops the whole line when it is removed.
  Integrations: analytics, admin, agent, calendar, push, oauth (+ `starter`, always removed).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

INTEGRATIONS = ("analytics", "admin", "agent", "calendar", "push", "oauth")
# Removing OAuth also removes the Google Calendar connection, which reuses the Google OAuth client.
IMPLIES = {"oauth": ("calendar",)}
STARTER_ONLY = "starter"  # pseudo-integration: always removed in generated apps

# Files/directories that belong to removed integrations.
INTEGRATION_PATHS = {
    "analytics": [
        "backend/app/services/analytics.py",
        "backend/app/routers/analytics.py",
        "backend/tests/test_analytics.py",
        "frontend/src/lib/analytics.ts",
        "frontend/src/lib/analytics.test.ts",
        "scripts/analytics-report.sh",
    ],
    "admin": [
        "backend/app/services/admin.py",
        "backend/app/routers/admin.py",
        "backend/app/admin_access.py",
        "backend/tests/test_admin.py",
        "frontend/src/routes/admin.tsx",
    ],
    "agent": [
        "backend/app/services/agent",
        "backend/app/services/workflows.py",
        "backend/app/routers/agent.py",
        "backend/app/routers/workflows.py",
        "backend/tests/test_agent.py",
        "backend/tests/test_workflows.py",
        "agent-engine",
        "evals",
        ".github/workflows/evals.yml",
        "frontend/src/components/AgentPanel.tsx",
        "frontend/src/components/ProposalCards.tsx",
        "frontend/src/components/ProposalCards.test.tsx",
    ],
    "calendar": [
        "backend/app/services/google_calendar.py",
        "backend/app/routers/calendar.py",
        "backend/app/services/crypto.py",
        "backend/tests/test_calendar.py",
        "frontend/src/components/GoogleCalendarSettings.tsx",
        "frontend/src/components/GoogleCalendarSettings.test.tsx",
    ],
    "push": [
        "backend/app/services/reminders.py",
        "backend/app/routers/push.py",
        "backend/tests/test_push.py",
        "backend/scripts/generate-vapid-keys.py",
        "frontend/src/components/PushSettings.tsx",
        "frontend/src/components/PushSettings.test.tsx",
        "frontend/src/lib/push.ts",
        "frontend/src/lib/push.test.ts",
        "frontend/src/lib/notifications.ts",
    ],
    "oauth": [
        "backend/app/services/oauth.py",
        "backend/tests/test_oauth.py",
        "frontend/src/components/OAuthButtons.tsx",
        "frontend/src/components/OAuthButtons.test.tsx",
    ],
}

# Starter-tooling files that are never part of a generated app (scaffold.py itself is kept so the
# Copier update task can run again).
STARTER_ONLY_PATHS = [
    "SKILL.md",
    "skills",
    "copier.yml",
    "scripts/scaffold.sh",
    "scripts/tests",
    ".starter-template",
]

COPY_IGNORE = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".output",
    ".nitro",
    ".tanstack",
    ".vinxi",
    "data",
    "reports",
    "dist",
    "build",
    ".agentengine",
    ".agentic",
    "test-results",
    "playwright-report",
    ".DS_Store",
    ".copier-answers.yml",
    ".env",
    ".backup-env",
    "secrets",
    "{{ _copier_conf.answers_file }}.jinja",
    ".starter-template",
}
SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".output",
    ".nitro",
    ".tanstack",
    "dist",
    "build",
    "data",
    "reports",
    ".agentengine",
    "test-results",
}
SKIP_SUFFIXES = {".pyc", ".pyo", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2", ".mp4", ".webm", ".zip", ".gz", ".pdf", ".lock"}
# Files never touched by marker stripping / text replacement.
PROTECTED = {"scripts/scaffold.py", ".copier-answers.yml", "LICENSE"}

MARKER_ONLY = re.compile(
    r"^\s*(?:#|//|/\*|<!--|\{/\*)\s*scaffold:(?P<int>[a-z]+)(?::(?P<kind>start|end))?\s*(?:\*/|-->|\}\})?\s*\}?\s*$"
)
TRAILING_HASH = re.compile(r"^(?P<code>.*\S)\s*(?:#|//)\s*scaffold:(?P<int>[a-z]+)\s*$")
TRAILING_JSX = re.compile(r"^(?P<code>.*\S)\s*\{/\*\s*scaffold:(?P<int>[a-z]+)\s*\*/\}\s*$")
TRAILING_HTML = re.compile(r"^(?P<code>.*\S)\s*<!--\s*scaffold:(?P<int>[a-z]+)\s*-->\s*$")

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PACKAGE_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
PREFIX_RE = re.compile(r"^[A-Z][A-Z0-9_]*_$")
DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")


class ScaffoldError(RuntimeError):
    pass


# ---------------------------------------------------------------- options


def default_prefix(slug: str) -> str:
    raw = re.sub(r"[^A-Za-z0-9]+", "_", slug).strip("_").upper()
    if not raw or not raw[0].isalpha():
        raw = "APP_" + raw
    return raw + "_"


def normalize_prefix(value: str | None, slug: str) -> str:
    prefix = (value or default_prefix(slug)).strip().upper().replace("-", "_")
    if not prefix.endswith("_"):
        prefix += "_"
    if not PREFIX_RE.match(prefix):
        raise ScaffoldError(f"Invalid env prefix {prefix!r}: use letters, digits and underscores, starting with a letter (e.g. ACME_).")
    return prefix


def normalize_remove(values) -> set[str]:
    if isinstance(values, str):
        items = [v.strip().lower() for v in values.split(",") if v.strip()]
    else:
        items = [str(v).strip().lower() for v in (values or []) if str(v).strip()]
    removed: set[str] = set()
    for item in items:
        if item == "all":
            removed.update(INTEGRATIONS)
        elif item in INTEGRATIONS:
            removed.add(item)
        else:
            raise ScaffoldError(f"Unknown integration {item!r}. Choose from: {', '.join(INTEGRATIONS)} (or 'all').")
    changed = True
    while changed:
        changed = False
        for it in list(removed):
            for implied in IMPLIES.get(it, ()):
                if implied not in removed:
                    removed.add(implied)
                    changed = True
    return removed


def parse_simple_yaml(text: str) -> dict:
    """Parse the flat key/value + string-list YAML subset that Copier writes to .copier-answers.yml."""
    data: dict = {}
    current_key: str | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.lstrip().startswith("- ") and current_key and isinstance(data.get(current_key), list):
            # Copier's to_nice_yaml writes sequence items at column 0; accept any indentation.
            data[current_key].append(_unquote(line.strip()[2:]))
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        current_key = key
        if value == "":
            data[key] = []
        elif value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            data[key] = [_unquote(v.strip()) for v in inner.split(",") if v.strip()] if inner else []
        elif value.lower() in ("true", "false"):
            data[key] = value.lower() == "true"
        else:
            data[key] = _unquote(value)
    return data


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        if value[0] == '"':
            try:
                return json.loads(value)
            except ValueError:
                return value[1:-1]
        return value[1:-1].replace("''", "'")
    return value


# ---------------------------------------------------------------- file helpers


def _iter_files(dest: Path):
    for dirpath, dirnames, filenames in os.walk(dest):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            rel = path.relative_to(dest).as_posix()
            if rel in PROTECTED:
                continue
            if path.suffix.lower() in SKIP_SUFFIXES and name != "package-lock.json":
                continue
            yield path, rel


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def _remove_path(path: Path) -> bool:
    if path.is_symlink() or path.is_file():
        path.unlink()
        return True
    if path.is_dir():
        shutil.rmtree(path)
        return True
    return False


def strip_markers(text: str, removed: set[str]) -> tuple[str, int]:
    """Remove scaffold marker lines; drop lines/blocks tagged with a removed integration."""
    out: list[str] = []
    stack: list[str] = []
    changed = 0

    def active_removed() -> bool:
        return any(i in removed for i in stack)

    for line in text.splitlines():
        single = MARKER_ONLY.match(line)
        if single:
            changed += 1
            name, kind = single.group("int"), single.group("kind")
            if kind == "start":
                stack.append(name)
            elif kind == "end":
                if name in stack:
                    for idx in range(len(stack) - 1, -1, -1):
                        if stack[idx] == name:
                            del stack[idx]
                            break
                else:
                    print(f"  warning: unmatched scaffold:{name}:end marker", file=sys.stderr)
            elif name not in removed and not active_removed():
                print("  warning: single-line marker can only drop its own line; use :start/:end blocks for code", file=sys.stderr)
            continue
        if active_removed():
            continue
        trailing = TRAILING_HASH.match(line) or TRAILING_JSX.match(line) or TRAILING_HTML.match(line)
        if trailing:
            changed += 1
            if trailing.group("int") in removed:
                continue
            line = trailing.group("code").rstrip()
        out.append(line)
    if stack:
        print(f"  warning: unclosed scaffold marker(s): {', '.join(stack)}", file=sys.stderr)
    result = "\n".join(out)
    if text.endswith("\n") or not text:
        result += "\n"
    return result, changed


def build_rules(cfg: dict) -> tuple[list[tuple[str, str]], list[tuple[re.Pattern, str]]]:
    slug, name, prefix, package, db_name, domain = cfg["slug"], cfg["name"], cfg["prefix"], cfg["package"], cfg["db_name"], cfg["domain"]
    literals: list[tuple[str, str]] = [
        # brand / slug / prefix (the agent workspace uses generic names: agents/app-agent, agent_app)
        ("agentic-app-starter", slug),
        ("Starter", name),
        ("STARTER_", prefix),
        # compose volume + backup volume name (+ "<project>_starter_data" -> "<project>_data")
        ("starter_data:/data", "data:/data"),
        ("\n  starter_data:\n", "\n  data:\n"),
        ("_starter_data", "_data"),
        # generic hyphenated tokens: starter-backend, starter-evals, starter-shell-v1, starter-test-push, ...
        ("starter-", f"{slug}-"),
        # ssh key + context vars + db names + browser storage keys
        ("starter_deploy", f"{slug}_deploy"),
        ("starter_user_id", f"{package}_user_id"),
        ("starter_auth_mode", f"{package}_auth_mode"),
        ("starter_request_id", f"{package}_request_id"),
        ("starter_current_repo", f"{package}_current_repo"),
        ('"starter"', f'"{db_name}"'),
        ("starter_unit_test", f"{db_name}_unit_test"),
        ("starter_test", f"{db_name}_test"),
        ("MONGODB_DB=starter", f"MONGODB_DB={db_name}"),
        ("starter:token", f"{slug}:token"),
        ("starter:vid", f"{slug}:vid"),
        ("starter:analyticsOptOut", f"{slug}:analyticsOptOut"),
        ("starter:notifyPrefs", f"{slug}:notifyPrefs"),
        # domains / placeholders
        ("app.example.com", domain),
        ("com.example.starter.web", f"com.example.{slug}.web"),
    ]
    regexes: list[tuple[re.Pattern, str]] = [
        # logger names: logging.getLogger("starter.auth") -> "<package>.auth"
        (re.compile(r"\bstarter\.(auth|events|migrations|http|agent|reminders|gcal|oauth)\b"), rf"{package}.\1"),
    ]
    return literals, regexes


def apply_replacements(dest: Path, cfg: dict) -> tuple[int, int, dict[str, int]]:
    literals, regexes = build_rules(cfg)
    counts = {old: 0 for old, _ in literals}
    regex_counts = {pat.pattern: 0 for pat, _ in regexes}
    changed_files = 0
    for path, _rel in _iter_files(dest):
        text = _read_text(path)
        if text is None:
            continue
        original = text
        for old, new in literals:
            if old in text:
                counts[old] += text.count(old)
                text = text.replace(old, new)
        for pat, repl in regexes:
            text, n = pat.subn(repl, text)
            regex_counts[pat.pattern] += n
        if text != original:
            path.write_text(text, encoding="utf-8")
            changed_files += 1
    total = sum(counts.values()) + sum(regex_counts.values())
    return changed_files, total, {"literals": {k: v for k, v in counts.items() if v}, "regex": {k: v for k, v in regex_counts.items() if v}}


LEFTOVER_PATTERNS = [
    ("STARTER_", re.compile(r"STARTER_")),
    ("agentic-app-starter", re.compile(r"agentic-app-starter")),
    ("starter_data", re.compile(r"starter_data")),
    ("Starter", re.compile(r"\bStarter\b")),
    ("scaffold marker", re.compile(r"scaffold:(?:analytics|admin|agent|calendar|push|oauth)\b")),
]


def find_leftovers(dest: Path) -> list[str]:
    findings: list[str] = []
    for path, rel in _iter_files(dest):
        text = _read_text(path)
        if text is None:
            continue
        for label, pat in LEFTOVER_PATTERNS:
            n = len(pat.findall(text))
            if n:
                findings.append(f"{rel}: {n}x {label}")
    return findings


# ---------------------------------------------------------------- main transformation


def transform(dest: Path, cfg: dict, quiet: bool = False) -> dict:
    dest = dest.resolve()
    removed: set[str] = set(cfg["removed"]) | {STARTER_ONLY}
    deleted: list[str] = []

    # 1) delete starter-only files and files owned by removed integrations
    for rel in STARTER_ONLY_PATHS:
        if _remove_path(dest / rel):
            deleted.append(rel)
    for integration in sorted(cfg["removed"]):
        for rel in INTEGRATION_PATHS.get(integration, []):
            if _remove_path(dest / rel):
                deleted.append(rel)

    # 2) strip scaffold markers (all markers disappear from the generated app)
    marker_files = 0
    for path, _rel in _iter_files(dest):
        text = _read_text(path)
        if text is None or "scaffold:" not in text:
            continue
        new_text, changed = strip_markers(text, removed)
        if changed or new_text != text:
            path.write_text(new_text, encoding="utf-8")
            marker_files += 1

    # 3) text replacements (no file or directory renames: Copier updates rely on stable paths)
    changed_files, replacements, breakdown = apply_replacements(dest, cfg)

    # 4) optional git init
    if cfg.get("git_init") and not (dest / ".git").exists():
        subprocess.run(["git", "init", "-b", "main", "-q"], cwd=dest, check=True)
        if cfg.get("git_name"):
            subprocess.run(["git", "config", "user.name", cfg["git_name"]], cwd=dest, check=True)
        if cfg.get("git_email"):
            subprocess.run(["git", "config", "user.email", cfg["git_email"]], cwd=dest, check=True)

    leftovers = find_leftovers(dest)
    summary = {
        "dest": str(dest),
        "name": cfg["name"],
        "slug": cfg["slug"],
        "prefix": cfg["prefix"],
        "package": cfg["package"],
        "db_name": cfg["db_name"],
        "domain": cfg["domain"],
        "removed": sorted(cfg["removed"]),
        "deleted": deleted,
        "marker_files": marker_files,
        "changed_files": changed_files,
        "replacements": replacements,
        "breakdown": breakdown,
        "leftovers": leftovers,
    }
    if not quiet:
        print(f"Scaffolded {cfg['name']} ({cfg['slug']}) in {dest}")
        print(f"  env prefix : {cfg['prefix']}    package: {cfg['package']}    db: {cfg['db_name']}    domain: {cfg['domain']}")
        print(f"  removed    : {', '.join(sorted(cfg['removed'])) or '(nothing)'}")
        print(f"  files      : {len(deleted)} deleted, {marker_files} marker-processed, {changed_files} renamed ({replacements} replacements)")
        if leftovers:
            print("  leftovers  : review these occurrences of starter placeholders:")
            for item in leftovers[:30]:
                print(f"    - {item}")
        else:
            print("  leftovers  : none")
        print("Next steps: review git diff, run ./scripts/check.sh, then fill in .env and docs/README for your product.")
    return summary


def copy_starter(src: Path, dest: Path) -> None:
    if dest.exists():
        if any(dest.iterdir()):
            raise ScaffoldError(f"Destination {dest} already exists and is not empty. Choose a new directory.")
    else:
        dest.mkdir(parents=True)

    def ignore(_dir: str, names: list[str]) -> set[str]:
        ignored = {n for n in names if n in COPY_IGNORE or n.endswith(".pyc")}
        return ignored

    for item in src.iterdir():
        if item.name in COPY_IGNORE or item.name.endswith(".pyc"):
            continue
        target = dest / item.name
        if item.is_dir():
            shutil.copytree(item, target, ignore=ignore, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)


def build_config(args) -> dict:
    if args.from_answers:
        answers_path = Path(args.answers).resolve() if args.answers else (Path.cwd() / ".copier-answers.yml")
        if not answers_path.is_file():
            raise ScaffoldError(f"--from-answers: {answers_path} not found")
        data = parse_simple_yaml(answers_path.read_text(encoding="utf-8"))
    else:
        data = {}

    def pick(attr: str, key: str, default=None):
        value = getattr(args, attr, None)
        if value not in (None, ""):
            return value
        value = data.get(key)
        if value not in (None, ""):
            return value
        return default

    name = str(pick("name", "app_name", "") or "").strip()
    slug = str(pick("slug", "slug", "") or "").strip().lower()
    if not name:
        raise ScaffoldError("--name is required (display name, e.g. \"Acme Tracker\")")
    if not slug:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not SLUG_RE.match(slug):
        raise ScaffoldError(f"Invalid slug {slug!r}: use lowercase letters, digits and hyphens (e.g. acme-tracker).")
    prefix = normalize_prefix(pick("prefix", "prefix", None), slug)
    package = str(pick("package", "package", slug.replace("-", "_"))).strip()
    if not PACKAGE_RE.match(package):
        raise ScaffoldError(f"Invalid package name {package!r}: use lowercase letters, digits and underscores.")
    db_name = str(pick("db_name", "db_name", package[:38])).strip()
    if not re.match(r"^[A-Za-z0-9_-]+$", db_name):
        raise ScaffoldError(f"Invalid db name {db_name!r}: use letters, digits, underscores (MongoDB database name).")
    domain = str(pick("domain", "domain", f"app.{slug}.example")).strip().lower()
    domain = re.sub(r"^https?://", "", domain).strip("/")
    if not DOMAIN_RE.match(domain):
        raise ScaffoldError(f"Invalid domain {domain!r}: use a bare hostname like app.acme.example.")
    remove_raw = getattr(args, "remove", None)
    if remove_raw in (None, ""):
        remove_raw = data.get("remove", [])
    removed = normalize_remove(remove_raw)
    git_init = bool(getattr(args, "git_init", False) or data.get("git_init", False))
    return {
        "name": name,
        "slug": slug,
        "prefix": prefix,
        "package": package,
        "db_name": db_name,
        "domain": domain,
        "removed": removed,
        "git_init": git_init,
        "git_name": getattr(args, "git_name", "") or "",
        "git_email": getattr(args, "git_email", "") or "",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scaffold a new app from agentic-app-starter (or transform the current copy in place).")
    parser.add_argument("--name", help="Display name, e.g. \"Acme Tracker\"")
    parser.add_argument("--slug", help="Lowercase slug used for packages/volumes/images, e.g. acme-tracker (default: derived from --name)")
    parser.add_argument("--prefix", help="Env var prefix, e.g. ACME_ (default: derived from --slug)")
    parser.add_argument("--package", help="Python module/package name, e.g. acme_tracker (default: slug with underscores)")
    parser.add_argument("--db-name", dest="db_name", help="MongoDB database name (default: package)")
    parser.add_argument("--domain", help="App hostname, e.g. app.acme.example (default: app.<slug>.example)")
    parser.add_argument("--remove", default=None, help="Comma-separated integrations to remove: calendar,push,agent,admin,analytics,oauth (or 'all')")
    parser.add_argument("--dest", help="Destination directory for the new app (must not exist or be empty). Omit with --in-place.")
    parser.add_argument("--in-place", action="store_true", help="Transform the current directory in place (used by the Copier task).")
    parser.add_argument("--from-answers", action="store_true", help="Read answers from .copier-answers.yml (implies --in-place).")
    parser.add_argument("--answers", help="Path to .copier-answers.yml (default: ./.copier-answers.yml)")
    parser.add_argument("--git-init", action="store_true", help="Run `git init -b main` in the destination")
    parser.add_argument("--git-name", default="", help="Local git user.name to set when initialising git")
    parser.add_argument("--git-email", default="", help="Local git user.email (e.g. a GitHub noreply address) when initialising git")
    parser.add_argument("--json", action="store_true", help="Print the result summary as JSON")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    try:
        cfg = build_config(args)
        if args.from_answers:
            args.in_place = True
        if args.in_place and args.dest:
            raise ScaffoldError("Use either --dest or --in-place, not both.")
        if args.in_place:
            dest = Path.cwd()
            # Refuse to transform the starter template repository itself (marked by .starter-template;
            # the marker is excluded from generated apps, so --in-place works in them).
            if (dest / ".starter-template").exists():
                raise ScaffoldError("Refusing to run --in-place on the starter repository itself. Use --dest for standalone scaffolding (or copy the repo with `cp -R` and run --in-place in the copy).")
            summary = transform(dest, cfg, quiet=args.quiet or args.json)
        else:
            if not args.dest:
                raise ScaffoldError("--dest is required unless --in-place/--from-answers is used.")
            dest = Path(args.dest).expanduser().resolve()
            if dest == ROOT or ROOT in dest.parents:
                raise ScaffoldError("Destination must be outside the starter repository directory.")
            copy_starter(ROOT, dest)
            summary = transform(dest, cfg, quiet=args.quiet or args.json)
    except ScaffoldError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary, indent=2))
    return 1 if summary["leftovers"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
