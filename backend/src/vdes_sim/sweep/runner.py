"""Multi-process Monte Carlo parameter sweep runner (DESIGN.md § 5)."""

from __future__ import annotations

import multiprocessing
import os
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any

from pydantic import BaseModel, Field

from vdes_sim.analytics.bounds import AnalyticalBoundsSummary
from vdes_sim.coupling.simulator import (
    EfficiencyLossAttribution,
    LatencyCdfPoint,
    SimulationResult,
    VdesSimulator,
    WaterfallData,
    compute_bounds_for_scenario,
)
from vdes_sim.scenarios.schema import ScenarioConfig, SlaConfig, SweepRequest
from vdes_sim.sweep.sla import (
    SlaKneeResult,
    SweepPointMetrics,
    compute_confidence_interval,
    detect_sla_capacity_knee,
)


def set_nested_param(
    scenario: ScenarioConfig,
    parameter_path: str,
    value: Any,
) -> ScenarioConfig:
    """Return a validated copy of scenario with dot-delimited parameter_path set to value."""
    data = scenario.model_dump(mode="python")
    parts = [p for p in parameter_path.split(".") if p]
    if not parts:
        raise ValueError("parameter_path must not be empty")
    cursor: Any = data
    for key in parts[:-1]:
        if not isinstance(cursor, dict) or key not in cursor:
            raise KeyError(f"Unknown parameter path segment '{key}' in '{parameter_path}'")
        cursor = cursor[key]
    leaf = parts[-1]
    if not isinstance(cursor, dict) or leaf not in cursor:
        raise KeyError(f"Unknown leaf parameter '{leaf}' in '{parameter_path}'")
    cursor[leaf] = value
    return ScenarioConfig.model_validate(data)


def _run_sweep_worker_task(
    task: tuple[int, int, dict[str, Any], int, bool],
) -> tuple[int, int, dict[str, Any]]:
    """Top-level picklable worker executing one (point_idx, seed) simulation run."""
    point_idx, seed_idx, scenario_dict, seed, keep_waterfall = task
    cfg = ScenarioConfig.model_validate(scenario_dict)
    if not keep_waterfall:
        cfg = cfg.model_copy(update={"capture_waterfall_frames": 0})
    sim_res: SimulationResult = VdesSimulator(cfg, seed=seed).run()
    payload: dict[str, Any] = {
        "throughput_kbps": sim_res.overall.throughput_kbps,
        "pdr": sim_res.overall.pdr,
        "latency_avg_s": sim_res.overall.latency_avg_s,
        "latency_p95_s": sim_res.overall.latency_p95_s,
        "ais_channel_load": sim_res.overall.ais_channel_load,
        "efficiency_ratio": sim_res.efficiency_attribution.efficiency_ratio,
        "preempted_count": sim_res.overall.preempted_count,
        "self_interference_blocked_count": sim_res.overall.self_interference_blocked_count,
        "efficiency_attribution": sim_res.efficiency_attribution.model_dump(mode="json"),
        "latency_cdf": [pt.model_dump(mode="json") for pt in sim_res.latency_cdf],
        "waterfall": sim_res.waterfall.model_dump(mode="json") if keep_waterfall else None,
    }
    return point_idx, seed_idx, payload


class SweepResult(BaseModel):
    """Complete aggregated output of a multi-seed Monte Carlo parameter sweep."""

    scenario_id: str
    scenario_name: str
    parameter_path: str
    seeds: list[int]
    total_runs: int
    points: list[SweepPointMetrics]
    sla: SlaConfig
    sla_knee: SlaKneeResult
    theoretical_bounds: AnalyticalBoundsSummary
    representative_attribution: EfficiencyLossAttribution | None = None
    representative_latency_cdf: list[LatencyCdfPoint] = Field(default_factory=list)
    representative_waterfall: WaterfallData | None = None


