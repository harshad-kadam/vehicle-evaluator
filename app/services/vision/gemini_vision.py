from __future__ import annotations

import base64
import json
import logging
import uuid
from typing import Any, Dict, List

import cv2
import httpx
import numpy as np

from app.schemas.scan import DamagedPart, ScanResult

logger = logging.getLogger(__name__)

GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


async def optional_gemini_boost(
    frames: List[np.ndarray],
    base_result: ScanResult,
    language: str,
    vehicle_type: str,
    fuel_type: str,
    api_key: str,
) -> ScanResult:
    """Optionally enrich scan details & plain-language summary via Gemini Interactions API."""
    if not api_key or not frames:
        return base_result

    sampled = frames[:4]
    content_parts: List[Dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"You are helping an everyday Indian buyer check what looks like a {vehicle_type} ({fuel_type}), "
                "but verify carefully from the photos/frames whether it is actually a two_wheeler, four_wheeler, or not a vehicle at all. "
                f"Explain everything in very simple, jargon-free buyer language in language code '{language}'. "
                "Inspect these video frames carefully. Extract all visible vehicle details (detected_vehicle_type, "
                "body_style_guess, color, visible number plate/state, odometer if shown) and list any damaged parts "
                "(dents, scratches, rust, cracked lights, bald tires, leaks, smoke). "
                "Set has_major_problem=true if you see severe structural/accident damage, "
                "heavy exhaust smoke, severe rust, or flood clues."
            ),
        }
    ]
    for frame in sampled:
        h, w = frame.shape[:2]
        if w > 640:
            frame = cv2.resize(frame, (640, max(1, int(h * 640 / float(w)))))
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
        if ok:
            content_parts.append(
                {
                    "type": "image",
                    "data": base64.b64encode(buf.tobytes()).decode("ascii"),
                    "mime_type": "image/jpeg",
                }
            )

    schema = {
        "type": "object",
        "properties": {
            "vehicle_detected": {"type": "boolean"},
            "detected_vehicle_type": {"type": "string", "enum": ["two_wheeler", "four_wheeler", "unknown"]},
            "body_style_guess": {"type": "string"},
            "dominant_color": {"type": "string"},
            "registration_plate_hint": {"type": "string"},
            "odometer_hint": {"type": "string"},
            "has_major_problem": {"type": "boolean"},
            "do_not_buy_reason": {"type": "string"},
            "summary_text": {"type": "string"},
            "damaged_parts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "part": {"type": "string"},
                        "label": {"type": "string"},
                        "severity": {"type": "string", "enum": ["minor", "major"]},
                        "issue": {"type": "string"},
                        "estimated_repair_inr": {"type": "integer"},
                    },
                    "required": ["part", "label", "severity", "issue", "estimated_repair_inr"],
                },
            },
        },
        "required": ["body_style_guess", "has_major_problem", "summary_text", "damaged_parts"],
    }

    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(
                GEMINI_INTERACTIONS_URL,
                headers={
                    "x-goog-api-key": api_key,
                    "Content-Type": "application/json",
                    "Api-Revision": "2026-05-20",
                },
                json={
                    "model": "gemini-4-hydrogen",
                    "input": content_parts,
                    "response_format": {
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": schema,
                    },
                },
            )
            if resp.status_code != 200:
                logger.warning("Gemini API returned HTTP %s; using local CV scan", resp.status_code)
                return base_result
            data = resp.json()
            text_out = ""
            for step in reversed(data.get("steps", [])):
                if step.get("type") == "model_output":
                    for item in step.get("content", []):
                        if item.get("type") == "text" and item.get("text"):
                            text_out = item["text"]
                            break
                if text_out:
                    break
            if not text_out:
                return base_result
            parsed = json.loads(text_out)
    except Exception as exc:
        logger.warning("Optional Gemini Vision enrichment failed gracefully: %s", exc)
        return base_result

    merged_parts = list(base_result.damaged_parts)
    existing_keys = {p.part for p in merged_parts}
    for idx, item in enumerate(parsed.get("damaged_parts", [])):
        part_key = item.get("part") or f"ai_part_{idx}"
        if part_key not in existing_keys:
            merged_parts.append(
                DamagedPart(
                    id=f"gemini_{idx}_{uuid.uuid4().hex[:4]}",
                    part=part_key,
                    label=item.get("label", part_key),
                    severity="major" if item.get("severity") == "major" else "minor",
                    issue=item.get("issue", ""),
                    estimated_repair_inr=max(0, int(item.get("estimated_repair_inr", 0))),
                    source="gemini",
                    confidence=0.86,
                )
            )
            existing_keys.add(part_key)

    details = base_result.vehicle_details
    ai_vt = parsed.get("detected_vehicle_type")
    final_vt = base_result.detected_vehicle_type or vehicle_type
    if ai_vt in ("two_wheeler", "four_wheeler"):
        final_vt = ai_vt
        details.vehicle_type_guess = (
            "2-Wheeler (Scooter / Bike)" if ai_vt == "two_wheeler" else "4-Wheeler (Car / SUV)"
        )
    if parsed.get("body_style_guess"):
        details.body_style_guess = parsed["body_style_guess"]
    if parsed.get("dominant_color"):
        details.dominant_color = parsed["dominant_color"]
    if parsed.get("registration_plate_hint"):
        details.registration_plate_hint = parsed["registration_plate_hint"]
    if parsed.get("odometer_hint"):
        details.odometer_hint = parsed["odometer_hint"]
    details.notes.append("Enriched with optional Gemini Vision analysis.")

    ai_vehicle_detected = parsed.get("vehicle_detected", base_result.vehicle_detected)
    has_major = base_result.has_major_problem or bool(parsed.get("has_major_problem"))
    reasons = list(base_result.do_not_buy_reasons)
    if parsed.get("do_not_buy_reason") and parsed["do_not_buy_reason"] not in reasons and has_major:
        reasons.append(parsed["do_not_buy_reason"])

    total_repair = sum(p.estimated_repair_inr for p in merged_parts)
    major_cnt = sum(1 for p in merged_parts if p.severity == "major")
    minor_cnt = sum(1 for p in merged_parts if p.severity == "minor")
    score = max(10, 100 - major_cnt * 38 - minor_cnt * 12) if ai_vehicle_detected else 0

    return ScanResult(
        scan_id=base_result.scan_id,
        engine_used="local_cv_plus_gemini",
        overall_condition_score=score,
        vehicle_detected=bool(ai_vehicle_detected),
        requested_vehicle_type=base_result.requested_vehicle_type,
        detected_vehicle_type=(
            final_vt if ai_vt in ("two_wheeler", "four_wheeler") else base_result.detected_vehicle_type
        ),
        vehicle_type_auto_corrected=bool(ai_vehicle_detected and final_vt != vehicle_type),
        detection_confidence=max(
            base_result.detection_confidence, 0.9 if ai_vt in ("two_wheeler", "four_wheeler") else 0.0
        ),
        detected_objects=base_result.detected_objects,
        analysis_metrics=base_result.analysis_metrics,
        has_major_problem=has_major,
        do_not_buy_alert=has_major,
        do_not_buy_reasons=reasons,
        summary_text=parsed.get("summary_text") or base_result.summary_text,
        vehicle_details=details,
        damaged_parts=merged_parts,
        total_scan_repair_inr=total_repair,
        keyframe_thumbnails=base_result.keyframe_thumbnails,
    )
