from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from app.core.config import get_settings
from app.schemas.scan import ScanResult
from app.services.vision.audio import analyze_audio_wav_bytes
from app.services.vision.gemini_vision import optional_gemini_boost
from app.services.vision.media import (
    decode_image_bytes,
    encode_thumbnail,
    extract_frames_from_video_bytes,
)
from app.services.vision.metrics import analyze_frames_local_cv, build_findings_from_metrics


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
    """Orchestrate vehicle photo/video frame extraction, audio check, COCO + CV analysis, and optional Gemini boost."""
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

    metrics = analyze_frames_local_cv(
        frames=frames,
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        audio_metrics=merged_audio,
    )
    thumbs = [t for t in (encode_thumbnail(f) for f in frames[:6]) if t]

    base_result = build_findings_from_metrics(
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

    api_key = (gemini_api_key or get_settings().gemini_api_key).strip()
    if api_key and frames:
        return await optional_gemini_boost(
            frames=frames,
            base_result=base_result,
            language=language,
            vehicle_type=vehicle_type,
            fuel_type=fuel_type,
            api_key=api_key,
        )
    return base_result
