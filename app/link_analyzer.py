from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
from datetime import datetime
from html import unescape
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from app.models import LinkAnalysisResult, ScanResult
from app.scanner import run_vehicle_scan

CURRENT_YEAR = 2026

PLATFORM_RULES: List[Tuple[str, str, List[Tuple[str, str]]]] = [
    (
        "marutisuzukitruevalue.com",
        "Maruti Suzuki True Value",
        [
            ("tip_truevalue_1", "True Value is an OEM-backed dealer — ask for their printed 376-point inspection sheet & True Value Warranty card."),
            ("tip_truevalue_2", "Confirm whether RC transfer and insurance are included in the quoted price or charged extra."),
            ("tip_truevalue_3", "Note: True Value pages load price/km dynamically in browser — verify exact asking price & odometer below."),
        ],
    ),
    (
        "cars24.com",
        "Cars24",
        [
            ("tip_cars24_1", "Ask for the full Cars24 inspection report PDF & check tyre/clutch/AC ratings before booking."),
            ("tip_cars24_2", "Check if RC transfer fee & refurbishment fee are included or added at checkout."),
        ],
    ),
    (
        "spinny.com",
        "Spinny",
        [
            ("tip_spinny_1", "Check Spinny's 200-point report for repainted panels and verify 1-year warranty exclusions (clutch/battery/wear)."),
            ("tip_spinny_2", "Still do a cold start & speed-bump check during test drive."),
        ],
    ),
    (
        "cardekho.com",
        "CarDekho",
        [
            ("tip_cardekho_1", "Check whether the seller is a direct owner or local dealer, and verify service history at an authorized workshop."),
        ],
    ),
    (
        "carwale.com",
        "CarWale",
        [
            ("tip_carwale_1", "Verify if the listed price excludes RC transfer, insurance renewal, or dealer commission."),
        ],
    ),
    (
        "olx.in",
        "OLX India",
        [
            ("tip_olx_1", "Direct classifieds carry higher risk — never pay an advance token before meeting in daylight and checking RC + Chassis match."),
        ],
    ),
    (
        "bikewale.com",
        "BikeWale",
        [
            ("tip_bikewale_1", "Check cold-start sound, fork oil seals, and chain/sprocket life in person before finalizing."),
        ],
    ),
    (
        "bikedekho.com",
        "BikeDekho",
        [
            ("tip_bikedekho_1", "Confirm original RC, bank NOC (if financed), and two original keys from the seller."),
        ],
    ),
]

CITY_RTO_MAP: Dict[str, Tuple[str, str]] = {
    "solapur": ("Solapur", "MH13 (Maharashtra)"),
    "pune": ("Pune", "MH12 / MH14 (Maharashtra)"),
    "mumbai": ("Mumbai", "MH01 / MH02 / MH03 (Maharashtra)"),
    "thane": ("Thane", "MH04 (Maharashtra)"),
    "nagpur": ("Nagpur", "MH31 (Maharashtra)"),
    "nashik": ("Nashik", "MH15 (Maharashtra)"),
    "kolhapur": ("Kolhapur", "MH09 (Maharashtra)"),
    "aurangabad": ("Chh. Sambhajinagar", "MH20 (Maharashtra)"),
    "delhi": ("Delhi", "DL (Delhi)"),
    "new delhi": ("New Delhi", "DL (Delhi)"),
    "noida": ("Noida", "UP16 (Uttar Pradesh)"),
    "gurgaon": ("Gurugram", "HR26 (Haryana)"),
    "gurugram": ("Gurugram", "HR26 (Haryana)"),
    "faridabad": ("Faridabad", "HR51 (Haryana)"),
    "bengaluru": ("Bengaluru", "KA01-KA05 (Karnataka)"),
    "bangalore": ("Bengaluru", "KA01-KA05 (Karnataka)"),
    "mysore": ("Mysuru", "KA09 (Karnataka)"),
    "mysuru": ("Mysuru", "KA09 (Karnataka)"),
    "chennai": ("Chennai", "TN01-TN10 (Tamil Nadu)"),
    "coimbatore": ("Coimbatore", "TN37 / TN38 (Tamil Nadu)"),
    "madurai": ("Madurai", "TN58 / TN59 (Tamil Nadu)"),
    "hyderabad": ("Hyderabad", "TS09 / TS07 (Telangana)"),
    "vijayawada": ("Vijayawada", "AP16 (Andhra Pradesh)"),
    "visakhapatnam": ("Visakhapatnam", "AP31 (Andhra Pradesh)"),
    "ahmedabad": ("Ahmedabad", "GJ01 (Gujarat)"),
    "surat": ("Surat", "GJ05 (Gujarat)"),
    "vadodara": ("Vadodara", "GJ06 (Gujarat)"),
    "rajkot": ("Rajkot", "GJ03 (Gujarat)"),
    "kolkata": ("Kolkata", "WB01-WB08 (West Bengal)"),
    "jaipur": ("Jaipur", "RJ14 (Rajasthan)"),
    "indore": ("Indore", "MP09 (Madhya Pradesh)"),
    "bhopal": ("Bhopal", "MP04 (Madhya Pradesh)"),
    "lucknow": ("Lucknow", "UP32 (Uttar Pradesh)"),
    "kochi": ("Kochi", "KL07 (Kerala)"),
    "chandigarh": ("Chandigarh", "CH01 (Chandigarh)"),
}

