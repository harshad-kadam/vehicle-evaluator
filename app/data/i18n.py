from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

from app.data.checklists import CHECKLIST_STEPS, PHASES
from app.data.presets import VEHICLE_PRESETS
from app.models import ScanResult

LOCALES_DIR = Path(__file__).resolve().parent / "locales"
SUPPORTED_LANGUAGES = ["en", "hi", "mr", "ta", "te", "kn", "bn", "gu"]


@lru_cache(maxsize=16)
def load_locale(lang: str) -> Dict[str, Any]:
    """Load a locale JSON file, falling back cleanly to English."""
    code = lang if lang in SUPPORTED_LANGUAGES else "en"
    path = LOCALES_DIR / f"{code}.json"
    if not path.exists():
        path = LOCALES_DIR / "en.json"
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def get_available_languages() -> List[Dict[str, str]]:
    """Return metadata for all 8 supported languages."""
    langs: List[Dict[str, str]] = []
    for code in SUPPORTED_LANGUAGES:
        data = load_locale(code)
        langs.append(data["meta"])
    return langs


def get_localized_bundle(lang: str) -> Dict[str, Any]:
    """Return full UI strings, presets, phases, and steps localized for the requested language."""
    locale = load_locale(lang)
    en_locale = load_locale("en")
    ui = {**en_locale["ui"], **locale.get("ui", {})}

    phases_out: List[Dict[str, Any]] = []
    for ph in PHASES:
        ph_id = ph["id"]
        ph_text = locale.get("phases", {}).get(ph_id) or en_locale["phases"][ph_id]
        phases_out.append(
            {
                **ph,
                "title": ph_text["title"],
                "desc": ph_text["desc"],
            }
        )

    steps_out: List[Dict[str, Any]] = []
    for st in CHECKLIST_STEPS:
        st_id = st["id"]
        st_text = locale.get("steps", {}).get(st_id) or en_locale["steps"][st_id]
        steps_out.append(
            {
                **st,
                "title": st_text["title"],
                "action": st_text["action"],
                "good": st_text["good"],
                "red_flag": st_text["red_flag"],
            }
        )

    presets_out: List[Dict[str, Any]] = []
    for pr in VEHICLE_PRESETS:
        presets_out.append(
            {
                **pr,
                "label": ui.get(pr["label_key"], pr["label_key"]),
            }
        )

    return {
        "language": locale["meta"],
        "available_languages": get_available_languages(),
        "ui": ui,
        "verdicts": locale.get("verdicts", en_locale["verdicts"]),
        "scan_texts": locale.get("scan_texts", en_locale.get("scan_texts", {})),
        "phases": phases_out,
        "steps": steps_out,
        "presets": presets_out,
    }


PART_LOCALE_KEY_MAP = {
    "sample_smoke": "scan_smoke_major",
    "sample_rust": "scan_rust_major",
    "sample_bumper": "scan_scuffs",
    "sample_fork": "scan_leak_minor",
}


def localize_scan_result(scan: ScanResult, lang: str) -> ScanResult:
    """Translate local CV / sample scan messages into the buyer's selected language."""
    if lang == "en" or lang not in SUPPORTED_LANGUAGES:
        return scan
    if scan.engine_used == "local_cv_plus_gemini":
        return scan

    locale = load_locale(lang)
    scan_texts = locale.get("scan_texts", {})
    steps_texts = locale.get("steps", {})
    if not scan_texts:
        return scan

    localized_parts = []
    localized_reasons: List[str] = []
    for part in scan.damaged_parts:
        part_copy = part.model_copy()
        mapped_id = PART_LOCALE_KEY_MAP.get(part.id, part.id)
        label_key = f"{mapped_id}_label"
        issue_key = f"{mapped_id}_issue"
        if part.id == "sample_tire" and "walk_tires" in steps_texts:
            part_copy.label = steps_texts["walk_tires"]["title"]
            part_copy.issue = steps_texts["walk_tires"]["red_flag"]
        else:
            if label_key in scan_texts:
                part_copy.label = scan_texts[label_key]
            if issue_key in scan_texts:
                part_copy.issue = scan_texts[issue_key]
        localized_parts.append(part_copy)
        if part_copy.severity == "major":
            localized_reasons.append(f"{part_copy.label}: {part_copy.issue}")

    if scan.has_major_problem:
        summary = scan_texts.get("summary_major", scan.summary_text)
    elif localized_parts:
        summary = scan_texts.get("summary_minor", scan.summary_text)
    else:
        summary = scan_texts.get("summary_clean", scan.summary_text)

    return scan.model_copy(
        update={
            "damaged_parts": localized_parts,
            "do_not_buy_reasons": localized_reasons or scan.do_not_buy_reasons,
            "summary_text": summary,
        }
    )
