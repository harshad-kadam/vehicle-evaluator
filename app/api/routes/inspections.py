from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies import get_inspection_repo
from app.repositories.inspection_repo import InspectionRepository
from app.schemas.inspection import InspectionSessionPayload, TCOBreakdown, TCOInput
from app.services.tco_service import calculate_tco

router = APIRouter(tags=["inspections"])


@router.post("/calculate", response_model=TCOBreakdown)
def calculate_endpoint(payload: TCOInput) -> TCOBreakdown:
    """Compute Indian Total Cost of Ownership breakdown and buyer verdict."""
    return calculate_tco(payload)


@router.get("/inspections")
def list_saved_inspections(
    repo: InspectionRepository = Depends(get_inspection_repo),
) -> List[Dict[str, Any]]:
    """List saved inspection sessions from SQLite."""
    return repo.list_all()


@router.post("/inspections")
def upsert_inspection(
    payload: InspectionSessionPayload,
    repo: InspectionRepository = Depends(get_inspection_repo),
) -> Dict[str, Any]:
    """Calculate authoritative TCO breakdown and save session in SQLite."""
    breakdown = calculate_tco(payload.tco_input)
    record = payload.model_dump()
    record["tco_breakdown"] = breakdown.model_dump()
    return repo.save(record)


@router.get("/inspections/{inspection_id}")
def fetch_inspection(
    inspection_id: str,
    repo: InspectionRepository = Depends(get_inspection_repo),
) -> Dict[str, Any]:
    """Fetch a single saved inspection session by ID."""
    item = repo.get_by_id(inspection_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    return item


@router.delete("/inspections/{inspection_id}")
def remove_inspection(
    inspection_id: str,
    repo: InspectionRepository = Depends(get_inspection_repo),
) -> Dict[str, bool]:
    """Delete a saved inspection session by ID."""
    deleted = repo.delete(inspection_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Inspection not found")
    return {"deleted": True}