# Indian popular car/bike profiles for smart slug extraction & buyer watchouts
MODEL_CATALOG: List[Dict[str, Any]] = [
    {
        "aliases": ["eeco"],
        "brand": "Maruti Suzuki",
        "model": "Eeco",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "hatchback_petrol",
        "base_new_price": 620000,
        "mileage_petrol": 16.0,
        "mileage_cng": 26.5,
        "annual_service_inr": 5500,
        "watchout_codes": ["wo_cng_rc", "wo_eeco_doors", "wo_eeco_diff", "wo_commercial_wear"],
        "watchouts": [
            "Check if CNG kit is factory S-CNG or aftermarket, and verify CNG endorsement + valid 3-year hydrotest on RC.",
            "Check rear sliding door rails/rollers and tailgate latch for heavy rattle or jammed tracks.",
            "Listen for rear differential / axle humming noise above 50 km/h (common on high-km Eecos).",
            "Check floor mat edges & rear wheel arches for taxi/cargo commercial wear or underbody rust.",
        ],
    },
    {
        "aliases": ["swift"],
        "brand": "Maruti Suzuki",
        "model": "Swift",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "hatchback_petrol",
        "base_new_price": 760000,
        "mileage_petrol": 18.0,
        "mileage_diesel": 22.0,
        "mileage_cng": 27.0,
        "annual_service_inr": 6500,
        "watchout_codes": ["wo_suspension_rack", "wo_clutch_amt", "wo_dent_sills"],
        "watchouts": [
            "Check front lower suspension arms & steering rack rattle over speed breakers.",
            "Test AMT/manual clutch smoothness in stop-and-go traffic (AMT actuator & clutch plate wear).",
            "Inspect rear hatch & lower door sills for hidden dent repairs.",
        ],
    },
    {
        "aliases": ["wagonr", "wagon r", "wagon-r"],
        "brand": "Maruti Suzuki",
        "model": "Wagon R",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "hatchback_petrol",
        "base_new_price": 650000,
        "mileage_petrol": 18.5,
        "mileage_cng": 28.0,
        "annual_service_inr": 5800,
        "watchout_codes": ["wo_commercial_wear", "wo_ac_idle"],
        "watchouts": [
            "Very popular for CNG/cab use — verify 1st/2nd owner history and pedal rubber wear vs odometer.",
            "Check AC cooling at idle and clutch release bearing noise.",
        ],
    },
    {
        "aliases": ["alto", "alto 800", "alto k10"],
        "brand": "Maruti Suzuki",
        "model": "Alto",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "hatchback_petrol",
        "base_new_price": 490000,
        "mileage_petrol": 19.5,
        "mileage_cng": 29.0,
        "annual_service_inr": 4800,
        "watchout_codes": ["wo_ac_idle", "wo_rust_lower"],
        "watchouts": [
            "Check gear linkage slop (1st/reverse engagement) and AC cooling on hot afternoon idle.",
            "Inspect lower radiator support and wheel wells for rust.",
        ],
    },
    {
        "aliases": ["baleno"],
        "brand": "Maruti Suzuki",
        "model": "Baleno",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "hatchback_petrol",
        "base_new_price": 850000,
        "mileage_petrol": 17.5,
        "mileage_cng": 26.5,
        "annual_service_inr": 7000,
        "watchout_codes": ["wo_steering_stiff", "wo_low_scrapes"],
        "watchouts": [
            "Inspect steering return-to-center (known steering column stiffness on some older Balenos).",
            "Check CVT/AMT smoothness and underbody scraping on front bumper lip.",
        ],
    },
    {
        "aliases": ["dzire", "swift dzire"],
        "brand": "Maruti Suzuki",
        "model": "Dzire",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "sedan_cng",
        "base_new_price": 840000,
        "mileage_petrol": 17.5,
        "mileage_cng": 26.5,
        "mileage_diesel": 22.0,
        "annual_service_inr": 7000,
        "watchout_codes": ["wo_commercial_wear", "wo_suspension_rack"],
        "watchouts": [
            "Heavily used in commercial fleet — verify private white-plate history from day 1 on mParivahan.",
            "Check rear suspension sag when loaded and clutch bite point.",
        ],
    },
    {
        "aliases": ["ertiga"],
        "brand": "Maruti Suzuki",
        "model": "Ertiga",
        "vehicle_type": "four_wheeler",
        "default_fuel": "cng",
        "preset_id": "sedan_cng",
        "base_new_price": 1150000,
        "mileage_petrol": 15.0,
        "mileage_cng": 24.0,
        "mileage_diesel": 20.0,
        "annual_service_inr": 8500,
        "watchout_codes": ["wo_odo_service", "wo_ac_idle"],
        "watchouts": [
            "High odometer tampering risk on 7-seaters — cross-check Maruti authorized service history by VIN.",
            "Check 2nd/3rd row AC blower cooling and rear shock absorber leaks.",
        ],
    },
    {
        "aliases": ["brezza", "vitara brezza"],
        "brand": "Maruti Suzuki",
        "model": "Brezza",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "suv_diesel",
        "base_new_price": 1080000,
        "mileage_petrol": 15.5,
        "mileage_diesel": 19.5,
        "annual_service_inr": 8500,
        "watchout_codes": ["wo_diesel_turbo", "wo_suspension_rack"],
        "watchouts": [
            "On older Diesel Brezza, verify turbo oil seals (no blue/black smoke under acceleration) & EGR/DPF health.",
            "Check front strut mounts over rough roads.",
        ],
    },
    {
        "aliases": ["creta"],
        "brand": "Hyundai",
        "model": "Creta",
        "vehicle_type": "four_wheeler",
        "default_fuel": "diesel",
        "preset_id": "suv_diesel",
        "base_new_price": 1500000,
        "mileage_petrol": 13.5,
        "mileage_diesel": 17.5,
        "annual_service_inr": 11500,
        "watchout_codes": ["wo_sunroof_leak", "wo_diesel_turbo"],
        "watchouts": [
            "Test panoramic sunroof drainage & motor operation (if equipped) for water leak stains on roof liner.",
            "Check clutch stiffness and injector/DPF warning lights on diesel variants.",
        ],
    },
    {
        "aliases": ["i20", "elite i20"],
        "brand": "Hyundai",
        "model": "i20",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "hatchback_petrol",
        "base_new_price": 890000,
        "mileage_petrol": 15.0,
        "mileage_diesel": 20.0,
        "annual_service_inr": 8000,
        "watchout_codes": ["wo_suspension_rack", "wo_ac_idle"],
        "watchouts": [
            "Check steering rack play/clunk on uneven roads and AC cooling efficiency at standstill.",
            "Inspect alloy rims & low-profile tyres for sidewall bulges.",
        ],
    },
    {
        "aliases": ["grand i10", "i10", "nios"],
        "brand": "Hyundai",
        "model": "Grand i10",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "hatchback_petrol",
        "base_new_price": 720000,
        "mileage_petrol": 16.0,
        "mileage_cng": 24.0,
        "annual_service_inr": 7200,
        "watchout_codes": ["wo_ac_idle", "wo_clutch_amt"],
        "watchouts": [
            "Check AC compressor noise & cooling, plus clutch slave cylinder smoothness.",
        ],
    },
    {
        "aliases": ["nexon"],
        "brand": "Tata",
        "model": "Nexon",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "suv_diesel",
        "base_new_price": 1120000,
        "mileage_petrol": 14.5,
        "mileage_diesel": 18.5,
        "mileage_ev": 7.2,
        "annual_service_inr": 9000,
        "watchout_codes": ["wo_ev_battery", "wo_suspension_rack"],
        "watchouts": [
            "Test infotainment screen, reverse camera, and all power windows for electrical glitches.",
            "For Nexon EV, verify battery SOH / 100%-to-20% range test and charging port pins.",
        ],
    },
    {
        "aliases": ["tiago"],
        "brand": "Tata",
        "model": "Tiago",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "hatchback_petrol",
        "base_new_price": 680000,
        "mileage_petrol": 17.0,
        "mileage_cng": 25.0,
        "mileage_ev": 7.5,
        "annual_service_inr": 6500,
        "watchout_codes": ["wo_rust_lower", "wo_ev_battery"],
        "watchouts": [
            "Check engine mount vibration at idle (3-cylinder petrol) and lower door beadings for rust.",
        ],
    },
    {
        "aliases": ["city"],
        "brand": "Honda",
        "model": "City",
        "vehicle_type": "four_wheeler",
        "default_fuel": "petrol",
        "preset_id": "sedan_cng",
        "base_new_price": 1350000,
        "mileage_petrol": 14.5,
        "mileage_diesel": 20.0,
        "annual_service_inr": 9500,
        "watchout_codes": ["wo_low_scrapes", "wo_cvt_shudder"],
        "watchouts": [
            "Check lower front bumper & exhaust mid-pipe for speed-breaker scrapes (low ground clearance).",
            "For CVT automatic, verify smooth creep without judder on incline.",
        ],
    },
    {
        "aliases": ["innova", "innova crysta"],
        "brand": "Toyota",
        "model": "Innova",
        "vehicle_type": "four_wheeler",
        "default_fuel": "diesel",
        "preset_id": "suv_diesel",
        "base_new_price": 2200000,
        "mileage_petrol": 10.0,
        "mileage_diesel": 13.0,
        "annual_service_inr": 13500,
        "watchout_codes": ["wo_odo_service", "wo_commercial_wear", "wo_ac_idle"],
        "watchouts": [
            "Innovas commonly cross 2,00,000+ km — ALWAYS verify odometer against Toyota service records!",
            "Check steering rack play, rear AC cooling, and white-plate private history.",
        ],
    },
    {
        "aliases": ["activa"],
        "brand": "Honda",
        "model": "Activa",
        "vehicle_type": "two_wheeler",
        "default_fuel": "petrol",
        "preset_id": "scooter_petrol",
        "base_new_price": 90000,
        "mileage_petrol": 45.0,
        "annual_service_inr": 2600,
        "watchout_codes": ["wo_cvt_shudder", "wo_rust_lower"],
        "watchouts": [
            "Check CVT belt/clutch shudder at slow takeoff and steering cone-set notch in center.",
            "Check under-floorboard frame & silencer bend for rust.",
        ],
    },
    {
        "aliases": ["jupiter"],
        "brand": "TVS",
        "model": "Jupiter",
        "vehicle_type": "two_wheeler",
        "default_fuel": "petrol",
        "preset_id": "scooter_petrol",
        "base_new_price": 92000,
        "mileage_petrol": 46.0,
        "annual_service_inr": 2700,
        "watchout_codes": ["wo_fork_seals", "wo_cvt_shudder"],
        "watchouts": [
            "Check front telescopic fork oil seals and electric starter switch response.",
        ],
    },
    {
        "aliases": ["splendor"],
        "brand": "Hero",
        "model": "Splendor",
        "vehicle_type": "two_wheeler",
        "default_fuel": "petrol",
        "preset_id": "bike_petrol",
        "base_new_price": 88000,
        "mileage_petrol": 60.0,
        "annual_service_inr": 2200,
        "watchout_codes": ["wo_chain_sprocket", "wo_fork_seals"],
        "watchouts": [
            "Check chain sprocket teeth wear, rear shock oil leaks, and smoke on cold revving.",
        ],
    },
    {
        "aliases": ["pulsar"],
        "brand": "Bajaj",
        "model": "Pulsar",
        "vehicle_type": "two_wheeler",
        "default_fuel": "petrol",
        "preset_id": "bike_petrol",
        "base_new_price": 135000,
        "mileage_petrol": 42.0,
        "annual_service_inr": 3600,
        "watchout_codes": ["wo_timing_rattle", "wo_fork_seals"],
        "watchouts": [
            "Listen carefully for timing-chain / tappet rattle at cold start and check front fork seals.",
            "Inspect rear subframe & footpegs for crash bend marks.",
        ],
    },
    {
        "aliases": ["classic 350", "classic-350", "bullet", "meteor"],
        "brand": "Royal Enfield",
        "model": "Classic 350 / Bullet",
        "vehicle_type": "two_wheeler",
        "default_fuel": "petrol",
        "preset_id": "bike_petrol",
        "base_new_price": 225000,
        "mileage_petrol": 32.0,
        "annual_service_inr": 5200,
        "watchout_codes": ["wo_starter_sprag", "wo_fork_seals"],
        "watchouts": [
            "Check engine casing gasket & front fork seals for oil seepage and rim spokes for trueness.",
            "Test sprag/self-starter engagement when cold — weak battery or sprag clutch costs ₹4k–₹7k.",
        ],
    },
    {
        "aliases": ["ather", "450x"],
        "brand": "Ather",
        "model": "450X",
        "vehicle_type": "two_wheeler",
        "default_fuel": "ev",
        "preset_id": "ev_scooter",
        "base_new_price": 155000,
        "mileage_ev": 28.0,
        "annual_service_inr": 1800,
        "watchout_codes": ["wo_ev_battery"],
        "watchouts": [
            "Verify Ather app ownership transfer, remaining battery warranty, and original portable charger.",
            "Check belt tension/noise and tyre wear.",
        ],
    },
    {
        "aliases": ["ola s1", "s1 pro", "iqube", "chetak"],
        "brand": "EV Scooter",
        "model": "Electric Scooter",
        "vehicle_type": "two_wheeler",
        "default_fuel": "ev",
        "preset_id": "ev_scooter",
        "base_new_price": 135000,
        "mileage_ev": 26.0,
        "annual_service_inr": 1800,
        "watchout_codes": ["wo_ev_battery", "wo_fork_seals"],
        "watchouts": [
            "Test charging with original charger, inspect front fork & display screen, and confirm battery warranty transfer.",
        ],
    },
]


