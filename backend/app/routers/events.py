from fastapi import APIRouter, Depends, Query

from ..dependencies import EventLogUseCasesDep, require_principal
from ..models import EventOut

router = APIRouter(prefix="/api/events", tags=["events"], dependencies=[Depends(require_principal)])


@router.get("", response_model=list[EventOut])
def list_events(
    events: EventLogUseCasesDep,
    limit: int = Query(100, ge=1, le=500),
    type: str | None = Query(None),
) -> list[dict]:
    """Recent domain events persisted for the current workspace (newest first)."""
    return events.list(limit=limit, event_type=type)
