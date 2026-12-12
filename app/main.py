from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import time
import uuid
from typing import AsyncIterator, Optional

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.repositories.inspection_repo import InspectionRepository

logger = logging.getLogger(__name__)


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """FastAPI application factory with middleware, structured logging, API routes, and PWA shell."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        InspectionRepository(cfg.db_path).init_schema()
        logger.info("GaadiCheck backend initialized (env=%s, db=%s)", cfg.env, cfg.db_path)
        yield

    application = FastAPI(
        title=cfg.app_title,
        version=cfg.app_version,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def request_context_middleware(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        req_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:8]
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        response.headers["X-Request-ID"] = req_id
        if request.url.path.startswith("/api/"):
            logger.info(
                "%s %s -> %s (%.1f ms) [%s]",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
                req_id,
            )
        return response

    application.include_router(api_router)

    static_dir = cfg.static_dir

    @application.get("/manifest.json")
    def pwa_manifest() -> FileResponse:
        return FileResponse(static_dir / "manifest.json", media_type="application/manifest+json")

    @application.get("/sw.js")
    def pwa_service_worker() -> FileResponse:
        return FileResponse(static_dir / "sw.js", media_type="application/javascript")

    @application.get("/")
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html", media_type="text/html")

    application.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    return application


app = create_app()
