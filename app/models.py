from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


VehicleType = Literal["two_wheeler", "four_wheeler"]
FuelType = Literal["petrol", "diesel", "cng", "ev"]
StepStatus = Literal["pending", "pass", "minor", "fail", "skip"]
DamageSeverity = Literal["minor", "major"]


class DamagedPart(BaseModel):
    """Single damaged or risky part detected during scan or tagged by user."""

    id: str
    part: str
    label: str
    severity: DamageSeverity = "minor"
    issue: str
    estimated_repair_inr: int = 0
    source: Literal["auto_scan", "manual_tag", "gemini", "sample"] = "auto_scan"
    confidence: float = 0.75


class DetectedVehicleDetails(BaseModel):
    """All observable vehicle details inferred from the mobile video/photo scan."""

    vehicle_type_guess: str = "unknown"
    body_style_guess: str = "Unknown"
    dominant_color: str = "Unknown"
    registration_plate_hint: Optional[str] = None
    state_rto_hint: Optional[str] = None
    odometer_hint: Optional[str] = None
    lighting_quality: str = "Good"
    frames_analyzed: int = 0
    audio_checked: bool = False
    engine_sound_status: str = "Not checked"
    notes: List[str] = Field(default_factory=list)
    canonical_details: Dict[str, str] = Field(default_factory=dict)


class ScanResult(BaseModel):
    """Full post-scan report returned right after the mobile video/camera scan."""

    scan_id: str
    engine_used: str = "local_cv"
    overall_condition_score: int = 100
    vehicle_detected: bool = True
    requested_vehicle_type: Optional[VehicleType] = None
    detected_vehicle_type: Optional[VehicleType] = None
    vehicle_type_auto_corrected: bool = False
    detection_confidence: float = 0.0
    detected_objects: List[str] = Field(default_factory=list)
    analysis_metrics: Dict[str, Any] = Field(default_factory=dict)
    has_major_problem: bool = False
    do_not_buy_alert: bool = False
    do_not_buy_reasons: List[str] = Field(default_factory=list)
    summary_text: str = ""
    vehicle_details: DetectedVehicleDetails = Field(default_factory=DetectedVehicleDetails)
    damaged_parts: List[DamagedPart] = Field(default_factory=list)
    total_scan_repair_inr: int = 0
    keyframe_thumbnails: List[str] = Field(default_factory=list)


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

