from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends

from app.api.dependencies import get_app_settings, get_inspection_repo
from app.core.config import Settings
from app.repositories.inspection_repo import InspectionRepository
from app.services.vision import is_detector_loaded

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> Dict[str, str]:
    """Lightweight liveness check."""
    return {"status": "ok"}


@router.get("/health/details")
def health_details(
    settings: Settings = Depends(get_app_settings),
    repo: InspectionRepository = Depends(get_inspection_repo),
) -> Dict[str, Any]:
    """Extended readiness diagnostics covering SQLite and local YOLOX detector."""
    db_ok = repo.ping()
    return {
        "status": "ok" if db_ok else "degraded",
        "version": settings.app_version,
        "env": settings.env,
        "database_ok": db_ok,
        "vision_detector_ready": is_detector_loaded(),
    }
