# GaadiCheck — 2nd Hand Vehicle Checker & Ownership Cost Calculator

A **mobile-first PWA + Mobile Website** powered by Python **FastAPI** for checking used 2-wheelers (scooters, bikes) and 4-wheelers (cars, SUVs, CNG, EVs) across India.

## Key Features
- **Mobile App + Mobile Website**: Installable PWA (`manifest.json` + offline Service Worker `sw.js`) plus optional Android wrapper (`capacitor.config.json`). Works offline in basement parking garages via `localStorage` and syncs to SQLite.
- **8 Indian Languages (Plain, Jargon-Free Buyer Terms)**: English, Hindi (`हिन्दी`), Marathi (`मराठी`), Tamil (`தமிழ்`), Telugu (`తెలుగు`), Kannada (`ಕನ್ನಡ`), Bengali (`বাংলা`), and Gujarati (`ગુજરાતી`).
- **Early Mobile Video & Sound Scan (Right After Setup)**:
  - Runs **100% free locally** using OpenCV + NumPy + audio impulse analysis (zero cloud API fees).
  - Summarizes **Detected Vehicle Details** and **Damaged Parts + Repair Estimate**.
  - Triggers an immediate **"STOP — Do NOT Buy This Vehicle"** alert right after the scan if heavy rust, exhaust smoke, major oil leak, or engine knocking is detected.
  - Optional free-tier Gemini API boost (`GEMINI_API_KEY` env var or Settings field) via Gemini Interactions API.
- **Reordered Phased Stepwise Wizard (Paperwork at the End)**:
  1. Setup & Mobile Video Scan
  2. Cold Walkaround & Exterior
  3. Key-On & Cold Start
  4. Stationary Controls & Cabin / Cockpit
  5. Short Test Ride / Test Drive
  6. **Paperwork & Ownership Transfer Guide (at the End)** — RC/Chassis match, Bank NOC/Hypothecation, Parivahan e-Challan, Insurance/PUC, and Form 29/30 transfer steps.
- **Single-Vehicle True Ownership Cost Calculator (INR ₹)**:
  - Auto-links scan & inspection repairs to **Target Offer Price** (`Asking − Repairs`), Day-1 Cash Needed, 1–7 Year Running Cost, Resale Value, **Net TCO**, **₹/month**, **₹/km**, and a clear **Buy / Negotiate / Walk Away** verdict.
  - Exportable **WhatsApp Summary** and **Print / Save PDF** report.

## Run Locally (Desktop & Phone on Same Wi-Fi)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Start server accessible on your local Wi-Fi network
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

- Open `http://localhost:8000` on your computer, or `http://<your-mac-ip>:8000` on your phone browser.
- On Android Chrome / iOS Safari, tap **Add to Home Screen** to install as a standalone mobile app.

## Optional Android APK Packaging (Capacitor)

```bash
npm install
npm run cap:add:android
npm run cap:sync
npm run cap:open:android
```

Point `capacitor.config.json` `server.url` to your hosted FastAPI URL (or bundle local API) before building the release APK.

## Run Automated Tests

```bash
.venv/bin/pytest -v
```