class SweepRunner:
    """Executes (parameter_value x seed) Cartesian sweep using ProcessPoolExecutor."""

    def run(
        self,
        request: SweepRequest,
        *,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> SweepResult:
        """Run all sweep points across all seeds and aggregate 95% CIs + SLA knee."""
        base = request.base_scenario
        for k_path, override_val in request.extra_overrides.items():
            base = set_nested_param(base, k_path, override_val)

        sla = request.sla if request.sla is not None else base.sla
        values = list(request.values)
        seeds = list(request.seeds)
        total_runs = len(values) * len(seeds)

        # Build picklable task list; capture waterfall for the median point's first seed
        rep_point_idx = len(values) // 2
        tasks: list[tuple[int, int, dict[str, Any], int, bool]] = []
        for p_idx, val in enumerate(values):
            cfg_p = set_nested_param(base, request.parameter_path, val)
            cfg_dict = cfg_p.model_dump(mode="json")
            for s_idx, seed in enumerate(seeds):
                keep_wf = (
                    p_idx == rep_point_idx
                    and s_idx == 0
                    and (base.capture_waterfall_frames is None or base.capture_waterfall_frames > 0)
                )
                tasks.append((p_idx, s_idx, cfg_dict, seed, keep_wf))

        # Outcomes indexed by point_idx -> list of per-seed dicts sorted by seed_idx
        outcomes_by_point: dict[int, dict[int, dict[str, Any]]] = {
            i: {} for i in range(len(values))
        }
        completed_runs = 0
        emitted_points: set[int] = set()

        max_workers = request.max_workers
        if max_workers is None:
            max_workers = min(max(1, (os.cpu_count() or 2) - 1), total_runs, 8)
        else:
            max_workers = min(max_workers, total_runs)

        def _handle_outcome(p_idx: int, s_idx: int, payload: dict[str, Any]) -> None:
            nonlocal completed_runs
            outcomes_by_point[p_idx][s_idx] = payload
            completed_runs += 1
            if progress_callback is not None:
                progress_callback(
                    {
                        "type": "progress",
                        "progress": round(completed_runs / max(1, total_runs), 4),
                        "completed_runs": completed_runs,
                        "total_runs": total_runs,
                    }
                )
            if len(outcomes_by_point[p_idx]) == len(seeds) and p_idx not in emitted_points:
                emitted_points.add(p_idx)
                pt_metrics = self._aggregate_point(values[p_idx], outcomes_by_point[p_idx])
                if progress_callback is not None:
                    progress_callback(
                        {
                            "type": "point_done",
                            "parameter_value": values[p_idx],
                            "point": pt_metrics.model_dump(mode="json"),
                        }
                    )

        use_processes = max_workers > 1 and total_runs > 1
        if use_processes:
            try:
                pool_kwargs: dict[str, Any] = {"max_workers": max_workers}
                if sys.platform == "win32" or getattr(sys, "frozen", False):
                    pool_kwargs["mp_context"] = multiprocessing.get_context("spawn")
                with ProcessPoolExecutor(**pool_kwargs) as pool:
                    futures = [pool.submit(_run_sweep_worker_task, t) for t in tasks]
                    for fut in as_completed(futures):
                        if cancel_event is not None and cancel_event.is_set():
                            for pending in futures:
                                pending.cancel()
                            break
                        p_idx, s_idx, payload = fut.result()
                        _handle_outcome(p_idx, s_idx, payload)
            except (PermissionError, OSError):
                # Graceful sequential fallback if restricted sandbox disallows process semaphores
                for t in tasks:
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    p_idx, s_idx, payload = _run_sweep_worker_task(t)
                    _handle_outcome(p_idx, s_idx, payload)
        else:
            for t in tasks:
                if cancel_event is not None and cancel_event.is_set():
                    break
                p_idx, s_idx, payload = _run_sweep_worker_task(t)
                _handle_outcome(p_idx, s_idx, payload)

        # Assemble deterministically ordered SweepPointMetrics
        points: list[SweepPointMetrics] = []
        for p_idx, val in enumerate(values):
            seed_map = outcomes_by_point[p_idx]
            if seed_map:
                points.append(self._aggregate_point(val, seed_map))

        sla_knee = detect_sla_capacity_knee(points, sla)
        bounds = compute_bounds_for_scenario(base)

        rep_seed_data = outcomes_by_point.get(rep_point_idx, {}).get(0)
        rep_attr = (
            EfficiencyLossAttribution.model_validate(rep_seed_data["efficiency_attribution"])
            if rep_seed_data is not None
            else None
        )
        rep_cdf = (
            [LatencyCdfPoint.model_validate(pt) for pt in rep_seed_data["latency_cdf"]]
            if rep_seed_data is not None
            else []
        )
        rep_wf = (
            WaterfallData.model_validate(rep_seed_data["waterfall"])
            if rep_seed_data is not None and rep_seed_data.get("waterfall") is not None
            else None
        )

        return SweepResult(
            scenario_id=base.id,
            scenario_name=base.name,
            parameter_path=request.parameter_path,
            seeds=seeds,
            total_runs=total_runs,
            points=points,
            sla=sla,
            sla_knee=sla_knee,
            theoretical_bounds=bounds,
            representative_attribution=rep_attr,
            representative_latency_cdf=rep_cdf,
            representative_waterfall=rep_wf,
        )

    @staticmethod
    def _aggregate_point(
        value: float | int | bool | str,
        seed_map: dict[int, dict[str, Any]],
    ) -> SweepPointMetrics:
        ordered = [seed_map[k] for k in sorted(seed_map.keys())]
        eff_mean = sum(d["efficiency_ratio"] for d in ordered) / len(ordered)
        preempt_mean = sum(d["preempted_count"] for d in ordered) / len(ordered)
        si_mean = sum(d["self_interference_blocked_count"] for d in ordered) / len(ordered)
        return SweepPointMetrics(
            parameter_value=value,
            throughput_kbps=compute_confidence_interval([d["throughput_kbps"] for d in ordered]),
            pdr=compute_confidence_interval([d["pdr"] for d in ordered]),
            latency_avg_s=compute_confidence_interval([d["latency_avg_s"] for d in ordered]),
            latency_p95_s=compute_confidence_interval([d["latency_p95_s"] for d in ordered]),
            ais_channel_load=compute_confidence_interval([d["ais_channel_load"] for d in ordered]),
            efficiency_ratio=round(eff_mean, 4),
            preempted_count_mean=round(preempt_mean, 2),
            self_interference_blocked_mean=round(si_mean, 2),
        )