def _is_safe_public_url(raw_url: str) -> Tuple[bool, str]:
    """Validate URL scheme and block private/loopback/link-local hosts to prevent SSRF."""
    try:
        parsed = urlparse(raw_url.strip())
    except Exception:
        return False, "Invalid URL format"

    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False, "URL must start with http:// or https://"

    host = parsed.hostname or ""
    if not host or host in {"localhost", "0.0.0.0"} or host.endswith(".local"):
        return False, "Local/private host URLs are not allowed"

    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip_str = info[4][0]
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                not ip_obj.is_global
                or ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_unspecified
            ):
                return False, "Private IP addresses are not allowed"
    except socket.gaierror:
        # DNS might be offline during offline usage; allow slug parsing fallback safely
        return True, ""
    except Exception:
        return False, "Unable to validate target host"

    return True, ""


def _detect_platform(host: str) -> Tuple[str, List[str], List[str]]:
    h = host.lower()
    for domain, name, tip_pairs in PLATFORM_RULES:
        if domain in h:
            return name, [t[1] for t in tip_pairs], [t[0] for t in tip_pairs]
    return (
        host or "Used Vehicle Listing",
        [
            "Verify seller identity, original RC, and physically match chassis/engine numbers before any token payment.",
        ],
        ["tip_generic_1"],
    )


