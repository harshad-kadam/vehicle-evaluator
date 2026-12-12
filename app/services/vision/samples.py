from __future__ import annotations

from app.schemas.scan import DamagedPart, DetectedVehicleDetails, ScanResult


def get_sample_scan(sample_id: str, vehicle_type: str = "four_wheeler") -> ScanResult:
    """Return realistic built-in sample vehicle scan scenarios for instant testing."""
    _ = vehicle_type  # Samples reflect fixed canonical demo vehicles regardless of UI toggle
    if sample_id == "bad_car_smoke_rust":
        parts = [
            DamagedPart(
                id="sample_smoke",
                part="exhaust_engine",
                label="Engine & Exhaust Smoke",
                severity="major",
                issue="Heavy white/blue smoke coming from exhaust during cold start — worn piston rings or head gasket risk.",
                estimated_repair_inr=55000,
                source="sample",
                confidence=0.92,
            ),
            DamagedPart(
                id="sample_rust",
                part="chassis_underbody",
                label="Lower Door Sills & Floor Pan",
                severity="major",
                issue="Deep bubbling rust along lower sill and underbody — strong clue of flood exposure.",
                estimated_repair_inr=34000,
                source="sample",
                confidence=0.89,
            ),
            DamagedPart(
                id="sample_bumper",
                part="front_bumper",
                label="Front Bumper & Headlight",
                severity="minor",
                issue="Deep corner scrape and misaligned bumper gap.",
                estimated_repair_inr=5500,
                source="sample",
                confidence=0.85,
            ),
        ]
        return ScanResult(
            scan_id="sample-bad-car",
            engine_used="sample",
            overall_condition_score=18,
            has_major_problem=True,
            do_not_buy_alert=True,
            do_not_buy_reasons=[
                "Heavy white/blue smoke seen at cold start — engine rebuild could cost ₹50,000+.",
                "Deep structural rust underneath — likely water/flood damage.",
            ],
            summary_text=(
                "STOP: Major engine smoke & underbody rust detected in this video. "
                "Do NOT buy this car — walk away now before spending time on paperwork!"
            ),
            vehicle_details=DetectedVehicleDetails(
                vehicle_type_guess="4-Wheeler (Hatchback / Car)",
                body_style_guess="5-Door Hatchback (Silver / Grey)",
                dominant_color="Silver / Grey",
                registration_plate_hint="MH12 XX 4821 (Sample)",
                state_rto_hint="MH (Maharashtra)",
                odometer_hint="68,400 km",
                lighting_quality="Clear & well lit",
                frames_analyzed=8,
                audio_checked=True,
                engine_sound_status="Rough cold idle & metallic rattle",
                notes=["Sample test scenario showing an instant Do-Not-Buy dealbreaker."],
            ),
            damaged_parts=parts,
            total_scan_repair_inr=sum(p.estimated_repair_inr for p in parts),
            keyframe_thumbnails=[],
        )

    if sample_id == "minor_bike_wear":
        parts = [
            DamagedPart(
                id="sample_tire",
                part="rear_tire",
                label="Rear Tire & Chain Sprocket",
                severity="minor",
                issue="Tire tread looks shallow and chain looks dry/loose — normal wear item.",
                estimated_repair_inr=3200,
                source="sample",
                confidence=0.84,
            ),
            DamagedPart(
                id="sample_fork",
                part="front_fork",
                label="Front Fork Oil Seal",
                severity="minor",
                issue="Light oil ring visible on left fork tube.",
                estimated_repair_inr=1400,
                source="sample",
                confidence=0.79,
            ),
        ]
        return ScanResult(
            scan_id="sample-minor-bike",
            engine_used="sample",
            overall_condition_score=76,
            has_major_problem=False,
            do_not_buy_alert=False,
            do_not_buy_reasons=[],
            summary_text=(
                "No major problems found! Two normal wear items spotted (₹4,600 total). "
                "Complete the cold-start & test ride steps, then ask ₹4,600 off the asking price."
            ),
            vehicle_details=DetectedVehicleDetails(
                vehicle_type_guess="2-Wheeler (Commuter Motorcycle)",
                body_style_guess="150cc Commuter Motorcycle",
                dominant_color="Black",
                registration_plate_hint="KA05 XX 7719 (Sample)",
                state_rto_hint="KA (Karnataka)",
                odometer_hint="24,100 km",
                lighting_quality="Clear & well lit",
                frames_analyzed=8,
                audio_checked=True,
                engine_sound_status="Steady idle, slight chain noise",
                notes=["Sample motorcycle scan with minor negotiable wear."],
            ),
            damaged_parts=parts,
            total_scan_repair_inr=4600,
            keyframe_thumbnails=[],
        )

    return ScanResult(
        scan_id="sample-clean",
        engine_used="sample",
        overall_condition_score=94,
        has_major_problem=False,
        do_not_buy_alert=False,
        do_not_buy_reasons=[],
        summary_text=(
            "Vehicle scan looks very clean! Paint is even, no leaks or rust spotted, "
            "and engine sound is smooth. Continue with the stepwise checks below."
        ),
        vehicle_details=DetectedVehicleDetails(
            vehicle_type_guess="2-Wheeler (Scooter)",
            body_style_guess="Gearless Scooter",
            dominant_color="White",
            registration_plate_hint="TN09 XX 3104 (Sample)",
            state_rto_hint="TN (Tamil Nadu)",
            odometer_hint="14,500 km",
            lighting_quality="Clear & well lit",
            frames_analyzed=8,
            audio_checked=True,
            engine_sound_status="Smooth, quiet cold idle",
            notes=["Sample clean scooter scan ready for stepwise inspection."],
        ),
        damaged_parts=[],
        total_scan_repair_inr=0,
        keyframe_thumbnails=[],
    )
