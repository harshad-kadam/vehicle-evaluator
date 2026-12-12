from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

from app.data.checklists import CHECKLIST_STEPS, PHASES
from app.data.presets import VEHICLE_PRESETS
from app.models import LinkAnalysisResult, ScanResult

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
        "manual_parts": locale.get("manual_parts", en_locale.get("manual_parts", {})),
        "scan_details": locale.get("scan_details", en_locale.get("scan_details", {})),
        "link_texts": locale.get("link_texts", en_locale.get("link_texts", {})),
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
    det = scan.vehicle_details.model_copy()
    if not det.canonical_details:
        vtype_canon = (
            "2-Wheeler (Scooter / Bike)"
            if "2-Wheeler" in det.vehicle_type_guess
            else "4-Wheeler (Car / SUV)"
            if "4-Wheeler" in det.vehicle_type_guess
            else det.vehicle_type_guess
        )
        det.canonical_details = {
            "vehicle_type_guess": vtype_canon,
            "dominant_color": det.dominant_color,
            "lighting_quality": det.lighting_quality,
            "engine_sound_status": det.engine_sound_status,
        }

    if lang == "en" or lang not in SUPPORTED_LANGUAGES:
        return scan.model_copy(update={"vehicle_details": det})
    if scan.engine_used == "local_cv_plus_gemini":
        return scan.model_copy(update={"vehicle_details": det})

    locale = load_locale(lang)
    scan_texts = locale.get("scan_texts", {})
    steps_texts = locale.get("steps", {})
    if not scan_texts:
        return scan.model_copy(update={"vehicle_details": det})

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

    det_map = locale.get("scan_details", {})
    c = det.canonical_details
    if c.get("vehicle_type_guess") in det_map:
        det.vehicle_type_guess = det_map[c["vehicle_type_guess"]]
    if c.get("dominant_color") in det_map:
        det.dominant_color = det_map[c["dominant_color"]]
    if c.get("lighting_quality") in det_map:
        det.lighting_quality = det_map[c["lighting_quality"]]
    if c.get("engine_sound_status") in det_map:
        det.engine_sound_status = det_map[c["engine_sound_status"]]

    return scan.model_copy(
        update={
            "vehicle_details": det,
            "damaged_parts": localized_parts,
            "do_not_buy_reasons": localized_reasons or scan.do_not_buy_reasons,
            "summary_text": summary,
        }
    )


def localize_link_result(res: LinkAnalysisResult, lang: str) -> LinkAnalysisResult:
    """Translate website link analysis tips, watchouts, and summary into target language."""
    if lang == "en" or lang not in SUPPORTED_LANGUAGES:
        return res

    locale = load_locale(lang)
    lt = locale.get("link_texts", {})
    if not lt:
        return res

    vehicle_label = res.vehicle_name or res.platform_name
    if res.fetch_status == "js_rendered_partial" and res.needs_manual_price_km:
        tmpl = lt.get("summary_js_partial")
    elif res.fetch_status == "blocked_or_offline_partial":
        tmpl = lt.get("summary_blocked")
    else:
        tmpl = lt.get("summary_full")

    summary = (
        tmpl.format(vehicle=vehicle_label, platform=res.platform_name)
        if tmpl
        else res.summary_text
    )

    tips = [lt.get(code, orig) for code, orig in zip(res.tip_codes, res.platform_tips)] or res.platform_tips
    watchouts = [
        lt.get(code, orig) for code, orig in zip(res.watchout_codes, res.model_watchouts)
    ] or res.model_watchouts

    return res.model_copy(
        update={
            "summary_text": summary,
            "platform_tips": tips,
            "model_watchouts": watchouts,
        }
    )