def _match_model_profile(text: str) -> Optional[Dict[str, Any]]:
    norm = re.sub(r"[-_/]+", " ", text.lower())
    for item in MODEL_CATALOG:
        for alias in item["aliases"]:
            if re.search(r"\b" + re.escape(alias) + r"\b", norm):
                return item
    return None


def _extract_city_and_rto(text: str) -> Tuple[Optional[str], Optional[str]]:
    norm = re.sub(r"[-_/]+", " ", text.lower())
    for key, (city_name, rto_hint) in CITY_RTO_MAP.items():
        if re.search(r"\b" + re.escape(key) + r"\b", norm):
            return city_name, rto_hint
    return None, None


def _extract_year(text: str) -> Optional[int]:
    matches = re.findall(r"\b(20(?:1[0-9]|2[0-6]))\b", text)
    if matches:
        # Prefer first sensible manufacturing year
        years = [int(y) for y in matches]
        return years[0]
    return None


def _extract_price_inr(text: str) -> Optional[int]:
    # Check Lakh / Lac notations first: e.g. "₹ 3.85 Lakh", "4.20 Lac"
    m_lakh = re.search(
        r"(?:₹|rs\.?|inr)?\s*(\d{1,2}(?:\.\d{1,2})?)\s*(?:lakh|lakhs|lac|lacs)\b",
        text,
        re.IGNORECASE,
    )
    if m_lakh:
        val = float(m_lakh.group(1))
        if 0.2 <= val <= 90.0:
            return int(round(val * 100000))

    # Check explicit currency number: "₹ 4,15,000", "Rs. 65000", "INR 3,80,000"
    m_num = re.search(
        r"(?:₹|rs\.?|inr)\s*([\d,]{4,10})(?:\.\d+)?\b",
        text,
        re.IGNORECASE,
    )
    if m_num:
        digits = re.sub(r"[^\d]", "", m_num.group(1))
        if digits:
            val = int(digits)
            if 10000 <= val <= 9000000:
                return val
    return None


