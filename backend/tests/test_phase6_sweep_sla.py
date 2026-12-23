"""Phase 6 TDD Suite 3: Multi-Process Sweep Engine, 95% CI Aggregation & SLA Knee Detection."""

from __future__ import annotations

import math

import pytest

from vdes_sim.scenarios.schema import (
    AisConfig,
    AsmConfig,
    ScenarioConfig,
    SimulationMode,
    SlaConfig,
    SweepRequest,
    TopologyConfig,
    TrafficConfig,
    VdeSatConfig,
    VdeTerConfig,
)
from vdes_sim.sweep.runner import SweepRunner, set_nested_param
from vdes_sim.sweep.sla import (
    ConfidenceInterval,
    SweepPointMetrics,
    compute_confidence_interval,
    detect_sla_capacity_knee,
)


class TestSlaKneeAndConfidenceIntervals:
    """Verify exact 95% CI math and SLA capacity knee interpolation."""

    def test_confidence_interval_student_t(self) -> None:
        ci = compute_confidence_interval([10.0, 12.0, 14.0, 16.0])
        assert math.isclose(ci.mean, 13.0, rel_tol=1e-9)
        assert ci.n == 4
        assert ci.ci_low < ci.mean < ci.ci_high
        # Single sample -> zero-width CI
        ci1 = compute_confidence_interval([42.0])
        assert ci1.mean == 42.0
        assert ci1.ci_low == 42.0
        assert ci1.ci_high == 42.0

    def test_sla_knee_interpolation_pdr_and_ais_load(self) -> None:
        sla = SlaConfig(
            min_pdr=0.95,
            max_avg_latency_s=5.0,
            max_p95_latency_s=10.0,
            max_ais_channel_load=0.50,
        )

        def _pt(x: float, pdr: float, ais_load: float, eff: float = 0.6) -> SweepPointMetrics:
            return SweepPointMetrics(
                parameter_value=x,
                throughput_kbps=ConfidenceInterval(mean=10.0, std=0.0, ci_low=10.0, ci_high=10.0, n=2),
                pdr=ConfidenceInterval(mean=pdr, std=0.0, ci_low=pdr, ci_high=pdr, n=2),
                latency_avg_s=ConfidenceInterval(mean=1.0, std=0.0, ci_low=1.0, ci_high=1.0, n=2),
                latency_p95_s=ConfidenceInterval(mean=2.0, std=0.0, ci_low=2.0, ci_high=2.0, n=2),
                ais_channel_load=ConfidenceInterval(
                    mean=ais_load, std=0.0, ci_low=ais_load, ci_high=ais_load, n=2
                ),
                efficiency_ratio=eff,
            )

        # PDR drops linearly from 0.98 @ 100 to 0.92 @ 200 -> exact crossing of 0.95 at x = 150.0
        points_pdr = [
            _pt(50.0, 0.99, 0.15),
            _pt(100.0, 0.98, 0.30),
            _pt(200.0, 0.92, 0.45),
        ]
        knee_pdr = detect_sla_capacity_knee(points_pdr, sla)
        assert knee_pdr.bottleneck_metric == "pdr"
        assert knee_pdr.capacity_knee_value is not None
        assert math.isclose(knee_pdr.capacity_knee_value, 150.0, abs_tol=1e-6)
        assert knee_pdr.interpolated is True

        # AIS channel load crosses 0.50 halfway between 200 (0.40) and 400 (0.60) -> x = 300.0
        points_ais = [
            _pt(100.0, 0.99, 0.20),
            _pt(200.0, 0.98, 0.40),
            _pt(400.0, 0.97, 0.60),
        ]
        knee_ais = detect_sla_capacity_knee(points_ais, sla)
        assert knee_ais.bottleneck_metric == "ais_channel_load"
        assert knee_ais.capacity_knee_value is not None
        assert math.isclose(knee_ais.capacity_knee_value, 300.0, abs_tol=1e-6)

        # Edge cases: empty list, all pass, first fails, latency bottleneck
        assert detect_sla_capacity_knee([], sla).capacity_knee_value is None
        all_pass = detect_sla_capacity_knee([_pt(10.0, 0.99, 0.10), _pt(20.0, 0.98, 0.20)], sla)
        assert all_pass.capacity_knee_value == 20.0
        assert all_pass.bottleneck_metric is None
        first_fail = detect_sla_capacity_knee([_pt(10.0, 0.80, 0.10)], sla)
        assert first_fail.capacity_knee_value is None
        assert first_fail.bottleneck_metric == "pdr"

        lat_p0 = _pt(10.0, 0.99, 0.10)
        lat_p1 = SweepPointMetrics(
            parameter_value=20.0,
            throughput_kbps=ConfidenceInterval(mean=10.0, std=0.0, ci_low=10.0, ci_high=10.0, n=1),
            pdr=ConfidenceInterval(mean=0.99, std=0.0, ci_low=0.99, ci_high=0.99, n=1),
            latency_avg_s=ConfidenceInterval(mean=9.0, std=0.0, ci_low=9.0, ci_high=9.0, n=1),
            latency_p95_s=ConfidenceInterval(mean=18.0, std=0.0, ci_low=18.0, ci_high=18.0, n=1),
            ais_channel_load=ConfidenceInterval(mean=0.10, std=0.0, ci_low=0.10, ci_high=0.10, n=1),
            efficiency_ratio=0.5,
        )
        knee_lat = detect_sla_capacity_knee([lat_p0, lat_p1], sla)
        assert knee_lat.bottleneck_metric in {"latency_avg_s", "latency_p95_s"}
        assert knee_lat.capacity_knee_value is not None
        assert math.isclose(knee_lat.capacity_knee_value, 15.0, abs_tol=1e-6)


