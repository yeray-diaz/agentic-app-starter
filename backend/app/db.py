"""Database access.

Uses MongoDB (Atlas or self-hosted) when MONGODB_URI is set; otherwise falls back to a
simple JSON-file-backed store so the app runs with zero setup.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from typing import Any

from .config import DATA_DIR, MONGODB_DB, MONGODB_URI

COLLECTIONS = [
    "settings",
    "items",
    "events",
    "analytics_events",  # scaffold:analytics
    "agent_tool_calls",  # scaffold:agent
    "agent_sessions",  # scaffold:agent
    "agent_insights",  # scaffold:agent
    "agent_conversations",  # scaffold:agent
    "agent_messages",  # scaffold:agent
    "agent_notes",  # scaffold:agent
    "calendar_accounts",  # scaffold:calendar
    "notification_prefs",  # scaffold:push
    "push_subscriptions",  # scaffold:push
    "email_prefs",
    "email_log",
    "meta",
    "users",
    "sessions",
    "oauth_states",  # scaffold:oauth
]


class JsonStore:
    """Minimal collection-like store backed by JSON files. Only used when MONGODB_URI is unset."""

    def __init__(self, data_dir: str = DATA_DIR) -> None:
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self._cache: dict[str, dict[str, dict[str, Any]]] = {}
        # FastAPI runs sync routes in a thread pool: serialize cache/file access and give every
        # write its own temp file so concurrent requests can't race on a shared `.tmp` path.
        self._lock = threading.RLock()

    def _path(self, name: str) -> str:
        return os.path.join(self.data_dir, f"{name}.json")

    def _load(self, name: str) -> dict[str, dict[str, Any]]:
        with self._lock:
            if name not in self._cache:
                path = self._path(name)
                if os.path.exists(path):
                    with open(path, encoding="utf-8") as f:
                        self._cache[name] = json.load(f)
                else:
                    self._cache[name] = {}
            return self._cache[name]

    def _save(self, name: str) -> None:
        with self._lock:
            path = self._path(name)
            tmp = f"{path}.{uuid.uuid4().hex}.tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self._load(name), f, indent=1, default=str)
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass


class MongoStore:
    def __init__(self, uri: str | None = None, db_name: str = "starter", client: Any = None) -> None:
        if client is None:
            from pymongo import MongoClient

            # Fail fast instead of hanging 30s when Atlas is unreachable (requests + readiness checks).
            client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
        self._client = client
        self._db = self._client[db_name]

    def ensure_indexes(self) -> None:
        db = self._db
        db.users.create_index([("email", 1)], unique=True)
        db.sessions.create_index([("tokenHash", 1)], unique=True)
        db.oauth_states.create_index([("state", 1)], unique=True)  # scaffold:oauth
        db.items.create_index([("userId", 1), ("status", 1), ("dueDate", 1)])
        db.events.create_index([("userId", 1), ("at", -1)])
        db.events.create_index([("userId", 1), ("type", 1), ("at", -1)])
        # scaffold:analytics:start
        # First-party analytics: expire old events automatically (TTL on the UTC timestamp).
        try:
            ttl_days = max(1, min(3650, int(os.environ.get("STARTER_ANALYTICS_RETENTION_DAYS", "180"))))
        except ValueError:
            ttl_days = 180
        db.analytics_events.create_index([("ts", 1)], expireAfterSeconds=ttl_days * 86400)
        db.analytics_events.create_index([("name", 1), ("at", -1)])
        db.analytics_events.create_index([("userId", 1)], sparse=True)
        # scaffold:analytics:end
        # scaffold:agent:start
        db.agent_tool_calls.create_index([("userId", 1), ("at", -1)])
        db.agent_tool_calls.create_index([("userId", 1), ("tool", 1), ("at", -1)])
        db.agent_sessions.create_index([("userId", 1)], unique=True)
        db.agent_insights.create_index([("userId", 1), ("surface", 1), ("entityId", 1), ("dateKey", 1)], unique=True)
        db.agent_conversations.create_index([("userId", 1), ("updatedAt", -1)])
        db.agent_messages.create_index([("userId", 1), ("conversationId", 1), ("ts", 1)])
        db.agent_notes.create_index([("userId", 1), ("createdAt", 1)])
        # scaffold:agent:end
        db.calendar_accounts.create_index([("userId", 1)], unique=True)  # scaffold:calendar
        db.notification_prefs.create_index([("userId", 1)], unique=True)  # scaffold:push
        db.push_subscriptions.create_index([("userId", 1)])  # scaffold:push
