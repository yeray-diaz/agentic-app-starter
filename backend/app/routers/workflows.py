"""Agent workflow routes: proposals (approve/reject), weekly review, item planner and daily brief."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..dependencies import WorkflowUseCasesDep, require_principal

router = APIRouter(prefix="/api/agent", tags=["workflows"], dependencies=[Depends(require_principal)])


class ItemPlannerIn(BaseModel):
    goal: str = Field(min_length=1, max_length=240)
    notes: str = Field(default="", max_length=1200)


@router.get("/proposals")
def list_proposals(
    workflows: WorkflowUseCasesDep,
    status: str | None = Query(default=None, max_length=20),
) -> list[dict[str, Any]]:
    return workflows.list_proposals(status)


@router.post("/proposals/{proposal_id}/approve")
def approve_proposal(proposal_id: str, workflows: WorkflowUseCasesDep) -> dict[str, Any]:
    return workflows.approve(proposal_id)


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: str, workflows: WorkflowUseCasesDep) -> dict[str, Any]:
    return workflows.reject(proposal_id)


@router.post("/workflows/weekly-review")
def weekly_review(workflows: WorkflowUseCasesDep) -> dict[str, Any]:
    return workflows.run_weekly_review()


@router.post("/workflows/plan-items")
def plan_items(body: ItemPlannerIn, workflows: WorkflowUseCasesDep) -> dict[str, Any]:
    return workflows.run_plan_items(body.model_dump())


@router.post("/workflows/daily-brief")
def daily_brief(workflows: WorkflowUseCasesDep) -> dict[str, Any]:
    return workflows.daily_brief()
