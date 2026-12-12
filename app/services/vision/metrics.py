from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.schemas.scan import DamagedPart, DetectedVehicleDetails, ScanResult
from app.schemas.vehicle import INDIAN_STATE_CODES
from app.services.vision import detector as detector_mod
from app.services.vision.audio import interpret_audio_metrics


def classify_hsv_color(bgr_frame: np.ndarray) -> str:
    """Identify dominant vehicle body paint color, skipping deep shadows/rubber when possible."""
    h, w = bgr_frame.shape[:2]
    crop = bgr_frame[int(h * 0.18) : int(h * 0.78), int(w * 0.18) : int(w * 0.82)]
    if crop.size == 0:
        crop = bgr_frame

    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    bright_paint = hsv[hsv[:, 2] >= 68]
    pts = bright_paint if len(bright_paint) >= 0.25 * len(hsv) else hsv
    mean_h = float(np.median(pts[:, 0]))
    mean_s = float(np.median(pts[:, 1]))
    mean_v = float(np.median(pts[:, 2]))

    if mean_s < 38:
        if mean_v >= 175:
            return "White"
        if mean_v <= 68:
            return "Black"
        return "Silver / Grey"

    if mean_h < 10 or mean_h >= 170:
        return "Red"
    if 10 <= mean_h < 22:
        return "Orange / Brown"
    if 22 <= mean_h < 35:
        return "Yellow / Gold"
    if 35 <= mean_h < 85:
        return "Green"
    if 85 <= mean_h < 130:
        return "Blue"
    return "Maroon / Dark"


def _detect_primary_vehicles(frames: List[np.ndarray]) -> Dict[str, Any]:
    """Run COCO object detection on sampled frames and vote on 2W vs 4W identity."""
    det = detector_mod.get_yolox_detector()
    sample_indices = (
        sorted({int(i * (len(frames) - 1) / 5) for i in range(6)})
        if len(frames) > 6
        else list(range(len(frames)))
    )
    frame_boxes: Dict[int, Tuple[int, int, int, int]] = {}
    type_votes: Dict[str, float] = {"two_wheeler": 0.0, "four_wheeler": 0.0}
    best_type_conf: Dict[str, float] = {"two_wheeler": 0.0, "four_wheeler": 0.0}
    best_class_label: Dict[str, str] = {}
    detected_obj_best: Dict[str, float] = {}
    other_obj_best: Dict[str, float] = {}
    max_person_ratio = 0.0

    if det is not None:
        for idx in sample_indices:
            frame = frames[idx]
            ih, iw = frame.shape[:2]
            frame_area = max(1.0, float(ih * iw))
            veh_candidates: List[Tuple[float, Dict[str, Any]]] = []
            for obj in det.infer(frame):
                grp = obj["group"]
                sc = obj["score"]
                x, y, bw, bh = obj["bbox"]
                area_ratio = (bw * bh) / frame_area
                cx = (x + bw / 2.0) / max(1.0, float(iw))
                cy = (y + bh / 2.0) / max(1.0, float(ih))
                center_bonus = max(0.55, 1.15 - (abs(cx - 0.5) + abs(cy - 0.5)) * 0.6)

                if grp in ("four_wheeler", "two_wheeler"):
                    cls_weight = 0.72 if obj["label"] == "bicycle" else 1.0
                    priority = sc * (area_ratio ** 0.45) * center_bonus * cls_weight
                    veh_candidates.append((priority, obj))
                elif grp == "person":
                    max_person_ratio = max(max_person_ratio, area_ratio)
                elif sc >= 0.42:
                    other_obj_best[obj["label"]] = max(other_obj_best.get(obj["label"], 0.0), sc)

            if veh_candidates:
                veh_candidates.sort(key=lambda item: item[0], reverse=True)
                best_prio, best_obj = veh_candidates[0]
                grp = best_obj["group"]
                bx, by, bbw, bbh = best_obj["bbox"]
                frame_boxes[idx] = (bx, by, bbw, bbh)
                type_votes[grp] += best_prio
                if best_obj["score"] > best_type_conf[grp]:
                    best_type_conf[grp] = best_obj["score"]
                    best_class_label[grp] = best_obj["label"]
                lbl = best_obj["label"]
                detected_obj_best[lbl] = max(detected_obj_best.get(lbl, 0.0), best_obj["score"])

    detected_vehicle_type: Optional[str] = None
    detected_class_label: Optional[str] = None
    detection_confidence = 0.0
    if frame_boxes:
        if type_votes["four_wheeler"] >= type_votes["two_wheeler"] and type_votes["four_wheeler"] > 0:
            detected_vehicle_type = "four_wheeler"
        elif type_votes["two_wheeler"] > 0:
            detected_vehicle_type = "two_wheeler"
        if detected_vehicle_type:
            detection_confidence = best_type_conf[detected_vehicle_type]
            detected_class_label = best_class_label.get(detected_vehicle_type)

    vehicle_detected = bool(frame_boxes) or (not other_obj_best and max_person_ratio < 0.28)
    source_objs = detected_obj_best if frame_boxes else other_obj_best
    detected_objects = [
        f"{k} ({int(round(v * 100))}%)"
        for k, v in sorted(source_objs.items(), key=lambda kv: kv[1], reverse=True)[:4]
    ]

    return {
        "sample_indices": sample_indices,
        "frame_boxes": frame_boxes,
        "detected_vehicle_type": detected_vehicle_type,
        "detected_class_label": detected_class_label,
        "detection_confidence": detection_confidence,
        "vehicle_detected": vehicle_detected,
        "detected_objects": detected_objects,
    }


