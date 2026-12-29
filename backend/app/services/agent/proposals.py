"""Generic approval-gated agent proposals shared by starter apps.

A proposal is a persisted, structured recommendation produced by a workflow (or manually). It
stays `pending` until the user approves or rejects it in the UI; approval applies the effect
through the app's normal domain use cases (`_apply` hook) and records domain events. Subclass
`ProposalUseCases` and implement `_apply(proposal)` for your domain.

Projects may store extra app-specific fields by passing `extra={...}` to `create`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from ...errors import Conflict, NotFound, ValidationError
from ...events import bus
from ...repository import Repo

COLLECTION = "agent_proposals"
STATUSES = ("pending", "approved", "rejected")
APPROVED = "approved"
REJECTED = "rejected"


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProposalUseCases:
    COLLECTION = COLLECTION
    STATUSES = STATUSES
    APPROVED = APPROVED
    REJECTED = REJECTED

    def __init__(self, repo: Repo) -> None:
        self.repo = repo

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        if status and status not in self.STATUSES:
            raise ValidationError("status must be pending, approved or rejected")
        rows = self.repo.list(self.COLLECTION, **(reply_filter(status)))
        rows.sort(key=lambda r: (str(r.get("createdAt") or ""), str(r.get("id") or "")), reverse=True)
        return rows

    def get(self, proposal_id: str) -> dict[str, Any]:
        row = self.repo.get(self.COLLECTION, proposal_id)
        if not row:
            raise NotFound("Proposal not found")
        return row

    def create(
        self,
        *,
        kind: str,
        title: str,
        summary: str = "",
        rationale: list[str] | None = None,
        details: list[str] | None = None,
        payload: dict[str, Any] | None = None,
        target_id: str | None = None,
        workflow: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        title = str(title or "").strip()[:140]
        if not title:
            raise ValidationError("Proposal title is required")
        now = _iso_now()
        doc: dict[str, Any] = {
            "id": uuid.uuid4().hex[:24],
            "kind": str(kind or "proposal"),
            "workflow": workflow,
            "title": title,
            "summary": str(summary or "").strip()[:800],
            "rationale": [str(x).strip()[:240] for x in (rationale or []) if str(x).strip()][:6],
            "details": [str(x).strip()[:240] for x in (details or []) if str(x).strip()][:20],
            "payload": payload if isinstance(payload, dict) else {},
            "targetId": target_id,
            "status": "pending",
            "createdAt": now,
            "decidedAt": None,
            "result": None,
        }
        for key, value in (extra or {}).items():
            if key not in ("id", "status", "createdAt"):
                doc[key] = value
        row = self.repo.insert(self.COLLECTION, doc)
        bus.publish("AgentProposalCreated", proposalId=row["id"], kind=row.get("kind"), title=row.get("title"))
        return row

    def approve(self, proposal_id: str) -> dict[str, Any]:
        proposal = self.get(proposal_id)
        if proposal.get("status") != "pending":
            raise Conflict("This proposal has already been decided")
        result = self._apply(proposal)
        updated = self.repo.update(
            self.COLLECTION,
            proposal_id,
            {"status": self.APPROVED, "decidedAt": _iso_now(), "result": result},
        ) or {**proposal, "status": self.APPROVED}
        bus.publish("AgentProposalApproved", proposalId=proposal_id, kind=proposal.get("kind"))
        return updated

    def reject(self, proposal_id: str) -> dict[str, Any]:
        proposal = self.get(proposal_id)
        if proposal.get("status") != "pending":
            raise Conflict("This proposal has already been decided")
        updated = self.repo.update(
            self.COLLECTION,
            proposal_id,
            {"status": self.REJECTED, "decidedAt": _iso_now()},
        ) or {**proposal, "status": self.REJECTED}
        bus.publish("AgentProposalRejected", proposalId=proposal_id, kind=proposal.get("kind"))
        return updated

    def _apply(self, proposal: dict[str, Any]) -> Any:
        """Apply an approved proposal. Override in the app's ProposalUseCases subclass."""
        return None


def reply_filter(status: str | None) -> dict[str, Any]:
    return {"status": status} if status else {}


__all__ = ["APPROVED", "COLLECTION", "REJECTED", "STATUSES", "ProposalUseCases"]
