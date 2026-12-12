from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Query

from app.data.i18n import get_localized_bundle

router = APIRouter(tags=["config"])


@router.get("/config")
def get_config(lang: str = Query("en")) -> Dict[str, Any]:
    """Return localized UI strings, vehicle presets, and stepwise checklist metadata."""
    return get_localized_bundle(lang)