def _resolve_body_style(
    vehicle_detected: bool,
    detected_class_label: Optional[str],
    effective_vehicle_type: str,
) -> str:
    if not vehicle_detected:
        return "No Vehicle Detected"
    if detected_class_label in ("bus", "truck"):
        return "SUV / Van / Pickup"
    if detected_class_label == "car":
        return "Car / Hatchback / Sedan / SUV"
    if detected_class_label in ("motorcycle", "bicycle"):
        return "Scooter / Motorcycle"
    return "Scooter / Motorcycle" if effective_vehicle_type == "two_wheeler" else "Car / SUV"


def analyze_frames_local_cv(
    frames: List[np.ndarray],
    vehicle_type: str,
    fuel_type: str,
    audio_metrics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run local COCO vehicle detection + ROI-scoped OpenCV visual and audio inspection."""
    _ = fuel_type
    if not frames:
        return {
            "vehicle_detected": True,
            "detected_vehicle_type": None,
            "detected_class_label": None,
            "detection_confidence": 0.0,
            "detected_objects": [],
            "dominant_color": "Unknown",
            "lighting_quality": "No clear video frames",
            "avg_brightness": 0.0,
            "avg_sharpness": 0.0,
            "rust_ratio": 0.0,
            "rust_lower_ratio": 0.0,
            "max_tile_rust": 0.0,
            "smoke_ratio": 0.0,
            "leak_ratio": 0.0,
            "used_vehicle_roi": False,
            "scuff_score": 0.0,
            "panel_mismatch_score": 0.0,
            "vehicle_type_guess": vehicle_type,
            "body_style_guess": "2-Wheeler" if vehicle_type == "two_wheeler" else "4-Wheeler",
            "engine_sound_status": "Not checked",
            "audio_checked": False,
            "knock_detected": False,
            "rattle_detected": False,
        }

    det_info = _detect_primary_vehicles(frames)
    sample_indices = det_info["sample_indices"]
    frame_boxes = det_info["frame_boxes"]
    detected_vehicle_type = det_info["detected_vehicle_type"]
    effective_vehicle_type = detected_vehicle_type or vehicle_type

    rust_ratios: List[float] = []
    rust_lower_ratios: List[float] = []
    max_tile_rust_vals: List[float] = []
    smoke_ratios: List[float] = []
    leak_ratios: List[float] = []
    scuff_scores: List[float] = []
    panel_hues: List[float] = []
    brightness_vals: List[float] = []
    sharpness_vals: List[float] = []
    colors: List[str] = []
    fallback_box = next(iter(frame_boxes.values()), None)

    for idx, frame in enumerate(frames):
        ih, iw = frame.shape[:2]
        box = frame_boxes.get(idx) or (fallback_box if idx not in sample_indices else None)
        if box is not None:
            bx, by, bbw, bbh = box
            crop = frame[max(0, by) : min(ih, by + bbh), max(0, bx) : min(iw, bx + bbw)]
            roi = cv2.resize(crop if crop.size else frame, (320, 240))
            has_roi = True
        else:
            roi = cv2.resize(frame, (320, 240))
            has_roi = False

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)

        colors.append(classify_hsv_color(roi))
        brightness_vals.append(float(np.mean(hsv[:, :, 2])))
        sharpness_vals.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))

        rust_mask = (
            (hsv[:, :, 0] >= 4)
            & (hsv[:, :, 0] <= 23)
            & (hsv[:, :, 1] >= 80)
            & (hsv[:, :, 2] >= 35)
            & (hsv[:, :, 2] <= 188)
        )
        rust_ratios.append(float(np.mean(rust_mask)))

        inner_lower = rust_mask[100:228, 32:288]
        rust_lower_ratios.append(float(np.mean(inner_lower)) if inner_lower.size else 0.0)
        tile_max = max(
            (
                float(np.mean(rust_mask[r0 : r0 + 40, c0 : c0 + 40]))
                for r0 in range(100, 190, 20)
                for c0 in range(32, 249, 20)
            ),
            default=0.0,
        )
        max_tile_rust_vals.append(tile_max)

        full_resized = cv2.resize(frame, (320, 240))
        fhsv = cv2.cvtColor(full_resized, cv2.COLOR_BGR2HSV)
        fgray = cv2.cvtColor(full_resized, cv2.COLOR_BGR2GRAY)
        y_start = 60 if has_roi else 0
        smoke_zone_hsv = fhsv[y_start:, :, :]
        smoke_zone_gray = fgray[y_start:, :]
        smoke_mask = (smoke_zone_hsv[:, :, 1] <= 24) & (smoke_zone_hsv[:, :, 2] >= 205)
        blur_diff = cv2.absdiff(smoke_zone_gray, cv2.GaussianBlur(smoke_zone_gray, (15, 15), 0))
        smoke_ratios.append(float(np.mean(smoke_mask & (blur_diff < 12))))

        if has_roi and box is not None:
            bx, by, bbw, bbh = box
            uy1 = max(0, by + bbh - max(10, int(bbh * 0.08)))
            uy2 = min(ih, by + bbh + max(12, int(bbh * 0.10)))
            ux1 = max(0, bx + int(bbw * 0.10))
            ux2 = min(iw, bx + bbw - int(bbw * 0.10))
            under = frame[uy1:uy2, ux1:ux2]
            if under.size > 0:
                ugray = cv2.cvtColor(under, cv2.COLOR_BGR2GRAY)
                uhsv = cv2.cvtColor(under, cv2.COLOR_BGR2HSV)
                leak_ratios.append(float(np.mean((ugray < 26) & (uhsv[:, :, 1] < 45))))
            else:
                leak_ratios.append(0.0)
        else:
            bottom_gray = gray[int(240 * 0.70) :, :]
            bottom_sat = hsv[int(240 * 0.70) :, :, 1]
            leak_ratios.append(float(np.mean((bottom_gray < 34) & (bottom_sat < 50))))

        center_gray = gray[45:195, 45:275]
        scuff_scores.append(float(np.mean(cv2.Canny(center_gray, 90, 200) > 0)))

        center_hsv = hsv[50:190, 60:260]
        if float(np.median(center_hsv[:, :, 1])) > 35:
            panel_hues.append(float(np.median(center_hsv[:, :, 0])))

    avg_brightness = float(np.mean(brightness_vals))
    avg_sharpness = float(np.mean(sharpness_vals))
    if avg_brightness < 55:
        lighting = "Too dark — retake in daylight"
    elif avg_sharpness < 35:
        lighting = "Blurry — hold phone steadier"
    else:
        lighting = "Clear & well lit"

    dominant_color = max(set(colors), key=colors.count) if colors else "Unknown"
    hue_spread = (max(panel_hues) - min(panel_hues)) if len(panel_hues) >= 2 else 0.0

    temporal_plume = 0.0
    if len(frames) >= 2:
        prev_g = cv2.cvtColor(cv2.resize(frames[0], (160, 120)), cv2.COLOR_BGR2GRAY)
        diffs = []
        for f in frames[1:]:
            cur_g = cv2.cvtColor(cv2.resize(f, (160, 120)), cv2.COLOR_BGR2GRAY)
            diffs.append(float(np.mean(cv2.absdiff(prev_g, cur_g) > 25)))
            prev_g = cur_g
        temporal_plume = max(diffs) if diffs else 0.0

    audio_checked, knock_detected, rattle_detected, sound_status = interpret_audio_metrics(audio_metrics)
    body_style_guess = _resolve_body_style(
        det_info["vehicle_detected"], det_info["detected_class_label"], effective_vehicle_type
    )

    return {
        "vehicle_detected": det_info["vehicle_detected"],
        "detected_vehicle_type": detected_vehicle_type,
        "detected_class_label": det_info["detected_class_label"],
        "detection_confidence": det_info["detection_confidence"],
        "detected_objects": det_info["detected_objects"],
        "dominant_color": dominant_color,
        "lighting_quality": lighting,
        "avg_brightness": avg_brightness,
        "avg_sharpness": avg_sharpness,
        "rust_ratio": float(np.percentile(rust_ratios, 85)),
        "rust_lower_ratio": float(np.percentile(rust_lower_ratios, 85)),
        "max_tile_rust": float(np.max(max_tile_rust_vals)) if max_tile_rust_vals else 0.0,
        "smoke_ratio": float(np.percentile(smoke_ratios, 85)),
        "temporal_plume": temporal_plume,
        "leak_ratio": float(np.percentile(leak_ratios, 85)),
        "used_vehicle_roi": bool(frame_boxes),
        "scuff_score": float(np.percentile(scuff_scores, 85)),
        "panel_mismatch_score": float(hue_spread),
        "vehicle_type_guess": effective_vehicle_type,
        "body_style_guess": body_style_guess,
        "engine_sound_status": sound_status,
        "audio_checked": audio_checked,
        "knock_detected": knock_detected,
        "rattle_detected": rattle_detected,
    }


def _extract_plate_and_state(plate_hint: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    clean_plate = plate_hint.upper().strip() if plate_hint else None
    if not clean_plate:
        return None, None
    match = re.match(r"^([A-Z]{2})", re.sub(r"[^A-Z0-9]", "", clean_plate))
    if match and match.group(1) in INDIAN_STATE_CODES:
        return clean_plate, f"{match.group(1)} ({INDIAN_STATE_CODES[match.group(1)]})"
    return clean_plate, None


def build_findings_from_metrics(
    metrics: Dict[str, Any],
    vehicle_type: str,
    fuel_type: str,
    frames_count: int,
    thumbnails: List[str],
    user_notes: str = "",
    plate_hint: Optional[str] = None,
    odometer_hint: Optional[str] = None,
) -> ScanResult:
    """Translate CV + audio metrics into buyer-friendly damaged parts & Do-Not-Buy alerts."""
    detected_vt = metrics.get("detected_vehicle_type")
    effective_vehicle_type = detected_vt or vehicle_type
    auto_corrected = bool(detected_vt and detected_vt != vehicle_type)
    vehicle_detected = bool(metrics.get("vehicle_detected", True))
    is_two_wheeler = effective_vehicle_type == "two_wheeler"
    clean_plate, state_hint = _extract_plate_and_state(plate_hint)

    analysis_metrics = {
        "vehicle_detected": vehicle_detected,
        "detected_objects": metrics.get("detected_objects", []),
        "detection_confidence_pct": int(round(float(metrics.get("detection_confidence", 0.0)) * 100)),
        "sharpness_score": round(float(metrics.get("avg_sharpness", 0.0)), 1),
        "brightness_score": round(float(metrics.get("avg_brightness", 0.0)), 1),
        "rust_peak_tile_pct": round(float(metrics.get("max_tile_rust", 0.0)) * 100, 1),
        "rust_lower_pct": round(float(metrics.get("rust_lower_ratio", 0.0)) * 100, 1),
        "smoke_haze_pct": round(float(metrics.get("smoke_ratio", 0.0)) * 100, 1),
        "underbody_stain_pct": round(float(metrics.get("leak_ratio", 0.0)) * 100, 1),
        "paint_hue_spread_deg": round(float(metrics.get("panel_mismatch_score", 0.0)), 1),
        "roi_cropped": bool(metrics.get("used_vehicle_roi")),
    }

    if not vehicle_detected:
        objs_str = ", ".join(metrics.get("detected_objects", [])) or "non-vehicle background"
        details = DetectedVehicleDetails(
            vehicle_type_guess="No Vehicle Detected",
            body_style_guess="No Vehicle Detected",
            dominant_color="Unknown",
            registration_plate_hint=clean_plate,
            state_rto_hint=state_hint,
            odometer_hint=odometer_hint or None,
            lighting_quality=metrics["lighting_quality"],
            frames_analyzed=frames_count,
            audio_checked=bool(metrics["audio_checked"]),
            engine_sound_status=metrics["engine_sound_status"],
            notes=[
                f"Detected non-vehicle objects ({objs_str}) — skipped vehicle defect scoring.",
                "Retake clearly framing the car or 2-wheeler in daylight.",
            ],
        )
        return ScanResult(
            scan_id=str(uuid.uuid4())[:10],
            engine_used="local_cv",
            overall_condition_score=0,
            vehicle_detected=False,
            requested_vehicle_type=vehicle_type,  # type: ignore[arg-type]
            detected_vehicle_type=None,
            vehicle_type_auto_corrected=False,
            detection_confidence=0.0,
            detected_objects=metrics.get("detected_objects", []),
            analysis_metrics=analysis_metrics,
            has_major_problem=False,
            do_not_buy_alert=False,
            do_not_buy_reasons=[],
            summary_text=(
                f"No car, scooter, or bike detected in uploaded photos/video "
                f"(spotted {objs_str}). Please capture clear photos/video of the vehicle."
            ),
            vehicle_details=details,
            damaged_parts=[],
            total_scan_repair_inr=0,
            keyframe_thumbnails=thumbnails,
        )

    damaged_parts: List[DamagedPart] = []
    do_not_buy_reasons: List[str] = []

    rust_ratio = metrics["rust_ratio"]
    rust_lower = metrics.get("rust_lower_ratio", 0.0)
    max_tile_rust = metrics.get("max_tile_rust", 0.0)
    smoke_ratio = metrics["smoke_ratio"]
    leak_ratio = metrics["leak_ratio"]
    scuff_score = metrics["scuff_score"]
    panel_mismatch = metrics["panel_mismatch_score"]
    used_roi = bool(metrics.get("used_vehicle_roi"))

    is_major_rust = (
        (max_tile_rust >= 0.55 and rust_lower >= 0.10) if used_roi else (rust_ratio >= 0.14)
    )
    is_minor_rust = (
        (max_tile_rust >= 0.28 and rust_lower >= 0.025) if used_roi else (rust_ratio >= 0.05)
    )
    if is_major_rust:
        damaged_parts.append(
            DamagedPart(
                id="scan_rust_major",
                part="chassis_underbody",
                label="Chassis / Frame & Lower Panels",
                severity="major",
                issue="Heavy rust / corrosion patches visible. Possible flood exposure or weak frame.",
                estimated_repair_inr=12000 if is_two_wheeler else 35000,
                source="auto_scan",
                confidence=0.84,
            )
        )
        do_not_buy_reasons.append(
            "Heavy rust spotted on frame or lower body panels — could be flood-damaged or structurally unsafe."
        )
    elif is_minor_rust:
        damaged_parts.append(
            DamagedPart(
                id="scan_rust_minor",
                part="exhaust_sills",
                label="Lower Body / Exhaust Area",
                severity="minor",
                issue="Surface rust spots visible on wheel arch, sill, or silencer area.",
                estimated_repair_inr=2500 if is_two_wheeler else 7500,
                source="auto_scan",
                confidence=0.76,
            )
        )

    if fuel_type != "ev" and smoke_ratio >= 0.32:
        damaged_parts.append(
            DamagedPart(
                id="scan_smoke_major",
                part="exhaust_engine",
                label="Engine & Exhaust Smoke",
                severity="major",
                issue="Thick white/grey smoke haze seen — sign of worn piston rings or head gasket failure.",
                estimated_repair_inr=18000 if is_two_wheeler else 55000,
                source="auto_scan",
                confidence=0.80,
            )
        )
        do_not_buy_reasons.append(
            "Heavy exhaust smoke detected — points to expensive engine overhaul or head gasket trouble."
        )

    leak_major_thresh = 0.25 if used_roi else 0.18
    leak_minor_thresh = 0.12 if used_roi else 0.08
    if leak_ratio >= leak_major_thresh:
        damaged_parts.append(
            DamagedPart(
                id="scan_leak_major",
                part="engine_underbody",
                label="Under-Engine / Oil Sump",
                severity="major",
                issue="Large dark oil or fluid puddle/leak visible underneath the vehicle.",
                estimated_repair_inr=6500 if is_two_wheeler else 22000,
                source="auto_scan",
                confidence=0.78,
            )
        )
        do_not_buy_reasons.append(
            "Major fluid or engine oil leak visible underneath — risky engine/gearbox seal damage."
        )
    elif leak_ratio >= leak_minor_thresh:
        damaged_parts.append(
            DamagedPart(
                id="scan_leak_minor",
                part="oil_seal",
                label="Oil Seal / Gasket Area",
                severity="minor",
                issue="Small dark wet patch below engine/fork — check gasket or fork oil seal.",
                estimated_repair_inr=1800 if is_two_wheeler else 4800,
                source="auto_scan",
                confidence=0.68,
            )
        )

    if panel_mismatch >= 28.0:
        damaged_parts.append(
            DamagedPart(
                id="scan_repaint",
                part="body_panels",
                label="Side Doors / Body Panels",
                severity="minor",
                issue="Uneven paint shade across panels — likely repainted after past dents or scrapes.",
                estimated_repair_inr=2500 if is_two_wheeler else 9500,
                source="auto_scan",
                confidence=0.70,
            )
        )

    scuff_thresh = 0.26 if used_roi else 0.19
    if scuff_score >= scuff_thresh:
        damaged_parts.append(
            DamagedPart(
                id="scan_scuffs",
                part="bumper_fairing",
                label="Bumpers / Fairing & Trim",
                severity="minor",
                issue="Visible scratches, scuff marks, or rough panel surface.",
                estimated_repair_inr=1500 if is_two_wheeler else 5500,
                source="auto_scan",
                confidence=0.69,
            )
        )

    if metrics.get("knock_detected"):
        damaged_parts.append(
            DamagedPart(
                id="scan_audio_knock",
                part="engine_internals",
                label="Engine Internals (Sound Check)",
                severity="major",
                issue="Sharp metallic knocking sound heard during start — serious internal engine wear.",
                estimated_repair_inr=16000 if is_two_wheeler else 65000,
                source="auto_scan",
                confidence=0.82,
            )
        )
        do_not_buy_reasons.append(
            "Engine knocking sound detected — internal bearing or piston damage is very expensive to fix."
        )
    elif metrics.get("rattle_detected"):
        damaged_parts.append(
            DamagedPart(
                id="scan_audio_rattle",
                part="timing_chain",
                label="Timing Chain / Tappets (Sound Check)",
                severity="minor",
                issue="High-pitched rattle heard — likely loose timing chain, tappets, or CVT belt wear.",
                estimated_repair_inr=3200 if is_two_wheeler else 9000,
                source="auto_scan",
                confidence=0.74,
            )
        )

    has_major = any(p.severity == "major" for p in damaged_parts)
    minor_count = sum(1 for p in damaged_parts if p.severity == "minor")
    major_count = sum(1 for p in damaged_parts if p.severity == "major")
    score = max(12, 100 - (major_count * 38) - (minor_count * 12))
    total_repair = sum(p.estimated_repair_inr for p in damaged_parts)

    notes = [
        f"Visual lighting: {metrics['lighting_quality']}",
        "Analyzed locally on Python OpenCV + YOLOX COCO detector (no cloud fee).",
    ]
    if auto_corrected:
        from_lbl = "2-Wheeler" if vehicle_type == "two_wheeler" else "4-Wheeler"
        to_lbl = "4-Wheeler" if effective_vehicle_type == "four_wheeler" else "2-Wheeler"
        notes.insert(0, f"Auto-corrected vehicle type from {from_lbl} to {to_lbl} based on uploaded media.")
    if user_notes.strip():
        notes.append(f"Your note: {user_notes.strip()}")

    if has_major:
        summary = (
            "STOP: Major problem found during vehicle scan. "
            "We strongly advise NOT buying this vehicle unless a trusted mechanic proves otherwise."
        )
    elif damaged_parts:
        summary = (
            f"Scan finished: {len(damaged_parts)} minor issue(s) found "
            f"(estimated ₹{total_repair:,} repair). Continue stepwise checks and negotiate the price down."
        )
    else:
        summary = (
            "Scan looks clean! No major rust, heavy smoke, or big leaks spotted. "
            "Continue with the cold-start and test drive checks below."
        )

    details = DetectedVehicleDetails(
        vehicle_type_guess="2-Wheeler (Scooter / Bike)" if is_two_wheeler else "4-Wheeler (Car / SUV)",
        body_style_guess=metrics["body_style_guess"],
        dominant_color=metrics["dominant_color"],
        registration_plate_hint=clean_plate,
        state_rto_hint=state_hint,
        odometer_hint=odometer_hint or None,
        lighting_quality=metrics["lighting_quality"],
        frames_analyzed=frames_count,
        audio_checked=bool(metrics["audio_checked"]),
        engine_sound_status=metrics["engine_sound_status"],
        notes=notes,
    )

    return ScanResult(
        scan_id=str(uuid.uuid4())[:10],
        engine_used="local_cv",
        overall_condition_score=score,
        vehicle_detected=True,
        requested_vehicle_type=vehicle_type,  # type: ignore[arg-type]
        detected_vehicle_type=detected_vt,  # type: ignore[arg-type]
        vehicle_type_auto_corrected=auto_corrected,
        detection_confidence=round(float(metrics.get("detection_confidence", 0.0)), 2),
        detected_objects=metrics.get("detected_objects", []),
        analysis_metrics=analysis_metrics,
        has_major_problem=has_major,
        do_not_buy_alert=has_major,
        do_not_buy_reasons=do_not_buy_reasons,
        summary_text=summary,
        vehicle_details=details,
        damaged_parts=damaged_parts,
        total_scan_repair_inr=total_repair,
        keyframe_thumbnails=thumbnails,
    )
