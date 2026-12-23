"""FastAPI application entrypoint for VDES & AIS Simulation Platform."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from vdes_sim import NORMATIVE_STANDARDS, __version__
from vdes_sim.api.jobs import JobManager
from vdes_sim.api.routes import router as api_router
from vdes_sim.api.ws import ws_router
from vdes_sim.core.paths import get_frontend_dist_dir, is_frozen

_RESERVED_NON_SPA_PREFIXES = ("api", "ws", "docs", "redoc", "openapi.json")


def _is_reserved_path(path: str) -> bool:
    normalized = path.lstrip("/")
    for prefix in _RESERVED_NON_SPA_PREFIXES:
        if normalized == prefix or normalized.startswith(f"{prefix}/"):
            return True
    return False


def _resolve_static_dir(static_dir: Path | None, serve_spa: bool | None) -> Path | None:
    if static_dir is not None:
        return Path(static_dir)
    if serve_spa is False:
        return None
    if serve_spa is True:
        return get_frontend_dist_dir()
    # Auto-enable static SPA hosting in frozen desktop mode or when explicitly requested via env
    env_serve = os.environ.get("VDES_SERVE_FRONTEND", "").strip().lower()
    if is_frozen() or env_serve in ("1", "true", "yes") or os.environ.get("VDES_FRONTEND_DIST_DIR"):
        return get_frontend_dist_dir()
    return None


def _mount_spa_frontend(app: FastAPI, dist_dir: Path) -> None:
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        return

    resolved_root = dist_dir.resolve()
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/", include_in_schema=False)
    def serve_spa_root() -> FileResponse:
        return FileResponse(index_file, media_type="text/html")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa_fallback(full_path: str) -> FileResponse:
        if _is_reserved_path(full_path):
            raise HTTPException(status_code=404, detail="Not Found")

        candidate = (dist_dir / full_path).resolve()
        if candidate.is_relative_to(resolved_root) and candidate.is_file():
            return FileResponse(candidate)

        return FileResponse(index_file, media_type="text/html")


def create_app(
    *,
    static_dir: Path | None = None,
    serve_spa: bool | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    job_manager = JobManager()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            job_manager.shutdown()

    app = FastAPI(
        title="VDES & AIS Capacity Simulation Platform",
        version=__version__,
        description="Slot-level DES and analytical capacity workbench for ITU-R M.2092-2 & M.1371-6.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.job_manager = job_manager

    def _health_payload() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "standards": list(NORMATIVE_STANDARDS),
        }

    @app.get("/api/health")
    def health_check_root() -> dict[str, object]:
        return _health_payload()

    @app.get("/api/v1/health")
    def health_check() -> dict[str, object]:
        return _health_payload()

    app.include_router(api_router)
    app.include_router(ws_router)

    resolved_static = _resolve_static_dir(static_dir, serve_spa)
    if resolved_static is not None:
        _mount_spa_frontend(app, resolved_static)

    return app


app = create_app()
