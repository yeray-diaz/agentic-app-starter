"""Atlas Agent Engine HTTP client.

The agent runs as a LangGraph-SDK workspace on Atlas Agent Engine. FastAPI invokes it with a
service-account access token (OAuth client-credentials, cached per worker). There is no
deterministic fallback: when Agent Engine is not configured or unavailable the agent endpoints
return 503.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

import httpx

from ...errors import ServiceUnavailable

log = logging.getLogger("starter.agent.engine")

DEFAULT_BASE_URL = "https://agentengine.mongodb.com"
API_CONTRACT = "application/vnd.agent-engine-2026-09-20-preview+json"


def agent_engine_config() -> dict[str, str] | None:
    project = os.environ.get("STARTER_AGENT_ENGINE_PROJECT_ID", "").strip()
    workspace = os.environ.get("STARTER_AGENT_ENGINE_WORKSPACE_ID", "").strip()
    client_id = os.environ.get("STARTER_AGENT_ENGINE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("STARTER_AGENT_ENGINE_CLIENT_SECRET", "").strip()
    if not all((project, workspace, client_id, client_secret)):
        return None
    return {
        "base": (os.environ.get("STARTER_AGENT_ENGINE_BASE_URL") or DEFAULT_BASE_URL).rstrip("/"),
        "project": project,
        "workspace": workspace,
        "client_id": client_id,
        "client_secret": client_secret,
    }


def configured() -> bool:
    return agent_engine_config() is not None


def ensure_configured() -> dict[str, str]:
    """Return the Agent Engine config or fail with an actionable 503 before doing any work."""
    cfg = agent_engine_config()
    if not cfg:
        raise ServiceUnavailable(
            "The agent requires Atlas Agent Engine — configure STARTER_AGENT_ENGINE_PROJECT_ID, _WORKSPACE_ID, _CLIENT_ID and _CLIENT_SECRET on the server."
        )
    return cfg


class AgentEngineClient:
    def __init__(self) -> None:
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def configured(self) -> bool:
        return configured()

    def access_token(self) -> str | None:
        """Cached service-account OAuth token for Agent Engine APIs (memory service)."""
        cfg = agent_engine_config()
        if not cfg:
            return None
        try:
            return self._access_token(cfg)
        except Exception:  # noqa: BLE001
            return None

    def _access_token(self, cfg: dict[str, str]) -> str:
        with self._lock:
            if self._token and time.time() < self._expires_at - 60:
                return self._token
            try:
                r = httpx.post(
                    f"{cfg['base']}/api/v1/oauth/token",
                    auth=(cfg["client_id"], cfg["client_secret"]),
                    data={"grant_type": "client_credentials"},
                    timeout=15.0,
                )
                r.raise_for_status()
                data = r.json()
                token = data.get("access_token")
                if not token:
                    raise ValueError("missing access_token in Agent Engine token response")
                self._token = str(token)
                self._expires_at = time.time() + float(data.get("expires_in") or 3600)
                return self._token
            except Exception:  # noqa: BLE001
                log.exception("Agent Engine token exchange failed")
                raise ServiceUnavailable("Agent backend (Atlas Agent Engine) is unavailable right now.") from None

    def invoke(self, payload: dict[str, Any], timeout: float = 90.0, session_id: str | None = None) -> str:
        cfg = agent_engine_config()
        if not cfg:
            raise ServiceUnavailable(
                "The agent requires Atlas Agent Engine — configure STARTER_AGENT_ENGINE_PROJECT_ID, _WORKSPACE_ID, _CLIENT_ID and _CLIENT_SECRET on the server."
            )
        url = f"{cfg['base']}/api/v1/projects/{cfg['project']}/workspaces/{cfg['workspace']}/invoke"
        headers = {"Authorization": f"Bearer {self._access_token(cfg)}", "Content-Type": "application/json", "Accept": API_CONTRACT}
        if session_id:
            headers["X-Session-ID"] = session_id
        try:
            r = httpx.post(url, headers=headers, json=payload, timeout=timeout)
            if r.status_code == 401:
                self._token = None
                headers["Authorization"] = f"Bearer {self._access_token(cfg)}"
                r = httpx.post(url, headers=headers, json=payload, timeout=timeout)
        except Exception:  # noqa: BLE001
            log.exception("Agent Engine invoke request failed")
            raise ServiceUnavailable("Agent backend (Atlas Agent Engine) is unavailable right now.") from None
        if r.status_code >= 400:
            log.error("Agent Engine invoke failed: HTTP %s %s", r.status_code, r.text[:400])
            raise ServiceUnavailable("The agent couldn't complete that turn — please try again.")
        try:
            data = r.json()
        except Exception:  # noqa: BLE001
            log.error("Agent Engine returned non-JSON response")
            raise ServiceUnavailable("The agent returned an invalid response — please try again.") from None
        if data.get("success") is False:
            detail = str(data.get("error") or data.get("message") or "unknown error")[:240]
            log.error("Agent Engine invoke unsuccessful: %s", detail)
            raise ServiceUnavailable("The agent couldn't complete that turn — please try again.")
        response = data.get("response")
        if not isinstance(response, str) or not response.strip():
            log.error("Agent Engine response missing text: keys=%s", sorted(data.keys()))
            raise ServiceUnavailable("The agent returned an empty reply — please try again.")
        return response.strip()


engine = AgentEngineClient()

agent_engine = engine