def _extract_odometer_km(text: str) -> Optional[int]:
    m_k = re.search(r"\b(\d{1,3}(?:\.\d)?)\s*k\s*(?:km|kms)\b", text, re.IGNORECASE)
    if m_k:
        return int(round(float(m_k.group(1)) * 1000))

    m_km = re.search(r"\b([\d,]{3,7})\s*(?:km|kms|kilometers?)\b", text, re.IGNORECASE)
    if m_km:
        val = int(re.sub(r"[^\d]", "", m_km.group(1)))
        if 100 <= val <= 500000:
            return val
    return None


def _extract_fuel(text: str) -> Optional[str]:
    low = text.lower()
    if re.search(r"\bcng\b", low):
        return "cng"
    if re.search(r"\b(?:electric|ev)\b", low):
        return "ev"
    if re.search(r"\bdiesel\b", low):
        return "diesel"
    if re.search(r"\bpetrol\b", low):
        return "petrol"
    return None


def _extract_owner_and_tx(text: str) -> Tuple[Optional[str], Optional[str]]:
    owner = None
    m_own = re.search(r"\b(1st|2nd|3rd|4th|first|second|third)\s+owner\b", text, re.IGNORECASE)
    if m_own:
        tok = m_own.group(1).lower()
        norm_own = {"first": "1st", "second": "2nd", "third": "3rd"}.get(tok, tok)
        owner = f"{norm_own} Owner"

    tx = None
    if re.search(r"\b(?:automatic|amt|cvt|dct|dsg)\b", text, re.IGNORECASE) or re.search(
        r"\bAT\b", text
    ):
        tx = "Automatic"
    elif re.search(r"\bmanual\b", text, re.IGNORECASE) or re.search(r"\bMT\b", text):
        tx = "Manual"
    return owner, tx


