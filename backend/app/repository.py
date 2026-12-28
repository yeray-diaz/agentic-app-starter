"""Repository layer: one CRUD interface over JSON store or Mongo.

User-owned collections are scoped by `tenancy.current_user_id()` automatically
(every insert stamps `userId`, every read/update/delete filters by it).
`users`, `sessions`, `oauth_states`, `meta` and `analytics_events` are global collections.
"""

from __future__ import annotations

import copy
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator, Optional

from .config import MONGODB_DB, MONGODB_URI
from .db import JsonStore, MongoStore
from .tenancy import current_user_id, is_scoped


def new_id() -> str:
    return uuid.uuid4().hex[:24]


class Repo:
    def __init__(self, mongo: MongoStore | None = None, json_store: JsonStore | None = None) -> None:
        self._local = threading.local()  # active Mongo transaction session for the current thread
        if json_store is not None:
            self.mongo, self.json = None, json_store
        elif mongo is not None:
            self.mongo, self.json = mongo, None
            self.mongo.ensure_indexes()
        else:
            self.mongo = MongoStore(MONGODB_URI, MONGODB_DB) if MONGODB_URI else None
            self.json = None if self.mongo else JsonStore()
            if self.mongo:
                self.mongo.ensure_indexes()

    # --- primitives -------------------------------------------------
    def _col(self, name: str):
        if self.mongo:
            return self.mongo._db[name]
        return None

    def _sess(self) -> dict[str, Any]:
        """Session kwargs for pymongo operations inside `transaction()` (empty outside a tx)."""
        session = getattr(self._local, "session", None)
        return {"session": session} if session is not None else {}

    def _owner_ok(self, name: str, row: dict[str, Any]) -> bool:
        return (not is_scoped(name)) or row.get("userId") == current_user_id()

    def insert(self, name: str, doc: dict[str, Any]) -> dict[str, Any]:
        doc = dict(doc)
        if is_scoped(name):
            doc["userId"] = doc.get("userId") or current_user_id()
        doc.setdefault("id", new_id())
        if self.mongo:
            self._col(name).insert_one(dict(doc, _id=doc["id"]), **self._sess())
        else:
            self.json._load(name)[doc["id"]] = doc
            self.json._save(name)
        return doc

    def get(self, name: str, id_: str) -> Optional[dict[str, Any]]:
        if self.mongo:
            q: dict[str, Any] = {"_id": id_}
            if is_scoped(name):
                q["userId"] = current_user_id()
            d = self._col(name).find_one(q, **self._sess())
            if not d:
                return None
            d.pop("_id", None)
            return d
        row = self.json._load(name).get(id_)
        if row is None or not self._owner_ok(name, row):
            return None
        return row

    def list(self, name: str, **filters: Any) -> list[dict[str, Any]]:
        if is_scoped(name):
            filters.setdefault("userId", current_user_id())
        if self.mongo:
            return [{k: v for k, v in d.items() if k != "_id"} for d in self._col(name).find(dict(filters), **self._sess())]
        rows = list(self.json._load(name).values())
        if filters:
            rows = [r for r in rows if all(r.get(k) == v for k, v in filters.items())]
        return rows

    def update(self, name: str, id_: str, patch: dict[str, Any]) -> Optional[dict[str, Any]]:
        if is_scoped(name):
            patch = {**patch, "userId": current_user_id()}
        if self.mongo:
            q: dict[str, Any] = {"_id": id_}
            if is_scoped(name):
                q["userId"] = current_user_id()
            d = self._col(name).find_one_and_update(q, {"$set": patch}, return_document=True, **self._sess())
            if d:
                d.pop("_id", None)
            return d
        coll = self.json._load(name)
        row = coll.get(id_)
        if row is None or not self._owner_ok(name, row):
            return None
        row.update(patch)
        self.json._save(name)
        return row

    def delete(self, name: str, id_: str) -> bool:
        if self.mongo:
            q: dict[str, Any] = {"_id": id_}
            if is_scoped(name):
                q["userId"] = current_user_id()
            return bool(self._col(name).delete_one(q, **self._sess()).deleted_count)
        coll = self.json._load(name)
        row = coll.get(id_)
        if row is not None and self._owner_ok(name, row):
            del coll[id_]
            self.json._save(name)
            return True
        return False

    def unset(self, name: str, id_: str, keys: list[str]) -> Optional[dict[str, Any]]:
        """Remove fields from a document (used by migrations)."""
        if self.mongo:
            q: dict[str, Any] = {"_id": id_}
            if is_scoped(name):
                q["userId"] = current_user_id()
            d = self._col(name).find_one_and_update(q, {"$unset": {k: "" for k in keys}}, return_document=True, **self._sess())
            if d:
                d.pop("_id", None)
            return d
        coll = self.json._load(name)
        row = coll.get(id_)
        if row is None or not self._owner_ok(name, row):
            return None
        for k in keys:
            row.pop(k, None)
        self.json._save(name)
        return row

    def upsert_by(self, name: str, key: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
        if is_scoped(name):
            key = {**key, "userId": current_user_id()}
            doc = {**doc, "userId": current_user_id()}
        if self.mongo:
            d = self._col(name).find_one(key, **self._sess())
            if d:
                self._col(name).update_one(key, {"$set": doc}, **self._sess())
                out = self.get(name, d["_id"])
                return out or doc
            return self.insert(name, {**doc, **key})
        for row in self.json._load(name).values():
            if all(row.get(k) == v for k, v in key.items()):
                row.update(doc)
                self.json._save(name)
                return row
        return self.insert(name, {**doc, **key})

    def ping(self) -> bool:
        """Readiness probe: Mongo answers ping, or the JSON data dir is writable."""
        if self.mongo:
            self.mongo._client.admin.command("ping")
            return True
        import os
        import tempfile

        os.makedirs(self.json.data_dir, exist_ok=True)
        fd, path = tempfile.mkstemp(prefix=".ready-", dir=self.json.data_dir)
        os.close(fd)
        os.unlink(path)
        return True

    # --- unscoped helpers (auth, migrations) -------------------------
    def list_global(self, name: str) -> list[dict[str, Any]]:
        """Raw list without tenant filtering — only for global collections / migrations."""
        if self.mongo:
            return [{k: v for k, v in d.items() if k != "_id"} for d in self._col(name).find({}, **self._sess())]
        return list(self.json._load(name).values())

    def assign_owner(self, name: str, id_: str, user_id: str) -> None:
        """Backfill `userId` on a legacy document (migrations only)."""
        if self.mongo:
            self._col(name).update_one({"_id": id_}, {"$set": {"userId": user_id}}, **self._sess())
            return
        coll = self.json._load(name)
        if id_ in coll:
            coll[id_]["userId"] = user_id
            self.json._save(name)

    @contextmanager
    def transaction(self) -> Iterator["Repo"]:
        """Unit of Work for multi-document invariants.

        - JSON store: snapshots every collection on entry and restores all of them on error.
        - MongoDB: a real multi-document transaction when the deployment supports it (Atlas /
          replica set). Standalone servers and mongomock fall back to a pass-through, since
          they cannot run transactions; callers still work, just without all-or-nothing rollback.
        """
        if self.mongo:
            if getattr(self._local, "session", None) is not None:
                yield self  # nested transaction: join the outer one
                return
            session = None
            try:
                session = self.mongo._client.start_session()
                session.start_transaction()
            except Exception:  # noqa: BLE001 — standalone servers / mongomock don't support sessions
                if session is not None:
                    try:
                        session.end_session()
                    except Exception:  # noqa: BLE001
                        pass
                yield self
                return
            self._local.session = session
            try:
                yield self
                session.commit_transaction()
            except Exception:
                try:
                    session.abort_transaction()
                except Exception:  # noqa: BLE001
                    pass
                raise
            finally:
                self._local.session = None
                try:
                    session.end_session()
                except Exception:  # noqa: BLE001
                    pass
            return

        from .db import COLLECTIONS

        snapshots = {name: copy.deepcopy(self.json._load(name)) for name in COLLECTIONS}
        try:
            yield self
        except Exception:
            for name, data in snapshots.items():
                self.json._cache[name] = data
                self.json._save(name)
            raise


# Module-level default used by background jobs and direct service calls. FastAPI requests use
# the repository wired on `app.state.repo` and bound to the current context by the dependencies.
repo = Repo()

_current_repo: ContextVar[Optional["Repo"]] = ContextVar("starter_current_repo", default=None)


def current_repo() -> "Repo":
    active = _current_repo.get()
    return active if active is not None else repo


def set_current_repo(store: "Repo") -> object:
    return _current_repo.set(store)


def reset_current_repo(token: object) -> None:
    _current_repo.reset(token)  # type: ignore[arg-type]
