import os
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.data.i18n import SUPPORTED_LANGUAGES
from app.main import app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CHECKER_DB_PATH", str(tmp_path / "test_inspections.db"))
    with TestClient(app) as tc:
        yield tc


def test_health_and_pwa_assets(client: TestClient):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/").status_code == 200
    manifest = client.get("/manifest.json")
    assert manifest.status_code == 200
    assert manifest.json()["short_name"] == "GaadiCheck"
    assert client.get("/sw.js").status_code == 200
    assert client.get("/static/icons/icon-192.png").status_code == 200


def test_config_all_8_languages_and_paperwork_at_end(client: TestClient):
    en_data = client.get("/api/config?lang=en").json()
    for lang in SUPPORTED_LANGUAGES:
        resp = client.get(f"/api/config?lang={lang}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["language"]["code"] == lang
        phases = data["phases"]
        # Scan is first (order 1) and paperwork_transfer is at the end (order 6)
        assert phases[0]["id"] == "video_scan"
        assert phases[-1]["id"] == "paperwork_transfer"
        assert phases[-1]["is_end_paperwork"] is True
        assert len(data["steps"]) == 24
        assert len(data["presets"]) == 7
        assert len(data["ui"]["transfer_steps"]) == 6
        assert set(data["ui"].keys()) == set(en_data["ui"].keys())
        assert set(data["manual_parts"].keys()) == set(en_data["manual_parts"].keys())
        assert set(data["scan_details"].keys()) == set(en_data["scan_details"].keys())
        assert set(data["link_texts"].keys()) == set(en_data["link_texts"].keys())
        if lang != "en":
            assert data["ui"]["adjust_usage_title"] != en_data["ui"]["adjust_usage_title"]
            assert data["manual_parts"]["tires_set"]["label"] != en_data["manual_parts"]["tires_set"]["label"]
            assert data["scan_details"]["Silver / Grey"] != en_data["scan_details"]["Silver / Grey"]
            assert data["link_texts"]["summary_full"] != en_data["link_texts"]["summary_full"]


def test_scan_analyze_endpoint_and_sample_endpoint(client: TestClient):
    img = np.full((240, 320, 3), (170, 170, 170), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok

    resp = client.post(
        "/api/scan/analyze",
        data={
            "vehicle_type": "four_wheeler",
            "fuel_type": "petrol",
            "language": "hi",
            "plate_hint": "MH12CD9012",
        },
        files=[("frames", ("front.jpg", buf.tobytes(), "image/jpeg"))],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["vehicle_details"]["state_rto_hint"] == "MH (Maharashtra)"
    assert body["vehicle_details"]["frames_analyzed"] == 1
    assert body["vehicle_details"]["dominant_color"] == "सिल्वर / ग्रे"
    assert body["vehicle_details"]["canonical_details"]["dominant_color"] == "Silver / Grey"

    sample = client.get("/api/scan/sample/bad_car_smoke_rust?lang=hi")
    assert sample.status_code == 200
    sbody = sample.json()
    assert sbody["do_not_buy_alert"] is True
    assert "रुकें" in sbody["summary_text"]
    assert sbody["vehicle_details"]["dominant_color"] == "सिल्वर / ग्रे"
    assert sbody["vehicle_details"]["canonical_details"]["dominant_color"] == "Silver / Grey"


def test_calculate_and_sqlite_inspection_crud(client: TestClient):
    calc = client.post(
        "/api/calculate",
        json={
            "vehicle_type": "two_wheeler",
            "fuel_type": "petrol",
            "asking_price_inr": 50000,
            "scan_repair_inr": 4000,
            "checklist_repair_inr": 1000,
        },
    )
    assert calc.status_code == 200
    assert calc.json()["target_offer_inr"] == 45000
    assert calc.json()["verdict_code"] == "negotiate"

    payload = {
        "id": "insp_test_1",
        "title": "2021 Honda Activa",
        "language": "mr",
        "vehicle_type": "two_wheeler",
        "fuel_type": "petrol",
        "preset_id": "scooter_petrol",
        "step_results": {
            "walk_tires": {
                "step_id": "walk_tires",
                "phase_id": "walkaround",
                "status": "minor",
                "repair_cost_inr": 2500,
                "note": "Rear tire worn",
            }
        },
        "tco_input": {
            "vehicle_type": "two_wheeler",
            "fuel_type": "petrol",
            "asking_price_inr": 48000,
            "checklist_repair_inr": 2500,
        },
    }
    saved = client.post("/api/inspections", json=payload)
    assert saved.status_code == 200
    assert saved.json()["tco_breakdown"]["target_offer_inr"] == 45500

    listed = client.get("/api/inspections")
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == "insp_test_1"

    fetched = client.get("/api/inspections/insp_test_1")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "2021 Honda Activa"

    deleted = client.delete("/api/inspections/insp_test_1")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.get("/api/inspections/insp_test_1").status_code == 404


def test_link_analyze_endpoint_validation_and_live_parsing(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    bad = client.post("/api/link/analyze", json={"url": "http://127.0.0.1:8000/test"})
    assert bad.status_code == 400

    async def fake_analyze_listing_url(url: str, pasted_text: str = "", language: str = "en", gemini_api_key=None):
        from app.link_analyzer import analyze_listing_from_parts
        return analyze_listing_from_parts(
            url=url,
            pasted_text=pasted_text,
            fetch_status="js_rendered_partial",
        )

    monkeypatch.setattr("app.main.analyze_listing_url", fake_analyze_listing_url)
    ok = client.post(
        "/api/link/analyze",
        json={
            "url": "https://www.marutisuzukitruevalue.com/buy-car/eeco-in-solapur-2019/b26020147230",
            "pasted_text": "₹ 3.90 Lakh · 51,000 km · CNG",
            "language": "en",
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["model"] == "Eeco"
    assert body["city"] == "Solapur"
    assert body["asking_price_inr"] == 390000
    assert body["fuel_type"] == "cng"

    mr_ok = client.post(
        "/api/link/analyze",
        json={
            "url": "https://www.marutisuzukitruevalue.com/buy-car/eeco-in-solapur-2019/b26020147230",
            "pasted_text": "₹ 3.90 Lakh · 51,000 km · CNG",
            "language": "mr",
        },
    )
    assert mr_ok.status_code == 200
    mr_body = mr_ok.json()
    assert mr_body["summary_text"] != body["summary_text"]
    assert mr_body["model_watchouts"] != body["model_watchouts"]
