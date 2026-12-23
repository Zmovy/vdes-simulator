"""FastAPI application entrypoint for VDES & AIS Simulation Platform."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from vdes_sim import NORMATIVE_STANDARDS, __version__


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

    @app.get("/api/v1/health")
    def health_check() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "standards": list(NORMATIVE_STANDARDS),
        }

    return app


app = create_app()
