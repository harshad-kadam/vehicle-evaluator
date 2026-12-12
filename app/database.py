from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "inspections.db"


def get_db_path() -> Path:
    custom = os.environ.get("CHECKER_DB_PATH")
    return Path(custom) if custom else DEFAULT_DB_PATH


def _connect() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the inspections table if it does not already exist."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inspections (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                vehicle_type TEXT NOT NULL,
                fuel_type TEXT NOT NULL,
                verdict_code TEXT NOT NULL DEFAULT 'negotiate',
                target_offer_inr INTEGER NOT NULL DEFAULT 0,
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_inspection(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Insert or update an inspection session in SQLite."""
    init_db()
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = dict(payload)
    payload["updated_at"] = now_iso

    tco_breakdown = payload.get("tco_breakdown") or {}
    tco_input = payload.get("tco_input") or {}
    verdict_code = tco_breakdown.get("verdict_code", "negotiate")
    target_offer = int(
        tco_breakdown.get("target_offer_inr")
        or tco_input.get("asking_price_inr")
        or 0
    )

    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO inspections (
                id, title, vehicle_type, fuel_type, verdict_code,
                target_offer_inr, payload_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                vehicle_type = excluded.vehicle_type,
                fuel_type = excluded.fuel_type,
                verdict_code = excluded.verdict_code,
                target_offer_inr = excluded.target_offer_inr,
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (
                payload["id"],
                payload.get("title") or "Used Vehicle Check",
                payload.get("vehicle_type", "four_wheeler"),
                payload.get("fuel_type", "petrol"),
                verdict_code,
                target_offer,
                json.dumps(payload),
                now_iso,
            ),
        )
        conn.commit()
    return payload


def list_inspections() -> List[Dict[str, Any]]:
    """Return all saved inspection sessions ordered most recent first."""
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT payload_json FROM inspections ORDER BY updated_at DESC"
        ).fetchall()
    return [json.loads(row["payload_json"]) for row in rows]


def get_inspection(inspection_id: str) -> Optional[Dict[str, Any]]:
    """Fetch a single saved inspection by ID."""
    init_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT payload_json FROM inspections WHERE id = ?",
            (inspection_id,),
        ).fetchone()
    if row is None:
        return None
    return json.loads(row["payload_json"])


def delete_inspection(inspection_id: str) -> bool:
    """Delete a saved inspection by ID. Returns True if a row was removed."""
    init_db()
    with _connect() as conn:
        cursor = conn.execute(
            "DELETE FROM inspections WHERE id = ?",
            (inspection_id,),
        )
        conn.commit()
        return cursor.rowcount > 0