def _parse_html_metadata(html: str) -> Dict[str, Any]:
    """Extract JSON-LD structured vehicle data, OpenGraph tags, images, and visible text."""
    out: Dict[str, Any] = {
        "title": "",
        "description": "",
        "jsonld": {},
        "image_urls": [],
        "visible_text": "",
    }

    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if title_m:
        out["title"] = unescape(re.sub(r"\s+", " ", title_m.group(1))).strip()

    for prop in ("og:title", "og:description", "description"):
        m = re.search(
            rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]+content=["\'](.*?)["\']',
            html,
            re.IGNORECASE | re.DOTALL,
        )
        if m:
            val = unescape(m.group(1)).strip()
            if prop == "og:title" and val:
                out["title"] = val
            elif val:
                out["description"] += " " + val

    # JSON-LD blocks
    ld_blocks = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    for raw_ld in ld_blocks:
        try:
            data = json.loads(raw_ld.strip())
        except Exception:
            continue
        candidates = data if isinstance(data, list) else [data]
        if isinstance(data, dict) and "@graph" in data and isinstance(data["@graph"], list):
            candidates.extend(data["@graph"])
        for obj in candidates:
            if not isinstance(obj, dict):
                continue
            typ = str(obj.get("@type", "")).lower()
            if any(k in typ for k in ("vehicle", "car", "motorcycle", "product")):
                out["jsonld"] = obj
                break

    # Collect vehicle photos (ignore generic site-wide banners/logos)
    img_candidates = re.findall(
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](.*?)["\']',
        html,
        re.IGNORECASE,
    )
    ld_img = out["jsonld"].get("image") if isinstance(out["jsonld"], dict) else None
    if isinstance(ld_img, str):
        img_candidates.insert(0, ld_img)
    elif isinstance(ld_img, list):
        img_candidates = [x for x in ld_img if isinstance(x, str)] + img_candidates

    filtered_imgs: List[str] = []
    for img_u in img_candidates:
        u = unescape(img_u).strip()
        low_u = u.lower()
        if not u.startswith(("http://", "https://")):
            continue
        if any(skip in low_u for skip in ("banner", "logo", "favicon", "placeholder", "sprite")):
            continue
        if u not in filtered_imgs:
            filtered_imgs.append(u)
    out["image_urls"] = filtered_imgs[:4]

    cleaned = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = unescape(re.sub(r"\s+", " ", cleaned)).strip()
    out["visible_text"] = cleaned[:15000]
    return out


def _estimate_fair_range(base_new_price: int, age_years: int, vehicle_type: str) -> Tuple[int, int]:
    """Compute realistic Indian used fair-value range based on age and segment."""
    dep = 0.11 if vehicle_type == "two_wheeler" else 0.095
    mid = base_new_price * max(0.22, (1.0 - dep) ** max(1, age_years))
    low = int(round(mid * 0.86 / 1000.0) * 1000)
    high = int(round(mid * 1.14 / 1000.0) * 1000)
    return low, high


def _extract_listing_id(path: str) -> Optional[str]:
    parts = [p for p in path.split("/") if p]
    if parts:
        last = parts[-1]
        if re.match(r"^[a-zA-Z0-9_-]{6,24}$", last) and re.search(r"\d", last):
            return last
    return None


