# GaadiCheck — 2nd Hand Vehicle Checker & Ownership Cost Calculator

A **mobile-first PWA + Mobile Website** powered by Python **FastAPI**, **OpenCV DNN (YOLOX COCO)**, and **ES Modules** for evaluating used 2-wheelers (scooters, bikes) and 4-wheelers (cars, SUVs, CNG, EVs) across India.

## Project Structure

```text
├── app/
│   ├── main.py                      # FastAPI factory (`create_app`), request logging middleware & PWA routes
│   ├── core/
│   │   ├── config.py                # Centralized environment settings (`Settings`)
│   │   └── logging.py               # Structured logging configuration
│   ├── api/
│   │   ├── router.py                # Root `/api` router aggregation
│   │   ├── dependencies.py          # Shared DI dependencies
│   │   └── routes/                  # Modular route handlers (`health.py`, `config.py`, `scan.py`, `inspections.py`)
│   ├── schemas/                     # Pydantic v2 models (`vehicle.py`, `scan.py`, `inspection.py`)
│   ├── repositories/
│   │   └── inspection_repo.py       # SQLite repository (WAL mode, indexed queries)
│   ├── services/
│   │   ├── tco_service.py           # Indian TCO & buy/negotiate/walk-away calculator
│   │   └── vision/                  # Vehicle scanner package
│   │       ├── detector.py          # Local OpenCV DNN YOLOX-COCO car/bike detector
│   │       ├── metrics.py           # ROI-cropped color, rust, smoke, leak & repaint checks
│   │       ├── audio.py             # WAV/mic knock & rattle FFT analyzer
│   │       ├── media.py             # Image decoder & video keyframe extractor
│   │       ├── gemini_vision.py     # Optional Gemini Vision enrichment client
│   │       ├── samples.py           # Built-in clean/minor/major demo scenarios
│   │       └── scanner.py           # Orchestrator (`run_vehicle_scan`)
│   ├── data/
│   │   ├── checklists.py            # Phased inspection steps (paperwork placed at the end)
│   │   ├── presets.py               # Indian 2W & 4W vehicle presets
│   │   ├── i18n.py                  # Config & scan result localization
│   │   └── locales/                 # 8 Indian languages (`en`, `hi`, `mr`, `ta`, `te`, `kn`, `bn`, `gu`)
│   └── static/
│       ├── index.html
│       ├── styles.css
│       ├── manifest.json
│       ├── sw.js
│       └── js/                      # ES module frontend (`main.js`, `store.js`, `api.js`, `utils.js`, `views/*`)
├── tests/                           # Pytest suite (`test_api.py`, `test_scanner.py`, `test_tco.py`)
├── .env.example                     # Environment variable template
├── pyproject.toml                   # Project & pytest metadata
├── Dockerfile                       # Production container image with healthcheck
└── capacitor.config.json            # Optional Android/iOS wrapper
```

## Key Features
- **Mobile App + Offline PWA**: Works offline in basement parking garages via `localStorage` + `sw.js` and syncs to SQLite (`WAL` mode).
- **8 Indian Languages**: English, Hindi (`हिन्दी`), Marathi (`मराठी`), Tamil (`தமிழ்`), Telugu (`తెలుగు`), Kannada (`ಕನ್ನಡ`), Bengali (`বাংলা`), and Gujarati (`ગુજરાતી`).
- **Auto Vehicle-Type Detection & Real Photo/Video Scan**:
  - Local COCO YOLOX detector verifies cars vs. bikes/scooters, auto-switches mismatched vehicle types, rejects non-vehicle uploads, and isolates color/rust/leak analysis to the vehicle ROI.
  - Displays a live **What the Scan Checked** verification card and triggers instant **STOP — DO NOT BUY** banners on severe dealbreakers.
  - Optional free-tier Gemini API boost (`GEMINI_API_KEY` or Settings input).
- **Phased Stepwise Inspection (Paperwork at the End)** & **Indian TCO Calculator (`₹`)** with Asking vs. Target Offer comparison, WhatsApp summary export, and Print/PDF report.

## Run Locally

```bash
cp .env.example .env  # optional environment overrides
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

- Computer: `http://localhost:8000` | Mobile on same Wi-Fi: `http://<your-mac-ip>:8000`
- Extended diagnostics: `GET /api/health/details`

## Docker Deployment

```bash
docker build -t gaadicheck .
docker run -p 8000:8000 -v $(pwd)/data:/app/data gaadicheck
```

## Run Automated Tests

```bash
.venv/bin/pytest
```
