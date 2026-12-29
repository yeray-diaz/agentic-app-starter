"""Example approval-gated agent workflows for the starter's items demo.

Apps replace `ItemProposalUseCases._apply`, the workflow generation prompt and the workflow
endpoints with their own domain logic while keeping the shared proposal store, scheduler,
structured-task helper and UI component. Approving an `item_plan` proposal creates the proposed
items through the normal domain use cases; nothing changes until the user approves.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from ..clock import Clock, clock as default_clock
from ..errors import ServiceUnavailable, ValidationError
from ..models import ItemIn
from ..repository import Repo, current_repo
from .agent.chat import parse_json_object
from .agent.context import context
from .agent.proposals import ProposalUseCases
from .agent.use_cases import AgentUseCases
from .agent.workflow_scheduler import (
    interval_seconds as _scheduler_interval_seconds,
    loop_enabled as _scheduler_loop_enabled,
    run_due_workflows as _run_due,
    workflow_loop as _workflow_loop,
)
from .agent.workflow_tasks import invoke_structured_task
from .digest import run_daily_email
from .items import ItemUseCases

TASK = "proposal"
KIND = "item_plan"


class ItemProposalUseCases(ProposalUseCases):
    """Starter example: approving an `item_plan` proposal creates the proposed items."""

    def __init__(self, repo: Repo, clock: Clock | None = None) -> None:
        super().__init__(repo)
        self.clock = clock or default_clock

    def _apply(self, proposal: dict[str, Any]) -> Any:
        if proposal.get("kind") != KIND:
            return None
        items = (proposal.get("payload") or {}).get("items") or []
        use_cases = ItemUseCases(self.repo, self.clock)
        created: list[str] = []
        for raw in items[:20]:
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "").strip()
            if not title:
                continue
            try:
                body = ItemIn(
                    title=title,
                    notes=str(raw.get("notes") or ""),
                    dueDate=raw.get("dueDate"),
                    priority=int(raw.get("priority") or 2),
                )
            except Exception:  # noqa: BLE001 — skip malformed agent item rows
                continue
            row = use_cases.create(body)
            created.append(str(row.get("id") or ""))
        return {"itemIds": created, "count": len(created)}


class WorkflowUseCases:
    def __init__(self, repo: Repo, clock: Clock | None = None) -> None:
        self.repo = repo
        self.clock = clock or default_clock

    def proposals(self) -> ItemProposalUseCases:
        return ItemProposalUseCases(self.repo, self.clock)

    # ---- proposal API (delegates to the shared store) --------------------
    def list_proposals(self, status: str | None = None) -> list[dict[str, Any]]:
        return self.proposals().list(status)

    def approve(self, proposal_id: str) -> dict[str, Any]:
        return self.proposals().approve(proposal_id)

    def reject(self, proposal_id: str) -> dict[str, Any]:
        return self.proposals().reject(proposal_id)

    # ---- generation -------------------------------------------------------
    def _invoke_proposal(self, request_message: str, *, workflow: str, default_title: str) -> dict[str, Any]:
        snapshot = context(self.clock.now(self.repo), self.repo)
        raw = invoke_structured_task(TASK, request_message, snapshot)
        try:
            data = parse_json_object(raw)
        except Exception as exc:  # noqa: BLE001
            raise ServiceUnavailable(f"The agent returned an invalid proposal — please try again. ({exc})") from None
        title = str(data.get("title") or default_title).strip()[:140] or default_title
        summary = str(data.get("summary") or "").strip()[:800]
        if not summary:
            raise ServiceUnavailable("The agent returned an incomplete proposal — please try again.")
        rationale = [str(x).strip()[:240] for x in (data.get("rationale") or []) if str(x).strip()][:6]
        details = [str(x).strip()[:240] for x in (data.get("details") or []) if str(x).strip()][:12]
        items: list[dict[str, Any]] = []
        for raw_item in (data.get("items") or [])[:10]:
            if not isinstance(raw_item, dict):
                continue
            title_item = str(raw_item.get("title") or "").strip()[:200]
            if not title_item:
                continue
            entry: dict[str, Any] = {"title": title_item, "notes": str(raw_item.get("notes") or "").strip()[:1000]}
            due = raw_item.get("dueDate")
            if due:
                try:
                    entry["dueDate"] = date.fromisoformat(str(due)).isoformat()
                except ValueError:
                    pass
            try:
                entry["priority"] = max(1, min(3, int(raw_item.get("priority") or 2)))
            except (TypeError, ValueError):
                entry["priority"] = 2
            items.append(entry)
        if not items:
            raise ServiceUnavailable("The agent returned a proposal without items — please try again.")
        if not details:
            details = [f"{item['title']}" for item in items]
        return {
            "kind": KIND,
            "workflow": workflow,
            "title": title,
            "summary": summary,
            "rationale": rationale or [summary],
            "details": details,
            "payload": {"items": items},
        }

    def run_weekly_review(self) -> dict[str, Any]:
        proposal = self._invoke_proposal(
            "Run an adaptive weekly workspace review: review the user's items and propose a small set of "
            "concrete items to create next (clear titles, optional notes/due dates/priority). Use only facts "
            "in the workspace snapshot. "
            'Return ONLY a valid JSON object: {"title": "<= 80 chars", "summary": "2 short sentences", '
            '"rationale": ["up to 4 short reasons"], "details": ["short bullet strings"], '
            '"items": [{"title": "...", "notes": "...", "dueDate": "YYYY-MM-DD", "priority": 1}]}',
            workflow="weekly_review",
            default_title="Weekly plan",
        )
        return self.proposals().create(**proposal)

    def run_plan_items(self, prefs: dict[str, Any]) -> dict[str, Any]:
        goal = str(prefs.get("goal") or "").strip()
        if not goal:
            raise ValidationError("goal is required")
        notes = str(prefs.get("notes") or "").strip()[:1000]
        message = (
            "Plan concrete items for the user from these preferences:\n"
            f"- Goal: {goal}\n"
            f"- Notes/constraints: {notes or 'none'}\n"
            "Return a small set (2-5) of concrete next-step items with clear titles and optional due dates/priorities. "
            'Return ONLY a valid JSON object: {"title": "<= 80 chars", "summary": "2 short sentences", '
            '"rationale": ["up to 4 short reasons"], "details": ["short bullet strings"], '
            '"items": [{"title": "...", "notes": "...", "dueDate": "YYYY-MM-DD", "priority": 1}]}'
        )
        proposal = self._invoke_proposal(message, workflow="item_planner", default_title=goal[:80])
        return self.proposals().create(**proposal)

    def daily_brief(self) -> dict[str, Any]:
        return AgentUseCases(self.repo, self.clock).insight("dashboard")


def _clock() -> Clock:
    return default_clock


def build_daily_digest(repo: Repo, clk: Clock) -> dict[str, Any] | None:
    """Daily email content for the starter demo workspace (open/overdue/due items)."""
    use_cases = ItemUseCases(repo, clk)
    rows = use_cases.list()
    open_rows = [r for r in rows if r.get("status") != "done"]
    if not open_rows:
        return None
    today = clk.iso_today(repo)
    overdue = [r for r in open_rows if r.get("dueDate") and r["dueDate"] < today]
    due_today = [r for r in open_rows if r.get("dueDate") == today]
    items: list[Any] = []
    for row in overdue[:5]:
        items.append({"text": f"Overdue: {row.get('title', 'Item')} ({row.get('dueDate')})", "href": "/"})
    for row in due_today[:5]:
        items.append({"text": f"Due today: {row.get('title', 'Item')}", "href": "/"})
    for row in [r for r in open_rows if r not in overdue and r not in due_today][:5]:
        items.append({"text": str(row.get("title") or "Open item"), "href": "/"})
    return {
        "subject": f"{len(open_rows)} open item(s) today",
        "preheader": "Your daily workspace digest.",
        "sections": [
            {"heading": "Needs attention" if (overdue or due_today) else "Open items", "items": items},
        ],
    }


def _daily_email() -> dict[str, Any] | None:
    return run_daily_email(current_repo(), _clock(), build_daily_digest, app_name="Starter")


def loop_enabled() -> bool:
    return _scheduler_loop_enabled("STARTER")


def interval_seconds() -> float:
    return _scheduler_interval_seconds("STARTER")


def run_due_workflows(now_utc: datetime | None = None, repo: Repo | None = None) -> dict[str, int]:
    """Starter scheduler wrapper: daily brief + weekly review proposal feed."""
    store = repo or current_repo()
    return _run_due(
        now_utc,
        store,
        prefix="STARTER",
        daily_brief=lambda: WorkflowUseCases(current_repo(), _clock()).daily_brief(),
        weekly_review=lambda: WorkflowUseCases(current_repo(), _clock()).run_weekly_review(),
        daily_email=_daily_email,
        has_activity=lambda s: bool(s.list("items")),
    )


async def workflow_loop(repo: Repo | None = None, interval: float | None = None) -> None:
    store = repo or current_repo()
    await _workflow_loop(
        store,
        prefix="STARTER",
        daily_brief=lambda: WorkflowUseCases(current_repo(), _clock()).daily_brief(),
        weekly_review=lambda: WorkflowUseCases(current_repo(), _clock()).run_weekly_review(),
        daily_email=_daily_email,
        has_activity=lambda s: bool(s.list("items")),
        interval=interval,
    )


__all__ = [
    "ItemProposalUseCases",
    "KIND",
    "TASK",
    "WorkflowUseCases",
    "interval_seconds",
    "loop_enabled",
    "run_due_workflows",
    "workflow_loop",
]
