"""FastAPI application entrypoint for VDES & AIS Simulation Platform."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from vdes_sim import NORMATIVE_STANDARDS, __version__
from vdes_sim.api.jobs import JobManager
from vdes_sim.api.routes import router as api_router
from vdes_sim.api.ws import ws_router


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app = FastAPI(
        title="VDES & AIS Capacity Simulation Platform",
        version=__version__,
        description="Slot-level DES and analytical capacity workbench for ITU-R M.2092-2 & M.1371-6.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.job_manager = JobManager()

    @app.get("/api/v1/health")
    def health_check() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "standards": list(NORMATIVE_STANDARDS),
        }

    app.include_router(api_router)
    app.include_router(ws_router)
    return app


app = create_app()
