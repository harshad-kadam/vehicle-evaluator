from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import List


BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_csv(raw: str | None, default: List[str]) -> List[str]:
    if not raw or not raw.strip():
        return list(default)
    return [part.strip() for part in raw.split(",") if part.strip()]


@dataclass(frozen=True)
class Settings:
    """Centralized application runtime configuration loaded from environment variables."""

    app_title: str = "GaadiCheck — 2nd Hand Vehicle Checker & TCO Calculator"
    app_version: str = "1.1.0"
    env: str = field(default_factory=lambda: os.environ.get("GAADICHECK_ENV", "production"))
    log_level: str = field(default_factory=lambda: os.environ.get("GAADICHECK_LOG_LEVEL", "INFO"))

    static_dir: Path = field(default_factory=lambda: BASE_DIR / "app" / "static")
    locales_dir: Path = field(default_factory=lambda: BASE_DIR / "app" / "data" / "locales")
    yolox_model_path: Path = field(
        default_factory=lambda: BASE_DIR / "data" / "models" / "object_detection_yolox_2022nov.onnx"
    )
    yolox_model_url: str = (
        "https://github.com/opencv/opencv_zoo/raw/main/models/"
        "object_detection_yolox/object_detection_yolox_2022nov.onnx"
    )
    offline_no_download: bool = field(
        default_factory=lambda: _parse_bool(os.environ.get("GAADICHECK_OFFLINE_NO_DOWNLOAD"), False)
    )

    max_image_mb: int = field(
        default_factory=lambda: max(1, int(os.environ.get("GAADICHECK_MAX_IMAGE_MB", "15")))
    )
    max_video_mb: int = field(
        default_factory=lambda: max(1, int(os.environ.get("GAADICHECK_MAX_VIDEO_MB", "45")))
    )
    max_upload_frames: int = 10
    cors_origins: List[str] = field(
        default_factory=lambda: _parse_csv(os.environ.get("GAADICHECK_CORS_ORIGINS"), ["*"])
    )

    @property
    def db_path(self) -> Path:
        custom = os.environ.get("CHECKER_DB_PATH")
        return Path(custom) if custom else BASE_DIR / "data" / "inspections.db"

    @property
    def gemini_api_key(self) -> str:
        return os.environ.get("GEMINI_API_KEY", "").strip()


@lru_cache(maxsize=4)
def get_settings() -> Settings:
    """Return cached runtime Settings instance."""
    return Settings()
