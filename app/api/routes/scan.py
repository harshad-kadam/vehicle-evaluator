from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile

from app.api.dependencies import get_app_settings
from app.core.config import Settings
from app.data.i18n import localize_scan_result
from app.schemas.scan import ScanResult
from app.services.vision import get_sample_scan, run_vehicle_scan

router = APIRouter(prefix="/scan", tags=["scan"])


@router.post("/analyze", response_model=ScanResult)
async def analyze_scan(
    video: Optional[UploadFile] = File(default=None),
    frames: Optional[List[UploadFile]] = File(default=None),
    audio: Optional[UploadFile] = File(default=None),
    audio_metrics_json: Optional[str] = Form(default=None),
    vehicle_type: str = Form(default="four_wheeler"),
    fuel_type: str = Form(default="petrol"),
    language: str = Form(default="en"),
    user_notes: str = Form(default=""),
    plate_hint: Optional[str] = Form(default=None),
    odometer_hint: Optional[str] = Form(default=None),
    gemini_api_key: Optional[str] = Form(default=None),
    x_gemini_api_key: Optional[str] = Header(default=None),
    settings: Settings = Depends(get_app_settings),
) -> ScanResult:
    """Analyze uploaded mobile video/photos and engine audio with upload-size safeguards."""
    max_video_bytes = settings.max_video_mb * 1024 * 1024
    max_image_bytes = settings.max_image_mb * 1024 * 1024

    video_bytes = await video.read() if video is not None else None
    if video_bytes and len(video_bytes) > max_video_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Video exceeds {settings.max_video_mb} MB upload limit.",
        )
    video_filename = video.filename if video and video.filename else "walkaround.mp4"

    frame_bytes_list: List[bytes] = []
    if frames:
        for item in frames[: settings.max_upload_frames]:
            raw = await item.read()
            if not raw:
                continue
            if len(raw) > max_image_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"Image exceeds {settings.max_image_mb} MB upload limit.",
                )
            frame_bytes_list.append(raw)

    wav_bytes = await audio.read() if audio is not None else None

    audio_metrics: Optional[Dict[str, Any]] = None
    if audio_metrics_json:
        try:
            audio_metrics = json.loads(audio_metrics_json)
        except json.JSONDecodeError:
            audio_metrics = None

    if not video_bytes and not frame_bytes_list:
        raise HTTPException(
            status_code=400,
            detail="Please attach a short walkaround video or at least one photo to scan.",
        )

    result = await run_vehicle_scan(
        video_bytes=video_bytes,
        video_filename=video_filename,
        frame_bytes_list=frame_bytes_list,
        wav_bytes=wav_bytes,
        audio_metrics=audio_metrics,
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        language=language,
        user_notes=user_notes,
        plate_hint=plate_hint,
        odometer_hint=odometer_hint,
        gemini_api_key=gemini_api_key or x_gemini_api_key,
    )
    return localize_scan_result(result, language)


@router.get("/sample/{sample_id}", response_model=ScanResult)
def sample_scan(
    sample_id: str,
    lang: str = Query("en"),
    vehicle_type: str = Query("four_wheeler"),
) -> ScanResult:
    """Return built-in clean, minor-wear, or major-dealbreaker sample vehicle scans."""
    if sample_id not in {"clean_scooter", "minor_bike_wear", "bad_car_smoke_rust"}:
        raise HTTPException(status_code=404, detail="Unknown sample scan id")
    result = get_sample_scan(sample_id, vehicle_type=vehicle_type)
    return localize_scan_result(result, lang)
