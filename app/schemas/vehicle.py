from __future__ import annotations

from typing import Dict, Literal

VehicleType = Literal["two_wheeler", "four_wheeler"]
FuelType = Literal["petrol", "diesel", "cng", "ev"]
StepStatus = Literal["pending", "pass", "minor", "fail", "skip"]
DamageSeverity = Literal["minor", "major"]

INDIAN_STATE_CODES: Dict[str, str] = {
    "MH": "Maharashtra",
    "DL": "Delhi",
    "KA": "Karnataka",
    "TN": "Tamil Nadu",
    "TS": "Telangana",
    "TG": "Telangana",
    "AP": "Andhra Pradesh",
    "GJ": "Gujarat",
    "WB": "West Bengal",
    "UP": "Uttar Pradesh",
    "RJ": "Rajasthan",
    "KL": "Kerala",
    "PB": "Punjab",
    "HR": "Haryana",
    "MP": "Madhya Pradesh",
    "BR": "Bihar",
    "OD": "Odisha",
    "GA": "Goa",
}
