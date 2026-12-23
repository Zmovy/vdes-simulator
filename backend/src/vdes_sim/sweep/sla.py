"""Confidence interval aggregation and SLA empirical capacity knee detection (SPEC.md § 5.3)."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from pydantic import BaseModel, Field
from scipy import stats

from vdes_sim.scenarios.schema import SlaConfig


class ConfidenceInterval(BaseModel):
    """Mean, sample standard deviation, and two-sided 95% confidence interval."""

    mean: float
    std: float
    ci_low: float
    ci_high: float
    n: int


def compute_confidence_interval(
    values: Sequence[float],
    *,
    confidence: float = 0.95,
) -> ConfidenceInterval:
    """Compute sample mean, unbiased std, and Student-t confidence interval."""
    if not values:
        return ConfidenceInterval(mean=0.0, std=0.0, ci_low=0.0, ci_high=0.0, n=0)
    arr = np.asarray(values, dtype=np.float64)
    n = len(arr)
    mean = float(np.mean(arr))
    if n == 1:
        return ConfidenceInterval(mean=mean, std=0.0, ci_low=mean, ci_high=mean, n=1)
    std = float(np.std(arr, ddof=1))
    sem = std / math.sqrt(n)
    t_crit = float(stats.t.ppf(0.5 + confidence / 2.0, df=n - 1))
    margin = t_crit * sem
    return ConfidenceInterval(
        mean=mean,
        std=std,
        ci_low=mean - margin,
        ci_high=mean + margin,
        n=n,
    )


class SweepPointMetrics(BaseModel):
    """Aggregated multi-seed metrics for a single sweep parameter point."""

    parameter_value: float | int | bool | str
    throughput_kbps: ConfidenceInterval
    pdr: ConfidenceInterval
    latency_avg_s: ConfidenceInterval
    latency_p95_s: ConfidenceInterval
    ais_channel_load: ConfidenceInterval
    efficiency_ratio: float = 0.0
    preempted_count_mean: float = 0.0
    self_interference_blocked_mean: float = 0.0
    sla_passed: bool = True
    failed_constraints: list[str] = Field(default_factory=list)


class SlaKneeResult(BaseModel):
    """Empirical SLA capacity knee (SPEC.md § 5.3) with linear boundary interpolation."""

    capacity_knee_value: float | None = None
    bottleneck_metric: str | None = None
    max_passing_point: float | None = None
    first_failing_point: float | None = None
    interpolated: bool = False
    efficiency_ratio_at_knee: float | None = None


def evaluate_point_sla(point: SweepPointMetrics, sla: SlaConfig) -> tuple[bool, list[str]]:
    """Evaluate all configured SLA thresholds on a single sweep point."""
    failed: list[str] = []
    if point.pdr.mean < sla.min_pdr:
        failed.append("pdr")
    if point.latency_avg_s.mean > sla.max_avg_latency_s:
        failed.append("latency_avg_s")
    if point.latency_p95_s.mean > sla.max_p95_latency_s:
        failed.append("latency_p95_s")
    if point.ais_channel_load.mean > sla.max_ais_channel_load:
        failed.append("ais_channel_load")
    return len(failed) == 0, failed


def _to_numeric(val: float | int | bool | str) -> float | None:
    if isinstance(val, bool):
        return float(int(val))
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(val)
    except ValueError:
        return None


def _interpolate_crossing(
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    threshold: float,
) -> float:
    denom = y1 - y0
    if abs(denom) < 1e-12:
        return x0
    alpha = max(0.0, min(1.0, (threshold - y0) / denom))
    return x0 + alpha * (x1 - x0)


def detect_sla_capacity_knee(
    points: Sequence[SweepPointMetrics],
    sla: SlaConfig,
) -> SlaKneeResult:
    """Locate the maximum achievable SLA-compliant capacity point with linear interpolation.

    Inspects points in sweep order, marks each point's `sla_passed` / `failed_constraints`,
    and when transitioning from a passing point p0 to a failing point p1, interpolates each
    violated constraint to locate the tightest crossing point and bottleneck metric.
    """
    if not points:
        return SlaKneeResult()

    evals: list[tuple[bool, list[str]]] = []
    for pt in points:
        passed, failed = evaluate_point_sla(pt, sla)
        pt.sla_passed = passed
        pt.failed_constraints = failed
        evals.append((passed, failed))

    first_fail_idx: int | None = None
    for idx, (passed, _) in enumerate(evals):
        if not passed:
            first_fail_idx = idx
            break

    # Case 1: Every point satisfies all SLA constraints
    if first_fail_idx is None:
        last_pt = points[-1]
        last_x = _to_numeric(last_pt.parameter_value)
        return SlaKneeResult(
            capacity_knee_value=last_x,
            bottleneck_metric=None,
            max_passing_point=last_x,
            first_failing_point=None,
            interpolated=False,
            efficiency_ratio_at_knee=last_pt.efficiency_ratio,
        )

    # Case 2: Even the first point violates SLA
    if first_fail_idx == 0:
        first_pt = points[0]
        first_x = _to_numeric(first_pt.parameter_value)
        failed = evals[0][1]
        return SlaKneeResult(
            capacity_knee_value=None,
            bottleneck_metric=failed[0] if failed else None,
            max_passing_point=None,
            first_failing_point=first_x,
            interpolated=False,
            efficiency_ratio_at_knee=None,
        )

    # Case 3: Transition from passing p0 to failing p1 -> linearly interpolate each failing metric
    p0 = points[first_fail_idx - 1]
    p1 = points[first_fail_idx]
    failed_constraints = evals[first_fail_idx][1]
    x0 = _to_numeric(p0.parameter_value)
    x1 = _to_numeric(p1.parameter_value)

    if x0 is None or x1 is None:
        return SlaKneeResult(
            capacity_knee_value=None,
            bottleneck_metric=failed_constraints[0] if failed_constraints else None,
            max_passing_point=x0,
            first_failing_point=x1,
            interpolated=False,
            efficiency_ratio_at_knee=p0.efficiency_ratio,
        )

    crossings: list[tuple[float, str]] = []
    for metric in failed_constraints:
        if metric == "pdr":
            xc = _interpolate_crossing(x0, x1, p0.pdr.mean, p1.pdr.mean, sla.min_pdr)
        elif metric == "latency_avg_s":
            xc = _interpolate_crossing(
                x0, x1, p0.latency_avg_s.mean, p1.latency_avg_s.mean, sla.max_avg_latency_s
            )
        elif metric == "latency_p95_s":
            xc = _interpolate_crossing(
                x0, x1, p0.latency_p95_s.mean, p1.latency_p95_s.mean, sla.max_p95_latency_s
            )
        elif metric == "ais_channel_load":
            xc = _interpolate_crossing(
                x0,
                x1,
                p0.ais_channel_load.mean,
                p1.ais_channel_load.mean,
                sla.max_ais_channel_load,
            )
        else:
            xc = x0
        crossings.append((xc, metric))

    # Pick the earliest (tightest) crossing along the sweep direction
    ascending = x1 >= x0
    best_x, bottleneck = (
        min(crossings, key=lambda c: c[0]) if ascending else max(crossings, key=lambda c: c[0])
    )
    span = x1 - x0
    frac = ((best_x - x0) / span) if abs(span) > 1e-12 else 0.0
    eff_at_knee = p0.efficiency_ratio + frac * (p1.efficiency_ratio - p0.efficiency_ratio)

    return SlaKneeResult(
        capacity_knee_value=round(best_x, 6),
        bottleneck_metric=bottleneck,
        max_passing_point=x0,
        first_failing_point=x1,
        interpolated=True,
        efficiency_ratio_at_knee=round(eff_at_knee, 4),
    )
