from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas.scan import ScanResult
from app.schemas.vehicle import FuelType, StepStatus, VehicleType


class InspectionStepResult(BaseModel):
    """Recorded status for a single stepwise inspection action."""

    step_id: str
    phase_id: str
    status: StepStatus = "pending"
    repair_cost_inr: int = 0
    note: str = ""


class TCOInput(BaseModel):
    """Inputs for single-vehicle Indian ownership cost calculation."""

    vehicle_type: VehicleType = "four_wheeler"
    fuel_type: FuelType = "petrol"
    preset_id: Optional[str] = None
    vehicle_name: str = ""
    asking_price_inr: int = Field(default=450000, ge=0)
    negotiated_price_inr: Optional[int] = Field(default=None, ge=0)
    vehicle_age_years: int = Field(default=4, ge=0, le=25)
    odometer_km: int = Field(default=42000, ge=0)
    ownership_years: int = Field(default=3, ge=1, le=7)
    monthly_km: int = Field(default=800, ge=50, le=10000)
    mileage_km_per_unit: float = Field(default=16.0, gt=0.5, le=250.0)
    fuel_price_inr: float = Field(default=104.0, ge=1.0, le=300.0)
    annual_service_inr: int = Field(default=9000, ge=0)
    annual_insurance_inr: int = Field(default=11000, ge=0)
    first_year_insurance_inr: int = Field(default=12500, ge=0)
    rto_transfer_inr: int = Field(default=4500, ge=0)
    scan_repair_inr: int = Field(default=0, ge=0)
    checklist_repair_inr: int = Field(default=0, ge=0)
    extra_repair_buffer_inr: int = Field(default=0, ge=0)
    has_major_dealbreaker: bool = False
    dealbreaker_reasons: List[str] = Field(default_factory=list)
    language: str = "en"


class TCOBreakdown(BaseModel):
    """Calculated Indian ownership cost breakdown and buyer verdict."""

    asking_price_inr: int
    effective_purchase_price_inr: int
    immediate_repairs_inr: int
    target_offer_inr: int
    suggested_discount_inr: int
    rto_transfer_inr: int
    first_year_insurance_inr: int
    upfront_total_inr: int
    total_fuel_inr: int
    total_maintenance_inr: int
    total_ongoing_insurance_puc_inr: int
    ongoing_total_inr: int
    gross_spend_inr: int
    estimated_resale_inr: int
    net_tco_inr: int
    effective_monthly_inr: int
    cost_per_km_inr: float
    total_distance_km: int
    yearly_projection: List[Dict[str, Any]]
    verdict_code: Literal["buy", "negotiate", "walk_away"]
    verdict_reasons: List[str]


class InspectionSessionPayload(BaseModel):
    """Complete inspection + TCO session persisted locally and in SQLite."""

    id: str
    title: str
    language: str = "en"
    vehicle_type: VehicleType = "four_wheeler"
    fuel_type: FuelType = "petrol"
    preset_id: Optional[str] = None
    scan_result: Optional[ScanResult] = None
    step_results: Dict[str, InspectionStepResult] = Field(default_factory=dict)
    tco_input: TCOInput = Field(default_factory=TCOInput)
    tco_breakdown: Optional[TCOBreakdown] = None
    current_phase: str = "setup"
    updated_at: Optional[str] = None