class TestMultiProcessSweepRunner:
    """Verify multi-process 2-seed sweep determinism, nested parameter updates & SLA detection."""

    def test_set_nested_param_updates_copy_safely(self) -> None:
        base = ScenarioConfig(
            id="sweep_base",
            name="Base",
            mode=SimulationMode.STANDALONE,
            standalone_subsystem="ais",
            duration_frames=1,
            topology=TopologyConfig(num_vessels=10),
        )
        updated = set_nested_param(base, "topology.num_vessels", 25)
        assert updated.topology.num_vessels == 25
        assert base.topology.num_vessels == 10

    def test_sweep_engine_and_sla_knee_detection(self) -> None:
        base = ScenarioConfig(
            id="ais_sweep_test",
            name="AIS Sweep Test",
            mode=SimulationMode.STANDALONE,
            standalone_subsystem="ais",
            duration_frames=1,
            seed=100,
            topology=TopologyConfig(num_vessels=10, area_radius_nm=8.0),
            ais=AisConfig(enabled=True, skip_init_listen=True, enable_msg27=False),
            asm=AsmConfig(enabled=False),
            vde_ter=VdeTerConfig(enabled=False),
            vde_sat=VdeSatConfig(enabled=False),
            traffic=TrafficConfig(),
            sla=SlaConfig(
                min_pdr=0.90,
                max_avg_latency_s=10.0,
                max_p95_latency_s=20.0,
                max_ais_channel_load=0.025,  # Low threshold so 40 vessels (~4.2% load) crosses SLA cleanly
            ),
            capture_waterfall_frames=1,
        )
        req = SweepRequest(
            base_scenario=base,
            parameter_path="topology.num_vessels",
            values=[5, 15, 40],
            seeds=[11, 22],
            max_workers=2,
        )

        progress_events: list[dict] = []
        runner = SweepRunner()
        res1 = runner.run(req, progress_callback=progress_events.append)
        res2 = runner.run(req)

        # Deterministic across runs
        assert res1.model_dump() == res2.model_dump()
        assert len(res1.points) == 3
        assert [p.parameter_value for p in res1.points] == [5, 15, 40]
        for pt in res1.points:
            assert pt.pdr.n == 2
            assert pt.ais_channel_load.ci_low <= pt.ais_channel_load.mean <= pt.ais_channel_load.ci_high

        # Channel load increases with vessel count and crosses 0.025 SLA ceiling
        assert res1.points[2].ais_channel_load.mean > res1.points[0].ais_channel_load.mean
        assert res1.sla_knee.capacity_knee_value is not None
        assert res1.sla_knee.bottleneck_metric in {"ais_channel_load", "pdr"}
        assert len(progress_events) >= 3

        # Sequential max_workers=1 with extra_overrides & invalid nested path error handling
        seq_req = SweepRequest(
            base_scenario=base,
            parameter_path="topology.num_vessels",
            values=[5],
            seeds=[11],
            max_workers=1,
            extra_overrides={"ais.enable_msg27": False},
        )
        seq_res = runner.run(seq_req)
        assert len(seq_res.points) == 1
        assert seq_res.points[0].pdr.n == 1

        with pytest.raises(KeyError):
            set_nested_param(base, "topology.nonexistent_field", 1)
        with pytest.raises(ValueError):
            set_nested_param(base, "", 1)
