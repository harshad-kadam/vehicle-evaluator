from __future__ import annotations

import base64
import io
import json
import os
import re
import tempfile
import threading
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import httpx
import numpy as np

from app.models import DamagedPart, DetectedVehicleDetails, ScanResult

COCO_CLASSES: Tuple[str, ...] = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
)
FOUR_WHEELER_COCO_IDS = {2, 5, 7}  # car, bus, truck
TWO_WHEELER_COCO_IDS = {1, 3}     # bicycle, motorcycle
YOLOX_MODEL_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "object_detection_yolox/object_detection_yolox_2022nov.onnx"
)
YOLOX_MODEL_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "models"
    / "object_detection_yolox_2022nov.onnx"
)
_YOLOX_LOCK = threading.Lock()
_YOLOX_INSTANCE: Optional["_YoloXVehicleDetector"] = None
_YOLOX_LOAD_TRIED = False


class _YoloXVehicleDetector:
    """Lightweight OpenCV DNN YOLOX-COCO detector for vehicles & scene validation."""

    def __init__(self, model_path: Path, conf_threshold: float = 0.35, nms_threshold: float = 0.45):
        self.net = cv2.dnn.readNet(str(model_path))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        self.input_size = (640, 640)
        self.conf_threshold = conf_threshold
        self.nms_threshold = nms_threshold
        grids, exp_strides = [], []
        for stride in (8, 16, 32):
            xv, yv = np.meshgrid(
                np.arange(self.input_size[1] // stride),
                np.arange(self.input_size[0] // stride),
            )
            grid = np.stack((xv, yv), 2).reshape(1, -1, 2)
            grids.append(grid)
            exp_strides.append(np.full((*grid.shape[:2], 1), stride))
        self.grids = np.concatenate(grids, 1)[0]
        self.expanded_strides = np.concatenate(exp_strides, 1)[0]

    def infer(self, bgr_frame: np.ndarray) -> List[Dict[str, Any]]:
        ih, iw = bgr_frame.shape[:2]
        if ih <= 0 or iw <= 0:
            return []
        rgb = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
        ratio = min(self.input_size[0] / ih, self.input_size[1] / iw)
        new_w, new_h = max(1, int(iw * ratio)), max(1, int(ih * ratio))
        padded = np.ones((self.input_size[0], self.input_size[1], 3), dtype=np.float32) * 114.0
        padded[:new_h, :new_w] = cv2.resize(rgb, (new_w, new_h)).astype(np.float32)
        blob = np.transpose(padded, (2, 0, 1))[np.newaxis, :, :, :]

        with _YOLOX_LOCK:
            self.net.setInput(blob)
            outs = self.net.forward(self.net.getUnconnectedOutLayersNames())

        dets = outs[0][0].copy()
        dets[:, :2] = (dets[:, :2] + self.grids) * self.expanded_strides
        dets[:, 2:4] = np.exp(np.clip(dets[:, 2:4], -20, 20)) * self.expanded_strides
        boxes_xywh = np.column_stack(
            [dets[:, 0] - dets[:, 2] / 2.0, dets[:, 1] - dets[:, 3] / 2.0, dets[:, 2], dets[:, 3]]
        )
        scores = dets[:, 4:5] * dets[:, 5:]
        max_scores = np.amax(scores, axis=1)
        max_idx = np.argmax(scores, axis=1)

        keep = cv2.dnn.NMSBoxesBatched(
            boxes_xywh.tolist(),
            max_scores.tolist(),
            max_idx.tolist(),
            self.conf_threshold,
            self.nms_threshold,
        )
        results: List[Dict[str, Any]] = []
        for k in keep:
            cid = int(max_idx[k])
            sc = float(max_scores[k])
            x, y, bw, bh = (boxes_xywh[k] / ratio).astype(int).tolist()
            x1 = max(0, x)
            y1 = max(0, y)
            x2 = min(iw, x + bw)
            y2 = min(ih, y + bh)
            if x2 <= x1 or y2 <= y1:
                continue
            label = COCO_CLASSES[cid] if cid < len(COCO_CLASSES) else f"class_{cid}"
            if cid in FOUR_WHEELER_COCO_IDS:
                group = "four_wheeler"
            elif cid in TWO_WHEELER_COCO_IDS:
                group = "two_wheeler"
            elif cid == 0:
                group = "person"
            else:
                group = "other"
            results.append(
                {
                    "class_id": cid,
                    "label": label,
                    "score": sc,
                    "bbox": [x1, y1, x2 - x1, y2 - y1],
                    "group": group,
                }
            )
        return results


def _get_yolox_detector() -> Optional[_YoloXVehicleDetector]:
    """Return cached local COCO YOLOX detector, downloading once if permitted."""
    global _YOLOX_INSTANCE, _YOLOX_LOAD_TRIED
    if _YOLOX_INSTANCE is not None:
        return _YOLOX_INSTANCE
    if _YOLOX_LOAD_TRIED:
        return None

    with _YOLOX_LOCK:
        if _YOLOX_INSTANCE is not None:
            return _YOLOX_INSTANCE
        if _YOLOX_LOAD_TRIED:
            return None
        _YOLOX_LOAD_TRIED = True
        try:
            if not YOLOX_MODEL_PATH.exists():
                if os.environ.get("GAADICHECK_OFFLINE_NO_DOWNLOAD") == "1":
                    return None
                YOLOX_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
                urllib.request.urlretrieve(YOLOX_MODEL_URL, str(YOLOX_MODEL_PATH))
            if YOLOX_MODEL_PATH.exists():
                _YOLOX_INSTANCE = _YoloXVehicleDetector(YOLOX_MODEL_PATH)
        except Exception:
            _YOLOX_INSTANCE = None
    return _YOLOX_INSTANCE

INDIAN_STATE_CODES: Dict[str, str] = {
    "MH": "Maharashtra",
    "DL": "Delhi",
    "KA": "Karnataka",
    "TN": "Tamil Nadu",
    "TS": "Telangana",
    "TG": "Telangana",
    "AP": "Andhra Pradesh",
    "GJ": "Gujarat",
    "WB": "West Bengal",
    "UP": "Uttar Pradesh",
    "RJ": "Rajasthan",
    "KL": "Kerala",
    "PB": "Punjab",
    "HR": "Haryana",
    "MP": "Madhya Pradesh",
    "BR": "Bihar",
    "OD": "Odisha",
    "GA": "Goa",
}

GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


def _classify_hsv_color(bgr_frame: np.ndarray) -> str:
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


def _encode_thumbnail(bgr_frame: np.ndarray, max_width: int = 260) -> str:
    """Encode a small JPEG data URI thumbnail for UI preview."""
    h, w = bgr_frame.shape[:2]
    if w > max_width and w > 0:
        scale = max_width / float(w)
        bgr_frame = cv2.resize(bgr_frame, (max_width, max(1, int(h * scale))))
    ok, buf = cv2.imencode(".jpg", bgr_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
    if not ok:
        return ""
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def extract_frames_from_video_bytes(
    video_bytes: bytes,
    filename: str = "upload.mp4",
    max_frames: int = 8,
) -> List[np.ndarray]:
    """Decode up to `max_frames` evenly spaced BGR frames from uploaded video bytes."""
    suffix = Path(filename).suffix or ".mp4"
    frames: List[np.ndarray] = []
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(video_bytes)
            tmp_path = tmp.name

        cap = cv2.VideoCapture(tmp_path)
        if not cap.isOpened():
            return frames

        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total > 0:
            step = max(1, total // max_frames)
            indices = list(range(0, total, step))[:max_frames]
            for idx in indices:
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, frame = cap.read()
                if ok and frame is not None:
                    frames.append(frame)
        else:
            count = 0
            while len(frames) < max_frames and count < 240:
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                if count % 10 == 0:
                    frames.append(frame)
                count += 1
        cap.release()
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return frames


def decode_image_bytes(image_bytes: bytes) -> Optional[np.ndarray]:
    """Decode JPEG/PNG/WebP image bytes into an OpenCV BGR array."""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    return frame


def analyze_audio_wav_bytes(wav_bytes: bytes) -> Tuple[bool, float, float, str]:
    """Analyze a PCM WAV clip for abnormal metallic engine knock / rattle."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            n_frames = wf.getnframes()
            raw = wf.readframes(min(n_frames, wf.getframerate() * 12))
    except Exception:
        return False, 0.0, 0.0, "Not checked"

    if not raw or sampwidth not in (1, 2):
        return False, 0.0, 0.0, "Not checked"

    if sampwidth == 2:
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0

    if n_channels > 1:
        samples = samples.reshape(-1, n_channels).mean(axis=1)
    if samples.size < 128:
        return False, 0.0, 0.0, "Not checked"

    rms = float(np.sqrt(np.mean(samples ** 2))) + 1e-6
    peak = float(np.max(np.abs(samples)))
    crest = peak / rms

    spectrum = np.abs(np.fft.rfft(samples))
    total_energy = float(np.sum(spectrum)) + 1e-6
    hf_energy = float(np.sum(spectrum[len(spectrum) // 2 :]))
    hf_ratio = hf_energy / total_energy

    if crest >= 5.8 and peak >= 0.45 and rms >= 0.06:
        return True, crest, hf_ratio, "knock_suspected"
    if hf_ratio >= 0.42 and rms >= 0.06:
        return True, crest, hf_ratio, "rattle_suspected"
    return True, crest, hf_ratio, "steady"


def _analyze_frames_local_cv(
    frames: List[np.ndarray],
    vehicle_type: str,
    fuel_type: str,
    audio_metrics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run local COCO vehicle detection + ROI-scoped OpenCV visual & audio inspection."""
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

    # Step 1: Run local COCO YOLOX object detection across up to 6 representative frames
    detector = _get_yolox_detector()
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

    if detector is not None:
        for idx in sample_indices:
            frame = frames[idx]
            ih, iw = frame.shape[:2]
            frame_area = max(1.0, float(ih * iw))
            objs = detector.infer(frame)
            veh_candidates: List[Tuple[float, Dict[str, Any]]] = []
            for obj in objs:
                grp = obj["group"]
                sc = obj["score"]
                x, y, bw, bh = obj["bbox"]
                area_ratio = (bw * bh) / frame_area
                cx = (x + bw / 2.0) / max(1.0, float(iw))
                cy = (y + bh / 2.0) / max(1.0, float(ih))
                center_bonus = max(0.55, 1.15 - (abs(cx - 0.5) + abs(cy - 0.5)) * 0.6)

                if grp in ("four_wheeler", "two_wheeler"):
                    # Prefer motorcycle/car over accidental background bicycle
                    cls_weight = 0.72 if obj["label"] == "bicycle" else 1.0
                    priority = sc * (area_ratio ** 0.45) * center_bonus * cls_weight
                    veh_candidates.append((priority, obj))
                elif grp == "person":
                    max_person_ratio = max(max_person_ratio, area_ratio)
                else:
                    if sc >= 0.42:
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

    # Reject obvious non-vehicle scenes (coffee cup / desk / room / portrait with zero vehicle detections)
    vehicle_detected = bool(frame_boxes) or (not other_obj_best and max_person_ratio < 0.28)
    if frame_boxes:
        detected_objects_list = [
            f"{k} ({int(round(v * 100))}%)"
            for k, v in sorted(detected_obj_best.items(), key=lambda kv: kv[1], reverse=True)[:4]
        ]
    else:
        detected_objects_list = [
            f"{k} ({int(round(v * 100))}%)"
            for k, v in sorted(other_obj_best.items(), key=lambda kv: kv[1], reverse=True)[:4]
        ]

    effective_vehicle_type = detected_vehicle_type or vehicle_type

    # Step 2: ROI-scoped condition checks (cropped to vehicle bounding box whenever detected)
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

        colors.append(_classify_hsv_color(roi))
        brightness_vals.append(float(np.mean(hsv[:, :, 2])))
        sharpness_vals.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))

        # Rust / iron-oxide hue range (H 4..23, clear orange-brown saturation, mid-dark value)
        rust_mask = (
            (hsv[:, :, 0] >= 4)
            & (hsv[:, :, 0] <= 23)
            & (hsv[:, :, 1] >= 80)
            & (hsv[:, :, 2] >= 35)
            & (hsv[:, :, 2] <= 188)
        )
        rust_ratios.append(float(np.mean(rust_mask)))

        # Interior lower-body rust density (catches wheel-arch / sill rust while avoiding side walls)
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

        # Diffuse bright low-saturation haze (smoke/steam plume); ignore upper sky strip when framed
        full_resized = cv2.resize(frame, (320, 240))
        fhsv = cv2.cvtColor(full_resized, cv2.COLOR_BGR2HSV)
        fgray = cv2.cvtColor(full_resized, cv2.COLOR_BGR2GRAY)
        y_start = 60 if has_roi else 0
        smoke_zone_hsv = fhsv[y_start:, :, :]
        smoke_zone_gray = fgray[y_start:, :]
        smoke_mask = (smoke_zone_hsv[:, :, 1] <= 24) & (smoke_zone_hsv[:, :, 2] >= 205)
        blur_diff = cv2.absdiff(smoke_zone_gray, cv2.GaussianBlur(smoke_zone_gray, (15, 15), 0))
        smooth_smoke_mask = smoke_mask & (blur_diff < 12)
        smoke_ratios.append(float(np.mean(smooth_smoke_mask)))

        # Dark glossy fluid stain below vehicle box (or bottom 30% in unboxed macro underbody views)
        if has_roi:
            bx, by, bbw, bbh = box
            uy1 = max(0, by + bbh - max(10, int(bbh * 0.08)))
            uy2 = min(ih, by + bbh + max(12, int(bbh * 0.10)))
            ux1 = max(0, bx + int(bbw * 0.10))
            ux2 = min(iw, bx + bbw - int(bbw * 0.10))
            under = frame[uy1:uy2, ux1:ux2]
            if under.size > 0:
                ugray = cv2.cvtColor(under, cv2.COLOR_BGR2GRAY)
                uhsv = cv2.cvtColor(under, cv2.COLOR_BGR2HSV)
                leak_mask = (ugray < 26) & (uhsv[:, :, 1] < 45)
                leak_ratios.append(float(np.mean(leak_mask)))
            else:
                leak_ratios.append(0.0)
        else:
            bottom_gray = gray[int(240 * 0.70) :, :]
            bottom_sat = hsv[int(240 * 0.70) :, :, 1]
            leak_mask = (bottom_gray < 34) & (bottom_sat < 50)
            leak_ratios.append(float(np.mean(leak_mask)))

        # Dense irregular scratch / dent edge patches inside center body region
        center_gray = gray[45:195, 45:275]
        edges = cv2.Canny(center_gray, 90, 200)
        scuff_scores.append(float(np.mean(edges > 0)))

        # Track median hue across frames to spot repainted mismatched panel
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

    # Motion/temporal smoke spike check across consecutive frames
    temporal_plume = 0.0
    if len(frames) >= 2:
        prev_g = cv2.cvtColor(cv2.resize(frames[0], (160, 120)), cv2.COLOR_BGR2GRAY)
        diffs: List[float] = []
        for f in frames[1:]:
            cur_g = cv2.cvtColor(cv2.resize(f, (160, 120)), cv2.COLOR_BGR2GRAY)
            diffs.append(float(np.mean(cv2.absdiff(prev_g, cur_g) > 25)))
            prev_g = cur_g
        temporal_plume = max(diffs) if diffs else 0.0

    audio_checked = False
    knock_detected = False
    rattle_detected = False
    engine_sound_status = "Not checked"
    if audio_metrics:
        audio_checked = bool(audio_metrics.get("checked", False))
        crest = float(audio_metrics.get("crest_factor", 0.0))
        hf_ratio = float(audio_metrics.get("high_freq_ratio", 0.0))
        rms = float(audio_metrics.get("rms", 0.0))
        status_flag = audio_metrics.get("status", "")
        if status_flag == "knock_suspected" or (crest >= 5.8 and rms >= 0.06):
            knock_detected = True
            engine_sound_status = "Knock / thumping sound detected"
        elif status_flag == "rattle_suspected" or (hf_ratio >= 0.42 and rms >= 0.06):
            rattle_detected = True
            engine_sound_status = "Metallic chain / valve rattle detected"
        elif audio_checked:
            engine_sound_status = "Normal steady engine/motor sound"

    if not vehicle_detected:
        body_style_guess = "No Vehicle Detected"
    elif detected_class_label in ("bus", "truck"):
        body_style_guess = "SUV / Van / Pickup"
    elif detected_class_label == "car":
        body_style_guess = "Car / Hatchback / Sedan / SUV"
    elif detected_class_label in ("motorcycle", "bicycle"):
        body_style_guess = "Scooter / Motorcycle"
    else:
        body_style_guess = (
            "Scooter / Motorcycle" if effective_vehicle_type == "two_wheeler" else "Car / SUV"
        )

    return {
        "vehicle_detected": vehicle_detected,
        "detected_vehicle_type": detected_vehicle_type,
        "detected_class_label": detected_class_label,
        "detection_confidence": detection_confidence,
        "detected_objects": detected_objects_list,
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
        "engine_sound_status": engine_sound_status,
        "audio_checked": audio_checked,
        "knock_detected": knock_detected,
        "rattle_detected": rattle_detected,
    }


def _build_findings_from_metrics(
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

    clean_plate = plate_hint.upper().strip() if plate_hint else None
    state_hint = None
    if clean_plate:
        m = re.match(r"^([A-Z]{2})", re.sub(r"[^A-Z0-9]", "", clean_plate))
        if m and m.group(1) in INDIAN_STATE_CODES:
            state_hint = f"{m.group(1)} ({INDIAN_STATE_CODES[m.group(1)]})"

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

    # 1. Rust / Structural Corrosion (cluster-verified inside real vehicle ROI; full-frame for macro close-ups)
    is_major_rust = (
        (max_tile_rust >= 0.55 and rust_lower >= 0.10)
        if used_roi
        else (rust_ratio >= 0.14)
    )
    is_minor_rust = (
        (max_tile_rust >= 0.28 and rust_lower >= 0.025)
        if used_roi
        else (rust_ratio >= 0.05)
    )
    if is_major_rust:
        repair = 12000 if is_two_wheeler else 35000
        damaged_parts.append(
            DamagedPart(
                id="scan_rust_major",
                part="chassis_underbody",
                label="Chassis / Frame & Lower Panels",
                severity="major",
                issue="Heavy rust / corrosion patches visible. Possible flood exposure or weak frame.",
                estimated_repair_inr=repair,
                source="auto_scan",
                confidence=0.84,
            )
        )
        do_not_buy_reasons.append(
            "Heavy rust spotted on frame or lower body panels — could be flood-damaged or structurally unsafe."
        )
    elif is_minor_rust:
        repair = 2500 if is_two_wheeler else 7500
        damaged_parts.append(
            DamagedPart(
                id="scan_rust_minor",
                part="exhaust_sills",
                label="Lower Body / Exhaust Area",
                severity="minor",
                issue="Surface rust spots visible on wheel arch, sill, or silencer area.",
                estimated_repair_inr=repair,
                source="auto_scan",
                confidence=0.76,
            )
        )

    # 2. Exhaust Smoke / Coolant Steam (only for ICE vehicles)
    if fuel_type != "ev" and smoke_ratio >= 0.32:
        repair = 18000 if is_two_wheeler else 55000
        damaged_parts.append(
            DamagedPart(
                id="scan_smoke_major",
                part="exhaust_engine",
                label="Engine & Exhaust Smoke",
                severity="major",
                issue="Thick white/grey smoke haze seen — sign of worn piston rings or head gasket failure.",
                estimated_repair_inr=repair,
                source="auto_scan",
                confidence=0.80,
            )
        )
        do_not_buy_reasons.append(
            "Heavy exhaust smoke detected — points to expensive engine overhaul or head gasket trouble."
        )

    # 3. Underbody Oil / Coolant Leak
    leak_major_thresh = 0.25 if used_roi else 0.18
    leak_minor_thresh = 0.12 if used_roi else 0.08
    if leak_ratio >= leak_major_thresh:
        repair = 6500 if is_two_wheeler else 22000
        damaged_parts.append(
            DamagedPart(
                id="scan_leak_major",
                part="engine_underbody",
                label="Under-Engine / Oil Sump",
                severity="major",
                issue="Large dark oil or fluid puddle/leak visible underneath the vehicle.",
                estimated_repair_inr=repair,
                source="auto_scan",
                confidence=0.78,
            )
        )
        do_not_buy_reasons.append(
            "Major fluid or engine oil leak visible underneath — risky engine/gearbox seal damage."
        )
    elif leak_ratio >= leak_minor_thresh:
        repair = 1800 if is_two_wheeler else 4800
        damaged_parts.append(
            DamagedPart(
                id="scan_leak_minor",
                part="oil_seal",
                label="Oil Seal / Gasket Area",
                severity="minor",
                issue="Small dark wet patch below engine/fork — check gasket or fork oil seal.",
                estimated_repair_inr=repair,
                source="auto_scan",
                confidence=0.68,
            )
        )

    # 4. Panel Paint Mismatch (hidden accident repair clue)
    if panel_mismatch >= 28.0:
        repair = 2500 if is_two_wheeler else 9500
        damaged_parts.append(
            DamagedPart(
                id="scan_repaint",
                part="body_panels",
                label="Side Doors / Body Panels",
                severity="minor",
                issue="Uneven paint shade across panels — likely repainted after past dents or scrapes.",
                estimated_repair_inr=repair,
                source="auto_scan",
                confidence=0.70,
            )
        )

    # 5. Surface Scuffs / Scratches (higher threshold inside real vehicle ROI to avoid grille/spokes noise)
    scuff_thresh = 0.26 if used_roi else 0.19
    if scuff_score >= scuff_thresh:
        repair = 1500 if is_two_wheeler else 5500
        damaged_parts.append(
            DamagedPart(
                id="scan_scuffs",
                part="bumper_fairing",
                label="Bumpers / Fairing & Trim",
                severity="minor",
                issue="Visible scratches, scuff marks, or rough panel surface.",
                estimated_repair_inr=repair,
                source="auto_scan",
                confidence=0.69,
            )
        )

    # 6. Audio Engine Knock / Rattle
    if metrics.get("knock_detected"):
        repair = 16000 if is_two_wheeler else 65000
        damaged_parts.append(
            DamagedPart(
                id="scan_audio_knock",
                part="engine_internals",
                label="Engine Internals (Sound Check)",
                severity="major",
                issue="Sharp metallic knocking sound heard during start — serious internal engine wear.",
                estimated_repair_inr=repair,
                source="auto_scan",
                confidence=0.82,
            )
        )
        do_not_buy_reasons.append(
            "Engine knocking sound detected — internal bearing or piston damage is very expensive to fix."
        )
    elif metrics.get("rattle_detected"):
        repair = 3200 if is_two_wheeler else 9000
        damaged_parts.append(
            DamagedPart(
                id="scan_audio_rattle",
                part="timing_chain",
                label="Timing Chain / Tappets (Sound Check)",
                severity="minor",
                issue="High-pitched rattle heard — likely loose timing chain, tappets, or CVT belt wear.",
                estimated_repair_inr=repair,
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
        notes.insert(
            0,
            f"Auto-corrected vehicle type from {from_lbl} to {to_lbl} based on uploaded media.",
        )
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


async def _optional_gemini_boost(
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
                return base_result
            data = resp.json()
            # Extract trailing model_output text from Interactions API response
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
    except Exception:
        return base_result

    # Merge Gemini AI insights onto local CV result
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
    if parsed.get("do_not_buy_reason") and parsed["do_not_buy_reason"] not in reasons:
        if has_major:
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
        detected_vehicle_type=final_vt if ai_vt in ("two_wheeler", "four_wheeler") else base_result.detected_vehicle_type,
        vehicle_type_auto_corrected=bool(ai_vehicle_detected and final_vt != vehicle_type),
        detection_confidence=max(base_result.detection_confidence, 0.9 if ai_vt in ("two_wheeler", "four_wheeler") else 0.0),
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


async def run_vehicle_scan(
    video_bytes: Optional[bytes] = None,
    video_filename: str = "walkaround.mp4",
    frame_bytes_list: Optional[List[bytes]] = None,
    wav_bytes: Optional[bytes] = None,
    audio_metrics: Optional[Dict[str, Any]] = None,
    vehicle_type: str = "four_wheeler",
    fuel_type: str = "petrol",
    language: str = "en",
    user_notes: str = "",
    plate_hint: Optional[str] = None,
    odometer_hint: Optional[str] = None,
    gemini_api_key: Optional[str] = None,
) -> ScanResult:
    """Analyze uploaded mobile video/frames + audio and return ScanResult."""
    frames: List[np.ndarray] = []
    photo_count = 0
    video_frame_count = 0
    if frame_bytes_list:
        for raw in frame_bytes_list[:10]:
            decoded = decode_image_bytes(raw)
            if decoded is not None:
                frames.append(decoded)
                photo_count += 1

    if video_bytes:
        video_frames = extract_frames_from_video_bytes(video_bytes, video_filename, max_frames=8)
        video_frame_count = len(video_frames)
        frames.extend(video_frames)

    frames = frames[:12]

    merged_audio = dict(audio_metrics or {})
    if wav_bytes:
        ok, crest, hf_ratio, status = analyze_audio_wav_bytes(wav_bytes)
        if ok:
            merged_audio = {
                "checked": True,
                "crest_factor": crest,
                "high_freq_ratio": hf_ratio,
                "rms": 0.12 if status != "steady" else 0.05,
                "status": status,
            }

    metrics = _analyze_frames_local_cv(
        frames=frames,
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        audio_metrics=merged_audio,
    )
    thumbs = [t for t in (_encode_thumbnail(f) for f in frames[:6]) if t]

    base_result = _build_findings_from_metrics(
        metrics=metrics,
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        frames_count=len(frames),
        thumbnails=thumbs,
        user_notes=user_notes,
        plate_hint=plate_hint,
        odometer_hint=odometer_hint,
    )
    if photo_count and video_frame_count:
        base_result.vehicle_details.notes.insert(
            0, f"Combined scan: {photo_count} photo(s) + {video_frame_count} video frame(s)."
        )
    elif photo_count:
        base_result.vehicle_details.notes.insert(0, f"Photo scan: {photo_count} photo(s) analyzed.")

    api_key = (gemini_api_key or os.environ.get("GEMINI_API_KEY") or "").strip()
    if api_key and frames:
        return await _optional_gemini_boost(
            frames=frames,
            base_result=base_result,
            language=language,
            vehicle_type=vehicle_type,
            fuel_type=fuel_type,
            api_key=api_key,
        )
    return base_result


def get_sample_scan(sample_id: str, vehicle_type: str = "four_wheeler") -> ScanResult:
    """Return realistic built-in sample vehicle scan scenarios for instant testing."""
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

    # Default: clean_scooter (always represents a clean 2-wheeler scooter demo)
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