def analyze_listing_from_parts(
    url: str,
    pasted_text: str = "",
    html: str = "",
    fetch_status: str = "fetched_full",
    photo_scan: Optional[ScanResult] = None,
) -> LinkAnalysisResult:
    """Parse listing metadata from URL path, HTML/JSON-LD, and optional pasted text."""
    parsed = urlparse(url.strip())
    platform_name, platform_tips, tip_codes = _detect_platform(parsed.netloc)
    listing_id = _extract_listing_id(parsed.path)

    meta = _parse_html_metadata(html) if html else {
        "title": "",
        "description": "",
        "jsonld": {},
        "image_urls": [],
        "visible_text": "",
    }

    slug_text = re.sub(r"[-_/]+", " ", parsed.path)
    title_text = meta.get("title", "")
    # Treat generic SPA placeholder titles as empty so slug takes precedence
    if title_text.lower() in {"product detail page", "home", "buy used cars", "used cars"}:
        title_text = ""

    combined_text = " | ".join(
        part
        for part in [
            pasted_text,
            title_text,
            meta.get("description", ""),
            meta.get("visible_text", "")[:4000],
            slug_text,
        ]
        if part
    )

    ld = meta.get("jsonld") or {}
    profile = _match_model_profile(combined_text) or _match_model_profile(slug_text)

    year = None
    if ld.get("vehicleModelDate") or ld.get("productionDate"):
        y_m = re.search(r"(20\d{2})", str(ld.get("vehicleModelDate") or ld.get("productionDate")))
        if y_m:
            year = int(y_m.group(1))
    if not year:
        year = _extract_year(pasted_text + " " + title_text + " " + slug_text) or _extract_year(combined_text)
    age_years = max(0, CURRENT_YEAR - year) if year else None

    fuel_type = None
    if ld.get("fuelType"):
        fuel_type = _extract_fuel(str(ld.get("fuelType")))
    if not fuel_type:
        fuel_type = _extract_fuel(pasted_text + " " + title_text + " " + slug_text)

    asking_price = None
    offers = ld.get("offers")
    if isinstance(offers, dict) and offers.get("price"):
        try:
            p_val = int(float(str(offers["price"]).replace(",", "")))
            if 10000 <= p_val <= 9000000:
                asking_price = p_val
        except Exception:
            pass
    if not asking_price:
        asking_price = _extract_price_inr(pasted_text + " " + title_text + " " + meta.get("visible_text", "")[:3500])

    odometer_km = None
    odo_obj = ld.get("mileageFromOdometer")
    if isinstance(odo_obj, dict) and odo_obj.get("value"):
        try:
            odometer_km = int(float(str(odo_obj["value"]).replace(",", "")))
        except Exception:
            pass
    if not odometer_km:
        odometer_km = _extract_odometer_km(pasted_text + " " + title_text + " " + meta.get("visible_text", "")[:3500])

    city, state_rto = _extract_city_and_rto(pasted_text + " " + slug_text + " " + title_text)
    owner_count, transmission = _extract_owner_and_tx(pasted_text + " " + combined_text[:2500])

    vehicle_type = "four_wheeler"
    preset_id = "hatchback_petrol"
    brand = str(ld.get("brand", {}).get("name")) if isinstance(ld.get("brand"), dict) else ld.get("brand")
    model_name = ld.get("model")
    suggested_mileage = 16.0
    suggested_service = 7500
    watchouts: List[str] = []
    watchout_codes: List[str] = []
    fair_min = None
    fair_max = None

    if profile:
        vehicle_type = profile["vehicle_type"]
        preset_id = profile["preset_id"]
        brand = brand or profile["brand"]
        model_name = model_name or profile["model"]
        fuel_type = fuel_type or profile["default_fuel"]
        suggested_service = profile["annual_service_inr"]
        watchouts = list(profile["watchouts"])
        watchout_codes = list(profile.get("watchout_codes", []))
        if fuel_type == "cng":
            suggested_mileage = profile.get("mileage_cng", 25.0)
        elif fuel_type == "diesel":
            suggested_mileage = profile.get("mileage_diesel", 18.0)
        elif fuel_type == "ev":
            suggested_mileage = profile.get("mileage_ev", 26.0 if vehicle_type == "two_wheeler" else 7.2)
        else:
            suggested_mileage = profile.get("mileage_petrol", 16.0)
        if age_years is not None:
            fair_min, fair_max = _estimate_fair_range(profile["base_new_price"], age_years, vehicle_type)
    else:
        if any(w in combined_text.lower() for w in ("bike", "scooter", "motorcycle", "2-wheeler")):
            vehicle_type = "two_wheeler"
            preset_id = "bike_petrol"
            suggested_mileage = 45.0
            suggested_service = 3200
        fuel_type = fuel_type or "petrol"
        watchout_codes = ["wo_generic_rc", "wo_generic_drive"]
        watchouts = [
            "Verify physical Chassis & Engine number against RC before paying any booking amount.",
            "Do a cold-start engine sound check and test drive over speed breakers.",
        ]

    # Build clean vehicle title
    parts_title = [str(year) if year else "", brand or "", model_name or ""]
    vehicle_name = " ".join(x for x in parts_title if x).strip()
    if not vehicle_name and title_text:
        vehicle_name = title_text[:60]
    if not vehicle_name:
        vehicle_name = f"{platform_name} Vehicle"

    price_verdict = "unknown"
    if asking_price and fair_min and fair_max:
        if asking_price < int(fair_min * 0.78):
            price_verdict = "suspiciously_low"
            watchout_codes.insert(0, "wo_price_low")
            watchouts.insert(
                0,
                f"Asking price ₹{asking_price:,} is unusually low vs typical ₹{fair_min:,}–₹{fair_max:,} — check closely for flood/accident/taxi history or odometer rollback!",
            )
        elif asking_price > int(fair_max * 1.05):
            price_verdict = "high"
            watchout_codes.insert(0, "wo_price_high")
            watchouts.insert(
                0,
                f"Asking price ₹{asking_price:,} is above typical market range (₹{fair_min:,}–₹{fair_max:,}) — bargain firmly.",
            )
        else:
            price_verdict = "fair"

    needs_manual = asking_price is None or odometer_km is None
    if fetch_status == "js_rendered_partial" and needs_manual:
        summary = (
            f"Extracted {vehicle_name}"
            + (f" in {city}" if city else "")
            + f" from your {platform_name} link. This site loads price & km dynamically in the browser — enter the listed Asking Price & Odometer below (or paste listing text) and apply to start your physical check!"
        )
    elif fetch_status == "blocked_or_offline_partial":
        summary = (
            f"Extracted {vehicle_name} from the link. The site blocked automated reading or you are offline — paste listing text or enter Asking Price & Odometer below."
        )
    else:
        summary = f"Analyzed {vehicle_name} from {platform_name}."
        if asking_price:
            summary += f" Listed at ₹{asking_price:,}."
        if fair_min and fair_max:
            summary += f" Typical Indian market range for this age: ₹{fair_min:,}–₹{fair_max:,}."

    return LinkAnalysisResult(
        url=url,
        platform_name=platform_name,
        listing_id=listing_id,
        fetch_status=fetch_status,  # type: ignore[arg-type]
        vehicle_type=vehicle_type,  # type: ignore[arg-type]
        fuel_type=fuel_type,  # type: ignore[arg-type]
        preset_id=preset_id,
        vehicle_name=vehicle_name,
        brand=brand,
        model=model_name,
        year=year,
        vehicle_age_years=age_years,
        asking_price_inr=asking_price,
        odometer_km=odometer_km,
        city=city,
        state_rto_hint=state_rto,
        owner_count=owner_count,
        transmission=transmission,
        estimated_fair_min_inr=fair_min,
        estimated_fair_max_inr=fair_max,
        price_verdict=price_verdict,  # type: ignore[arg-type]
        suggested_mileage=suggested_mileage,
        suggested_service_inr=suggested_service,
        summary_text=summary,
        platform_tips=platform_tips,
        model_watchouts=watchouts,
        tip_codes=tip_codes,
        watchout_codes=watchout_codes,
        photo_scan=photo_scan,
        needs_manual_price_km=needs_manual,
    )


