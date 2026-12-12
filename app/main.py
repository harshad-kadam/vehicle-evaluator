from __future__ import annotations

from contextlib import asynccontextmanager
import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.data.i18n import get_localized_bundle, localize_link_result, localize_scan_result
from app.database import delete_inspection, get_inspection, init_db, list_inspections, save_inspection
from app.link_analyzer import analyze_listing_url
from app.models import (
    InspectionSessionPayload,
    LinkAnalysisRequest,
    LinkAnalysisResult,
    ScanResult,
    TCOBreakdown,
    TCOInput,
)
from app.scanner import get_sample_scan, run_vehicle_scan
from app.tco import calculate_tco

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(
    title="GaadiCheck — 2nd Hand Vehicle Checker & TCO Calculator",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/api/config")
def get_config(lang: str = Query("en")) -> Dict[str, Any]:
    return get_localized_bundle(lang)


@app.post("/api/scan/analyze", response_model=ScanResult)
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
) -> ScanResult:
    video_bytes = await video.read() if video is not None else None
    video_filename = video.filename if video and video.filename else "walkaround.mp4"

    frame_bytes_list: List[bytes] = []
    if frames:
        for item in frames[:10]:
            raw = await item.read()
            if raw:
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


@app.get("/api/scan/sample/{sample_id}", response_model=ScanResult)
def sample_scan(
    sample_id: str,
    lang: str = Query("en"),
    vehicle_type: str = Query("four_wheeler"),
) -> ScanResult:
    if sample_id not in {"clean_scooter", "minor_bike_wear", "bad_car_smoke_rust"}:
        raise HTTPException(status_code=404, detail="Unknown sample scan id")
    result = get_sample_scan(sample_id, vehicle_type=vehicle_type)
    return localize_scan_result(result, lang)


@app.post("/api/link/analyze", response_model=LinkAnalysisResult)
async def analyze_link_endpoint(
    payload: LinkAnalysisRequest,
    x_gemini_api_key: Optional[str] = Header(default=None),
) -> LinkAnalysisResult:
    result = await analyze_listing_url(
        url=payload.url,
        pasted_text=payload.pasted_text,
        language=payload.language,
        gemini_api_key=payload.gemini_api_key or x_gemini_api_key,
    )
    if result.fetch_status == "invalid_url":
        raise HTTPException(status_code=400, detail=result.summary_text)
    if result.photo_scan:
        result.photo_scan = localize_scan_result(result.photo_scan, payload.language)
    return localize_link_result(result, payload.language)


@app.post("/api/calculate", response_model=TCOBreakdown)
def calculate_endpoint(payload: TCOInput) -> TCOBreakdown:
    return calculate_tco(payload)


@app.get("/api/inspections")
def list_saved_inspections() -> List[Dict[str, Any]]:
    return list_inspections()


@app.post("/api/inspections")
def upsert_inspection(payload: InspectionSessionPayload) -> Dict[str, Any]:
    breakdown = calculate_tco(payload.tco_input)
    record = payload.model_dump()
    record["tco_breakdown"] = breakdown.model_dump()
    return save_inspection(record)


@app.get("/api/inspections/{inspection_id}")
def fetch_inspection(inspection_id: str) -> Dict[str, Any]:
    item = get_inspection(inspection_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    return item


@app.delete("/api/inspections/{inspection_id}")
def remove_inspection(inspection_id: str) -> Dict[str, bool]:
    deleted = delete_inspection(inspection_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Inspection not found")
    return {"deleted": True}


@app.get("/manifest.json")
def pwa_manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
def pwa_service_worker() -> FileResponse:
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
