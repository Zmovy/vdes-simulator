"""Phase 6 TDD Suite 2: Preset YAML Scenarios, Schema Validation & End-to-End Execution.

Covers SPEC.md § 5.2:
- port_dense.yaml
- coastal_transition.yaml
- open_ocean_sat.yaml
- emergency_storm.yaml
"""

from __future__ import annotations

import pytest

from vdes_sim.coupling.simulator import VdesSimulator
from vdes_sim.scenarios.loader import (
    list_preset_scenarios,
    load_preset_scenario,
    parse_and_validate_scenario,
)

EXPECTED_PRESET_IDS = {
    "port_dense",
    "coastal_transition",
    "open_ocean_sat",
    "emergency_storm",
}


class TestPresetScenariosAndValidation:
    """Verify all 4 built-in YAML scenarios load, validate, and execute cleanly."""

    def test_four_preset_scenarios_listed_and_valid(self) -> None:
        summaries = list_preset_scenarios()
        ids = {s.id for s in summaries}
        assert EXPECTED_PRESET_IDS.issubset(ids)
        for sid in EXPECTED_PRESET_IDS:
            cfg = load_preset_scenario(sid)
            assert cfg.id == sid
            assert cfg.duration_frames >= 1
            assert cfg.topology.num_vessels > 0

    @pytest.mark.parametrize(
        "scenario_id",
        ["port_dense", "coastal_transition", "open_ocean_sat", "emergency_storm"],
    )
    def test_four_preset_scenarios_load_and_run(self, scenario_id: str) -> None:
        cfg = load_preset_scenario(scenario_id)
        # Scale down vessel count and duration slightly for fast CI test execution while keeping full protocol paths
        fast_cfg = cfg.model_copy(
            update={
                "duration_frames": 1,
                "topology": cfg.topology.model_copy(
                    update={"num_vessels": min(cfg.topology.num_vessels, 18)}
                ),
            }
        )
        result = VdesSimulator(fast_cfg).run()

        assert result.scenario_id == scenario_id
        assert result.total_slots == 2250
        assert result.num_vessels == fast_cfg.topology.num_vessels
        assert 0.0 <= result.overall.pdr <= 1.0
        assert result.overall.throughput_kbps >= 0.0
        assert result.efficiency_attribution.theoretical_upper_bound_kbps > 0.0
        assert len(result.subsystems) >= 1
        assert sum(m.tx_bursts for m in result.subsystems.values()) > 0

    def test_yaml_and_json_scenario_validator(self) -> None:
        valid_yaml = """
id: custom_demo
name: Custom Demo
mode: coupled
duration_frames: 1
seed: 99
topology:
  num_vessels: 10
  area_radius_nm: 15.0
"""
        ok = parse_and_validate_scenario(valid_yaml)
        assert ok.valid is True
        assert ok.errors == []
        assert ok.normalized is not None
        assert ok.normalized.id == "custom_demo"
        assert ok.normalized.topology.num_vessels == 10

        # Invalid negative vessel count
        bad_yaml = """
id: broken
name: Broken
topology:
  num_vessels: -5
"""
        bad = parse_and_validate_scenario(bad_yaml)
        assert bad.valid is False
        assert len(bad.errors) >= 1
        assert bad.normalized is None

        # Malformed YAML syntax
        malformed = "id: [unclosed"
        bad_syn = parse_and_validate_scenario(malformed)
        assert bad_syn.valid is False
        assert len(bad_syn.errors) >= 1
