from fastapi import APIRouter, Depends

from ..dependencies import SettingsUseCasesDep, require_principal
from ..models import Settings, SettingsOut

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_principal)])


@router.get("", response_model=SettingsOut)
def get_settings(settings: SettingsUseCasesDep) -> dict:
    return settings.get()


@router.put("", response_model=SettingsOut)
def put_settings(body: Settings, settings: SettingsUseCasesDep) -> dict:
    return settings.save(body)
