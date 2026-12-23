"""FastAPI REST API routes implementing DESIGN.md § 6."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel

from vdes_sim.analytics.bounds import AnalyticalBoundsSummary
from vdes_sim.api.exporter import export_job_csv, export_job_json, export_job_markdown
from vdes_sim.api.jobs import JobManager
from vdes_sim.coupling.simulator import compute_bounds_for_scenario
from vdes_sim.plugins.base import DEFAULT_PLUGIN_REGISTRY
from vdes_sim.scenarios.loader import (
    BuiltinScenarioProtectedError,
    ScenarioAlreadyExistsError,
    delete_custom_scenario,
    list_all_scenarios,
    load_scenario_by_id,
    parse_and_validate_scenario,
    save_custom_scenario,
    scenario_to_yaml,
    update_custom_scenario,
)
from vdes_sim.scenarios.schema import (
    ScenarioConfig,
    ScenarioSummary,
    ScenarioValidationResult,
    SweepRequest,
)

# Ensure all built-in plugins are imported and registered before listing plugins
import vdes_sim.phy.link_budget  # noqa: F401
import vdes_sim.protocols.vde_sat.engine  # noqa: F401
import vdes_sim.protocols.vde_sat.rac  # noqa: F401
import vdes_sim.protocols.vde_ter.acm  # noqa: F401

router = APIRouter(prefix="/api/v1", tags=["vdes-sim"])


class ScenarioListResponse(BaseModel):
    """Response payload for GET /api/v1/scenarios."""

    scenarios: list[ScenarioSummary]
    plugins: dict[str, list[str]]


class ValidateScenarioPayload(BaseModel):
    """Accepted payload shapes for POST /api/v1/scenarios/validate."""

    raw: str | None = None
    config: dict[str, Any] | None = None


def _get_job_manager(request: Request) -> JobManager:
    return request.app.state.job_manager


@router.get("/scenarios", response_model=ScenarioListResponse)
def get_scenarios() -> ScenarioListResponse:
    """List built-in preset scenarios, user custom scenarios, and registered algorithm plugins."""
    return ScenarioListResponse(
        scenarios=list_all_scenarios(),
        plugins=DEFAULT_PLUGIN_REGISTRY.list_plugins(),
    )


@router.post("/scenarios/custom", response_model=ScenarioSummary, status_code=201)
def create_custom_scenario_route(
    config: ScenarioConfig,
    overwrite: bool = Query(default=False),
) -> ScenarioSummary:
    """Create and persist a validated user custom scenario in scenarios/custom/<id>.yaml."""
    try:
        return save_custom_scenario(config, overwrite=overwrite)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except BuiltinScenarioProtectedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ScenarioAlreadyExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/scenarios/custom/{scenario_id}", response_model=ScenarioSummary)
def update_custom_scenario_route(scenario_id: str, config: ScenarioConfig) -> ScenarioSummary:
    """Update an existing persisted user custom scenario."""
    try:
        return update_custom_scenario(scenario_id, config)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except BuiltinScenarioProtectedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/scenarios/custom/{scenario_id}")
def delete_custom_scenario_route(scenario_id: str) -> dict[str, Any]:
    """Delete a persisted user custom scenario (built-in presets are protected)."""
    try:
        delete_custom_scenario(scenario_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except BuiltinScenarioProtectedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": scenario_id, "deleted": True}


@router.get("/scenarios/{scenario_id}")
def get_scenario_detail(
    scenario_id: str,
    format: Literal["json", "yaml"] = Query(default="json"),
) -> Any:
    """Fetch full configuration for a built-in preset or custom scenario in JSON or YAML."""
    try:
        cfg = load_scenario_by_id(scenario_id)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if format == "yaml":
        return Response(content=scenario_to_yaml(cfg), media_type="text/yaml; charset=utf-8")
    return cfg


@router.post("/scenarios/validate", response_model=ScenarioValidationResult)
def validate_scenario(payload: dict[str, Any]) -> ScenarioValidationResult:
    """Validate user-edited YAML/JSON scenario text or a raw JSON config object."""
    if "raw" in payload and isinstance(payload["raw"], str):
        return parse_and_validate_scenario(payload["raw"])
    if "config" in payload and isinstance(payload["config"], dict):
        return parse_and_validate_scenario(payload["config"])
    return parse_and_validate_scenario(payload)


@router.post("/analytics/bounds", response_model=AnalyticalBoundsSummary)
def calculate_analytical_bounds(config: ScenarioConfig) -> AnalyticalBoundsSummary:
    """Compute real-time ITU-R M.2092-2 & M.1371-6 analytical capacity upper bounds."""
    return compute_bounds_for_scenario(config)


@router.post("/simulations/run")
def run_simulation(config: ScenarioConfig, request: Request) -> dict[str, Any]:
    """Submit an asynchronous single-run simulation job."""
    mgr = _get_job_manager(request)
    job = mgr.submit_simulation(config)
    return {"job_id": job.job_id, "status": job.status.value}


@router.post("/sweeps/run")
def run_sweep(sweep_req: SweepRequest, request: Request) -> dict[str, Any]:
    """Submit an asynchronous multi-parameter Monte Carlo sweep job."""
    mgr = _get_job_manager(request)
    job = mgr.submit_sweep(sweep_req)
    return {
        "job_id": job.job_id,
        "status": job.status.value,
        "total_runs": job.total_runs,
    }


@router.get("/jobs/{job_id}")
def get_job_status(job_id: str, request: Request) -> dict[str, Any]:
    """Query status, progress, and complete result payload for a submitted job."""
    mgr = _get_job_manager(request)
    job = mgr.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return job.to_response_dict()


@router.delete("/jobs/{job_id}")
def cancel_job(job_id: str, request: Request) -> dict[str, Any]:
    """Request cancellation of a queued or running job."""
    mgr = _get_job_manager(request)
    job = mgr.cancel_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return {"job_id": job.job_id, "status": job.status.value}


@router.get("/jobs/{job_id}/export")
def export_job(
    job_id: str,
    request: Request,
    format: Literal["csv", "json", "markdown"] = Query(default="json"),
) -> Response:
    """Export completed job metrics as CSV, JSON, or an auto-generated Markdown report."""
    mgr = _get_job_manager(request)
    job = mgr.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")

    if format == "csv":
        content = export_job_csv(job)
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="vdes_job_{job_id}.csv"'},
        )
    if format == "markdown":
        content = export_job_markdown(job)
        return Response(
            content=content,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="vdes_report_{job_id}.md"'},
        )
    content = export_job_json(job)
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="vdes_job_{job_id}.json"'},
    )
