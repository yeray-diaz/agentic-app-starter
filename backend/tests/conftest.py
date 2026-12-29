"""Shared pytest fixtures.

Environment is configured BEFORE importing the app so config/repository pick up an isolated
JSON store. Every test starts from an empty store, a clean rate limiter, a reset clock and with
optional-feature env vars removed (tests opt in explicitly with monkeypatch).
"""

from __future__ import annotations

import os
import tempfile

os.environ["STARTER_DATA_DIR"] = tempfile.mkdtemp(prefix="starter-test-")
os.environ["STARTER_RATE_LIMIT"] = "0"  # rate-limit tests opt back in explicitly
os.environ["STARTER_REMINDER_LOOP"] = "0"  # push reminder loop is tested explicitly
os.environ["STARTER_WORKFLOW_LOOP"] = "0"  # scheduled workflow loop is tested explicitly

# Unit tests use an isolated JSON store. Real-Mongo runs opt in with STARTER_TEST_MONGO=1 and
# are forced onto a disposable database whose name contains "test" (the autouse fixture wipes it).
if os.environ.get("STARTER_TEST_MONGO") == "1":
    _db_name = os.environ.get("MONGODB_DB", "starter_unit_test")
    if "test" not in _db_name.lower():
        raise RuntimeError("MONGODB_DB must contain 'test' when STARTER_TEST_MONGO=1")
    os.environ["MONGODB_DB"] = _db_name
else:
    os.environ.pop("MONGODB_URI", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import ratelimit  # noqa: E402
from app.clock import clock  # noqa: E402
from app.db import COLLECTIONS  # noqa: E402
from app.events import bus  # noqa: E402
from app.main import app  # noqa: E402
from app.migrations import run_migrations  # noqa: E402
from app.repository import repo  # noqa: E402
from app.tenancy import LOCAL_USER, run_as  # noqa: E402

OPTIONAL_ENV_KEYS = [
    "STARTER_REQUIRE_AUTH",
    "STARTER_API_TOKEN",
    "STARTER_MAX_USERS",
    "STARTER_ADMIN_EMAILS",
    "STARTER_ANALYTICS_TOKEN",
    "STARTER_ANALYTICS_RETENTION_DAYS",
    "STARTER_OAUTH_DEV",
    "STARTER_GOOGLE_CLIENT_ID",
    "STARTER_GOOGLE_CLIENT_SECRET",
    "STARTER_GOOGLE_REDIRECT_URI",
    "STARTER_APPLE_CLIENT_ID",
    "STARTER_APPLE_TEAM_ID",
    "STARTER_APPLE_KEY_ID",
    "STARTER_APPLE_PRIVATE_KEY",
    "STARTER_APPLE_PRIVATE_KEY_PATH",
    "STARTER_APPLE_REDIRECT_URI",
    "STARTER_APP_URL",
    "STARTER_AGENT_ENGINE_PROJECT_ID",
    "STARTER_AGENT_ENGINE_WORKSPACE_ID",
    "STARTER_AGENT_ENGINE_CLIENT_ID",
    "STARTER_AGENT_ENGINE_CLIENT_SECRET",
    "STARTER_AGENT_ENGINE_BASE_URL",
    "STARTER_AGENT_ENGINE_MEMORY",
    "STARTER_AGENT_TOOL_SECRET",
    "STARTER_AGENT_TOOL_ENDPOINT",
    "STARTER_LLM_MODEL",
    "STARTER_WORKFLOW_LOOP",
    "STARTER_WORKFLOW_INTERVAL_SECONDS",
    "STARTER_WEEKLY_REVIEW_DAY",
    "STARTER_WEEKLY_REVIEW_HOUR",
    "STARTER_DAILY_BRIEF_HOUR",
    "STARTER_DAILY_DIGEST_HOUR",
    "STARTER_EMAIL_PROVIDER",
    "STARTER_EMAIL_FROM",
    "STARTER_EMAIL_REPLY_TO",
    "STARTER_SMTP_HOST",
    "STARTER_SMTP_PORT",
    "STARTER_SMTP_USER",
    "STARTER_SMTP_PASSWORD",
    "STARTER_SMTP_STARTTLS",
    "STARTER_SMTP_SSL",
    "STARTER_VAPID_PUBLIC_KEY",
    "STARTER_VAPID_PRIVATE_KEY",
    "STARTER_VAPID_SUBJECT",
    "STARTER_TOKEN_KEY",
    "STARTER_EVENT_LOG",
    "STARTER_RATE_LIMIT",
    "STARTER_RATE_LIMIT_AUTH",
]


@pytest.fixture(autouse=True)
def fresh_store(monkeypatch):
    """Every test starts from an empty store, clean env and a reset clock/limiter."""
    clock.reset()
    ratelimit.reset()
    bus.clear()
    for key in OPTIONAL_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    for name in COLLECTIONS:
        for row in repo.list_global(name):
            with run_as(row.get("userId") or LOCAL_USER):
                repo.delete(name, row["id"])
    # TestClient(app) without a context manager skips lifespan; apply migrations explicitly.
    run_migrations(repo)
    yield
    clock.reset()
    bus.clear()
    ratelimit.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def register_user(client):
    counter = {"n": 0}

    def _register(email: str | None = None, password: str = "password-123", name: str = "Test User", timezone: str = "UTC"):
        counter["n"] += 1
        email = email or f"user{counter['n']}@example.com"
        res = client.post("/api/auth/register", json={"email": email, "password": password, "name": name, "timezone": timezone})
        assert res.status_code == 201, res.text
        return res.json()

    return _register


@pytest.fixture
def auth_headers():
    return lambda token: {"Authorization": f"Bearer {token}"}
