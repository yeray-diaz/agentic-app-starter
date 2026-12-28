#!/usr/bin/env python3
"""Scan repository text files for secrets and source-app identifiers.

Exit code 0 = clean, 1 = findings. Prints file:line and a masked preview (never the full value).
Run directly or via ./scripts/verify-no-secrets.sh (also part of ./scripts/check.sh and CI).
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".output", ".nitro", ".tanstack", ".agentengine", "data", "reports", "dist", "test-results"}
SKIP_FILES = {".DS_Store", "package-lock.json", "verify-no-secrets.py", ".copier-answers.yml"}
ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org", "users.noreply.github.com", "github.com"}
# Source-app identifiers that must never leak into the starter.
DENY_LITERALS = [
    "life-line",
    "life_line",
    "LIFE_LINE_",
    "lifeline_data",
    "life_os",
    "diazrodriguezyeray",
    "yeray-diaz.com",
    "63b18ea57fea3325043225d3",
    "144.126.226.64",
]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
SECRET_PATTERNS = [
    ("openrouter-key", re.compile(r"sk-or-v1-[A-Za-z0-9]{16,}")),
    ("api-key", re.compile(r"\bsk-[A-Za-z0-9]{32,}")),
    ("agent-engine-secret", re.compile(r"ae_sa_sk_[A-Za-z0-9]{8,}")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{20,}")),
    ("github-pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google-oauth-secret", re.compile(r"GOCSPX-(?!placeholder)[A-Za-z0-9_-]{12,}")),
    ("mongo-uri-with-password", re.compile(r"mongodb(?:\+srv)?://[^/\s:@]+:(?!PASSWORD|<)[^@\s<]{6,}@")),
    ("private-key-block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----(?!\\n\.\.\.)[A-Za-z0-9+/=\n]{40,}")),
    ("vapid-private", re.compile(r"STARTER_VAPID_PRIVATE_KEY=(?!<|placeholder)[A-Za-z0-9_-]{40,}")),
    ("slack-token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{20,}")),
]


def _mask(value: str) -> str:
    value = value.strip()
    return value[:6] + "…" if len(value) > 8 else "…"


def _iter_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name in SKIP_FILES:
                continue
            path = Path(dirpath) / name
            if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2", ".mp4", ".webm", ".pdf", ".gz", ".zip"}:
                continue
            yield path


def scan() -> list[str]:
    findings: list[str] = []
    for path in _iter_files():
        rel = path.relative_to(ROOT)
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            where = f"{rel}:{lineno}"
            for literal in DENY_LITERALS:
                if literal in line:
                    findings.append(f"{where}: source-app identifier {literal!r}")
            for match in EMAIL_RE.finditer(line):
                domain = match.group(1).lower()
                if domain not in ALLOWED_EMAIL_DOMAINS:
                    findings.append(f"{where}: non-placeholder email {_mask(match.group(0))}")
            for name, pattern in SECRET_PATTERNS:
                match = pattern.search(line)
                if match and "placeholder" not in line.lower() and "<" not in match.group(0):
                    findings.append(f"{where}: possible {name} ({_mask(match.group(0))})")
    return findings


def main() -> int:
    findings = scan()
    if findings:
        print("Secret/identifier scan failed:", file=sys.stderr)
        for f in findings[:80]:
            print("  " + f, file=sys.stderr)
        if len(findings) > 80:
            print(f"  … and {len(findings) - 80} more", file=sys.stderr)
        return 1
    print("  ✓ no secrets or source-app identifiers found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
