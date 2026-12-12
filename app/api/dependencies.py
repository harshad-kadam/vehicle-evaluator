from __future__ import annotations

from app.core.config import Settings, get_settings
from app.repositories.inspection_repo import InspectionRepository


def get_app_settings() -> Settings:
    return get_settings()


def get_inspection_repo() -> InspectionRepository:
    return InspectionRepository()