async def analyze_listing_url(
    url: str,
    pasted_text: str = "",
    language: str = "en",
    gemini_api_key: Optional[str] = None,
) -> LinkAnalysisResult:
    """Fetch public car/bike listing URL safely and extract vehicle details, risks, and photo checks."""
    safe, err = _is_safe_public_url(url)
    if not safe:
        return LinkAnalysisResult(
            url=url,
            platform_name="Invalid URL",
            fetch_status="invalid_url",
            summary_text=err,
            needs_manual_price_km=True,
        )

    html = ""
    fetch_status = "fetched_full"
    try:
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=10.0,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
                )
            },
        ) as client:
            resp = await client.get(url.strip())
            if resp.status_code == 200 and resp.text:
                html = resp.text
                meta_preview = _parse_html_metadata(html)
                # Detect JS-rendered SPA shells (e.g., Maruti True Value / Spinny shell with placeholder tokens)
                if (
                    meta_preview["title"].lower() in {"product detail page", "home", ""}
                    or "{model}" in meta_preview["visible_text"]
                    or ("__next" in html and not _extract_price_inr(meta_preview["visible_text"]))
                ):
                    fetch_status = "js_rendered_partial"
            else:
                fetch_status = "blocked_or_offline_partial"
    except Exception:
        fetch_status = "blocked_or_offline_partial"

    # Optionally download up to 3 real listing images if present in HTML/JSON-LD
    photo_scan: Optional[ScanResult] = None
    if html:
        meta = _parse_html_metadata(html)
        img_bytes_list: List[bytes] = []
        if meta["image_urls"]:
            try:
                async with httpx.AsyncClient(follow_redirects=True, timeout=6.0) as img_client:
                    for img_u in meta["image_urls"][:3]:
                        img_safe, _ = _is_safe_public_url(img_u)
                        if not img_safe:
                            continue
                        ir = await img_client.get(img_u)
                        if ir.status_code == 200 and len(ir.content) > 4000:
                            img_bytes_list.append(ir.content)
            except Exception:
                pass
        if img_bytes_list:
            prelim = analyze_listing_from_parts(
                url=url,
                pasted_text=pasted_text,
                html=html,
                fetch_status=fetch_status,
            )
            photo_scan = await run_vehicle_scan(
                frame_bytes_list=img_bytes_list,
                vehicle_type=prelim.vehicle_type,
                fuel_type=prelim.fuel_type,
                language=language,
                gemini_api_key=gemini_api_key or os.environ.get("GEMINI_API_KEY"),
            )

    return analyze_listing_from_parts(
        url=url,
        pasted_text=pasted_text,
        html=html,
        fetch_status=fetch_status,
        photo_scan=photo_scan,
    )
