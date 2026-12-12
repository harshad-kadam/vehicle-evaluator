from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import config, health, inspections, scan

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(config.router)
api_router.include_router(scan.router)
api_router.include_router(inspections.router)
