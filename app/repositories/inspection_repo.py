from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import get_settings


class InspectionRepository:
    """SQLite persistence repository for saved vehicle inspection sessions."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._explicit_path = db_path

    @property
    def db_path(self) -> Path:
        return self._explicit_path if self._explicit_path is not None else get_settings().db_path

    def _connect(self) -> sqlite3.Connection:
        path = self.db_path
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def init_schema(self) -> None:
        """Ensure the inspections table and index exist."""
        with self._connect() as conn:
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
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_inspections_updated_at
                ON inspections (updated_at DESC)
                """
            )
            conn.commit()

    def save(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Insert or update an inspection session record."""
        self.init_schema()
        now_iso = datetime.now(timezone.utc).isoformat()
        record = dict(payload)
        record["updated_at"] = now_iso

        tco_breakdown = record.get("tco_breakdown") or {}
        tco_input = record.get("tco_input") or {}
        verdict_code = tco_breakdown.get("verdict_code", "negotiate")
        target_offer = int(
            tco_breakdown.get("target_offer_inr")
            or tco_input.get("asking_price_inr")
            or 0
        )

        with self._connect() as conn:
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
                    record["id"],
                    record.get("title") or "Used Vehicle Check",
                    record.get("vehicle_type", "four_wheeler"),
                    record.get("fuel_type", "petrol"),
                    verdict_code,
                    target_offer,
                    json.dumps(record),
                    now_iso,
                ),
            )
            conn.commit()
        return record

    def list_all(self) -> List[Dict[str, Any]]:
        """List saved inspections ordered most recent first."""
        self.init_schema()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM inspections ORDER BY updated_at DESC"
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    def get_by_id(self, inspection_id: str) -> Optional[Dict[str, Any]]:
        """Fetch one saved inspection by ID, or None if missing."""
        self.init_schema()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM inspections WHERE id = ?",
                (inspection_id,),
            ).fetchone()
        return json.loads(row["payload_json"]) if row is not None else None

    def delete(self, inspection_id: str) -> bool:
        """Delete a saved inspection by ID. Returns True if removed."""
        self.init_schema()
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM inspections WHERE id = ?", (inspection_id,))
            conn.commit()
            return cursor.rowcount > 0

    def ping(self) -> bool:
        """Quick SQLite connectivity check for health probes."""
        with self._connect() as conn:
            conn.execute("SELECT 1").fetchone()
        return True


_DEFAULT_REPO = InspectionRepository()


def init_db() -> None:
    _DEFAULT_REPO.init_schema()


def save_inspection(payload: Dict[str, Any]) -> Dict[str, Any]:
    return _DEFAULT_REPO.save(payload)


def list_inspections() -> List[Dict[str, Any]]:
    return _DEFAULT_REPO.list_all()


def get_inspection(inspection_id: str) -> Optional[Dict[str, Any]]:
    return _DEFAULT_REPO.get_by_id(inspection_id)


def delete_inspection(inspection_id: str) -> bool:
    return _DEFAULT_REPO.delete(inspection_id)
