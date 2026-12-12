from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas.vehicle import DamageSeverity, VehicleType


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
