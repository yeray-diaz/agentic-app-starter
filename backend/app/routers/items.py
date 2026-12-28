"""Example domain CRUD routes: `/api/items`.

Every route is tenant-scoped automatically by the repository (see `tenancy.py`). Swap this
router + `models.Item*` + `services/items.py` for your own domain.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..dependencies import ItemUseCasesDep, require_principal
from ..models import Item, ItemIn, ItemUpdate, OkResponse

router = APIRouter(prefix="/api/items", tags=["items"], dependencies=[Depends(require_principal)])


@router.get("", response_model=list[Item])
def list_items(items: ItemUseCasesDep, status: str | None = Query(default=None)) -> list[dict]:
    return items.list(status=status)


@router.post("", response_model=Item, status_code=201)
def create_item(body: ItemIn, items: ItemUseCasesDep) -> dict:
    return items.create(body)


@router.get("/{item_id}", response_model=Item)
def get_item(item_id: str, items: ItemUseCasesDep) -> dict:
    return items.get(item_id)


@router.put("/{item_id}", response_model=Item)
def update_item(item_id: str, body: ItemUpdate, items: ItemUseCasesDep) -> dict:
    return items.update(item_id, body)


@router.delete("/{item_id}", response_model=OkResponse)
def delete_item(item_id: str, items: ItemUseCasesDep) -> dict:
    items.delete(item_id)
    return {"ok": True}
