import asyncio
import io
import tempfile
import wave
from pathlib import Path

import cv2
import numpy as np

from app.data.i18n import SUPPORTED_LANGUAGES, localize_scan_result
from app.services.vision import analyze_audio_wav_bytes, get_sample_scan, run_vehicle_scan


def _encode_jpg(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


def test_clean_blue_frame_passes_without_dealbreaker():
    # Clean uniform blue vehicle surface (BGR: 190, 90, 30)
    img = np.full((240, 320, 3), (190, 90, 30), dtype=np.uint8)
    # Add subtle ground strip so bottom 30% isn't pitch black
    img[170:, :] = (160, 160, 160)

    res = asyncio.run(
        run_vehicle_scan(
            frame_bytes_list=[_encode_jpg(img)],
            vehicle_type="four_wheeler",
            fuel_type="petrol",
            plate_hint="KA05AB1234",
            odometer_hint="31000 km",
        )
    )
    assert res.has_major_problem is False
    assert res.do_not_buy_alert is False
    assert res.vehicle_details.dominant_color == "Blue"
    assert res.vehicle_details.state_rto_hint == "KA (Karnataka)"
    assert res.vehicle_details.frames_analyzed == 1
    assert len(res.keyframe_thumbnails) == 1


def test_heavy_rust_frame_triggers_do_not_buy():
    # Rust / iron-oxide color in OpenCV BGR ~ (20, 75, 165) -> HSV H ~ 11, S ~ 224, V ~ 165
    img = np.full((240, 320, 3), (160, 160, 160), dtype=np.uint8)
    img[40:200, 40:280] = (20, 75, 165)

    res = asyncio.run(
        run_vehicle_scan(
            frame_bytes_list=[_encode_jpg(img)],
            vehicle_type="four_wheeler",
            fuel_type="petrol",
        )
    )
    assert res.has_major_problem is True
    assert res.do_not_buy_alert is True
    assert any(p.part == "chassis_underbody" and p.severity == "major" for p in res.damaged_parts)
    assert res.total_scan_repair_inr > 0


def test_mp4_video_with_white_smoke_haze_triggers_do_not_buy():
    # Bright smooth diffuse white/grey smoke haze across frame (BGR ~ 225, 225, 225)
    frame = np.full((240, 320, 3), (225, 225, 225), dtype=np.uint8)
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
        video_path = Path(tmp.name)

    try:
        writer = cv2.VideoWriter(
            str(video_path),
            cv2.VideoWriter_fourcc(*"mp4v"),
            5.0,
            (320, 240),
        )
        for _ in range(6):
            writer.write(frame)
        writer.release()

        video_bytes = video_path.read_bytes()
        res = asyncio.run(
            run_vehicle_scan(
                video_bytes=video_bytes,
                video_filename="exhaust_test.mp4",
                vehicle_type="four_wheeler",
                fuel_type="petrol",
            )
        )
        assert res.vehicle_details.frames_analyzed >= 1
        assert res.has_major_problem is True
        assert res.do_not_buy_alert is True
        assert any(p.part == "exhaust_engine" for p in res.damaged_parts)
    finally:
        if video_path.exists():
            video_path.unlink()


def test_knocking_wav_audio_triggers_major_alert():
    sr = 8000
    t = np.linspace(0, 1.0, sr, endpoint=False)
    sig = 0.04 * np.sin(2 * np.pi * 120 * t)
    # Sharp metallic knock spikes -> high crest factor (> 7.5) and RMS >= 0.08
    for idx in range(200, sr, 1000):
        sig[idx : idx + 25] = 0.95
    pcm = np.clip(sig * 32767.0, -32767, 32767).astype(np.int16)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    ok, crest, _, status = analyze_audio_wav_bytes(buf.getvalue())
    assert ok is True
    assert crest >= 5.8
    assert status == "knock_suspected"

    clean_img = np.full((240, 320, 3), (180, 180, 180), dtype=np.uint8)
    res = asyncio.run(
        run_vehicle_scan(
            frame_bytes_list=[_encode_jpg(clean_img)],
            wav_bytes=buf.getvalue(),
            vehicle_type="two_wheeler",
            fuel_type="petrol",
        )
    )
    assert res.vehicle_details.audio_checked is True
    assert res.do_not_buy_alert is True
    assert any(p.part == "engine_internals" for p in res.damaged_parts)


def test_sample_scans_localize_across_all_8_languages():
    base = get_sample_scan("bad_car_smoke_rust")
    assert base.do_not_buy_alert is True
    for lang in SUPPORTED_LANGUAGES:
        loc = localize_scan_result(base, lang)
        assert loc.do_not_buy_alert is True
        assert loc.summary_text
        assert len(loc.damaged_parts) == 3
        if lang != "en":
            assert loc.summary_text != base.summary_text


def test_combined_photo_and_video_frames_analyzed_together():
    photo1 = np.full((240, 320, 3), (190, 90, 30), dtype=np.uint8)
    photo1[170:, :] = (160, 160, 160)
    photo2 = np.full((240, 320, 3), (190, 90, 30), dtype=np.uint8)
    photo2[170:, :] = (160, 160, 160)

    vid_frame = np.full((240, 320, 3), (190, 90, 30), dtype=np.uint8)
    vid_frame[170:, :] = (160, 160, 160)

    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
        vpath = Path(tmp.name)

    try:
        writer = cv2.VideoWriter(str(vpath), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (320, 240))
        for _ in range(4):
            writer.write(vid_frame)
        writer.release()

        res = asyncio.run(
            run_vehicle_scan(
                video_bytes=vpath.read_bytes(),
                video_filename="walk.mp4",
                frame_bytes_list=[_encode_jpg(photo1), _encode_jpg(photo2)],
                vehicle_type="four_wheeler",
                fuel_type="petrol",
            )
        )
        assert res.vehicle_details.frames_analyzed >= 3
        assert any("Combined scan" in n for n in res.vehicle_details.notes)
    finally:
        if vpath.exists():
            vpath.unlink()


def test_auto_switches_four_wheeler_when_car_uploaded_under_two_wheeler(monkeypatch):
    class _StubDetector:
        def infer(self, _frame):
            return [
                {
                    "class_id": 2,
                    "label": "car",
                    "score": 0.93,
                    "bbox": [40, 30, 240, 170],
                    "group": "four_wheeler",
                }
            ]

    monkeypatch.setattr("app.services.vision.detector.get_yolox_detector", lambda: _StubDetector())
    img = np.full((240, 320, 3), (170, 170, 170), dtype=np.uint8)
    res = asyncio.run(
        run_vehicle_scan(
            frame_bytes_list=[_encode_jpg(img)],
            vehicle_type="two_wheeler",
            fuel_type="petrol",
        )
    )
    assert res.vehicle_detected is True
    assert res.requested_vehicle_type == "two_wheeler"
    assert res.detected_vehicle_type == "four_wheeler"
    assert res.vehicle_type_auto_corrected is True
    assert "4-Wheeler" in res.vehicle_details.vehicle_type_guess
    assert res.detection_confidence >= 0.9
    assert "car (93%)" in res.detected_objects
    assert res.analysis_metrics["roi_cropped"] is True


def test_non_vehicle_scene_returns_retake_prompt_without_fake_damage(monkeypatch):
    class _StubNonVehicleDetector:
        def infer(self, _frame):
            return [
                {"class_id": 41, "label": "cup", "score": 0.91, "bbox": [60, 80, 70, 70], "group": "other"},
                {"class_id": 60, "label": "dining table", "score": 0.82, "bbox": [10, 100, 290, 120], "group": "other"},
            ]

    monkeypatch.setattr("app.services.vision.detector.get_yolox_detector", lambda: _StubNonVehicleDetector())
    # Brown wooden surface that would fool raw orange-brown HSV rust filter if unchecked
    wood = np.full((240, 320, 3), (35, 90, 165), dtype=np.uint8)
    res = asyncio.run(
        run_vehicle_scan(
            frame_bytes_list=[_encode_jpg(wood)],
            vehicle_type="four_wheeler",
            fuel_type="petrol",
        )
    )
    assert res.vehicle_detected is False
    assert res.do_not_buy_alert is False
    assert res.damaged_parts == []
    assert res.overall_condition_score == 0
    assert "cup" in res.summary_text.lower() or "no car" in res.summary_text.lower()
