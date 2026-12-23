"""Pydantic v2 scenario, topology, protocol, traffic, SLA & sweep schemas (DESIGN.md § 6)."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

CUSTOM_SCENARIO_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def validate_custom_scenario_id(scenario_id: str) -> str:
    """Validate a custom scenario ID against strict alphanumeric/underscore/hyphen rules."""
    if not CUSTOM_SCENARIO_ID_RE.match(scenario_id):
        raise ValueError(
            "Invalid scenario id: must start with alphanumeric and contain only [A-Za-z0-9_-] (max 64 chars)"
        )
    return scenario_id

from vdes_sim.core.constants import (
    LEO_DEFAULT_ALTITUDE_KM,
    SAT_DEFAULT_TX_POWER_42KHZ_TABLE59_DBW,
    VDE_SAT_RAC_15MIN_ACCESS_LIMIT,
)
from vdes_sim.core.types import PerModelType, SubsystemType


class SimulationMode(str, Enum):
    """Execution mode: single isolated subsystem or coupled multi-mode transceiver (SPEC.md § 1.3)."""

    STANDALONE = "standalone"
    COUPLED = "coupled"


class ShoreStationSpec(BaseModel):
    """Configuration for a terrestrial AIS/ASM/VDE-TER shore control station."""

    node_id: int = Field(default=10000, ge=1)
    mmsi: int = Field(default=2190001, ge=1)
    name: str = "ShoreControl"
    lat_deg: float = Field(default=0.0, ge=-90.0, le=90.0)
    lon_deg: float = Field(default=0.0, ge=-180.0, le=180.0)
    antenna_height_m: float = Field(default=50.0, gt=0.0)
    coverage_radius_nm: float = Field(default=25.0, gt=0.0)
    tx_power_w: float = Field(default=12.5, gt=0.0)


class LeoSatelliteSpec(BaseModel):
    """Configuration for a 600 km LEO VDE-SAT / satellite-AIS payload (M.2092-2 § A5-2.1)."""

    node_id: int = Field(default=20000, ge=1)
    sat_id: int = Field(default=1, ge=1)
    subsatellite_lat_deg: float = Field(default=-2.0, ge=-90.0, le=90.0)
    subsatellite_lon_deg: float = Field(default=0.0, ge=-180.0, le=180.0)
    altitude_km: float = Field(default=LEO_DEFAULT_ALTITUDE_KM, gt=100.0)
    inclination_deg: float = 97.8
    ground_track_bearing_deg: float = 12.0
    orbital_speed_kms: float = 7.56
    half_duplex: bool = True
    tx_power_dbw: float = SAT_DEFAULT_TX_POWER_42KHZ_TABLE59_DBW
    min_elevation_deg: float = Field(default=0.0, ge=0.0, le=89.0)


class TopologyConfig(BaseModel):
    """Geographic area, vessel fleet composition, shore stations, and LEO satellites."""

    num_vessels: int = Field(default=50, ge=1, le=10000)
    center_lat_deg: float = Field(default=0.0, ge=-90.0, le=90.0)
    center_lon_deg: float = Field(default=0.0, ge=-180.0, le=180.0)
    area_radius_nm: float = Field(default=15.0, gt=0.0)
    min_distance_nm: float = Field(default=0.0, ge=0.0)
    max_distance_nm: float | None = Field(default=None, gt=0.0)
    class_a_ratio: float = Field(default=0.60, ge=0.0, le=1.0)
    class_b_so_ratio: float = Field(default=0.25, ge=0.0, le=1.0)
    class_b_cs_ratio: float = Field(default=0.15, ge=0.0, le=1.0)
    speed_min_knots: float = Field(default=4.0, ge=0.0)
    speed_max_knots: float = Field(default=18.0, ge=0.0)
    anchored_ratio: float = Field(default=0.10, ge=0.0, le=1.0)
    turning_ratio: float = Field(default=0.15, ge=0.0, le=1.0)
    shore_stations: list[ShoreStationSpec] = Field(default_factory=list)
    leo_satellites: list[LeoSatelliteSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_ratios_and_distances(self) -> TopologyConfig:
        total_ratio = self.class_a_ratio + self.class_b_so_ratio + self.class_b_cs_ratio
        if total_ratio <= 0.0:
            raise ValueError("Sum of vessel class ratios must be > 0")
        if self.speed_max_knots < self.speed_min_knots:
            raise ValueError("speed_max_knots must be >= speed_min_knots")
        if self.max_distance_nm is not None and self.max_distance_nm < self.min_distance_nm:
            raise ValueError("max_distance_nm must be >= min_distance_nm")
        return self


class PhyConfig(BaseModel):
    """Physical layer propagation, noise floor, PER mapping, and half-duplex constraints."""

    per_model: PerModelType = PerModelType.SIGMOID
    propagation_model: str = "maritime_two_ray"
    ship_noise_mode: Literal["ship_emi", "clean"] = "ship_emi"
    shadowing_std_db: float = Field(default=0.0, ge=0.0, le=20.0)
    sat_external_i0_dbw_hz: float | None = Field(default=None, ge=-230.0, le=-140.0)
    colocated_half_duplex: bool = True  # M.2092-2 § A4-4.19.1
    enforce_tbb_spectrum_sharing: bool = True  # M.2092-2 Annex 6 § A6-4


class AisConfig(BaseModel):
    """ITU-R M.1371-6 AIS subsystem parameters."""

    enabled: bool = True
    enable_msg27: bool = True
    enable_static_msg5: bool = False
    skip_init_listen: bool = True
    reporting_interval_ref_s: float = Field(default=10.0, gt=0.0)


class AsmConfig(BaseModel):
    """ITU-R M.2092-2 Annex 3 ASM subsystem parameters."""

    enabled: bool = True
    skip_init_listen: bool = True
    use_fec: bool = True
    default_link_id: int = Field(default=7, ge=1, le=7)
    tx_power_w: float = Field(default=12.5, gt=0.0)
    enable_satellite_uplink: bool = False  # M.2092-2 Table 7 Link ID 4 (8 ms guard)
    satellite_uplink_ratio: float = Field(default=1.0, ge=0.0, le=1.0)


class VdeTerConfig(BaseModel):
    """ITU-R M.2092-2 Annex 4 VDE-TER subsystem parameters."""

    enabled: bool = True
    bandwidth_khz: Literal[25, 50, 100] = 100
    initial_link_id: int | None = Field(default=None, ge=11, le=19)
    duplex: bool = True
    enable_idle_lc_borrowing: bool = False  # M.2092-2 § A4-4.25
    max_lcs_per_vessel: int = Field(default=1, ge=1, le=5)  # M.2092-2 § A4-4.19.1
    acm_policy: str = "threshold_hysteresis"
    scheduler: str = "fifo"
    rac_backoff_policy: str = "standard_fixed_si"
    ais_conflict_avoidance: bool = True


class VdeSatConfig(BaseModel):
    """ITU-R M.2092-2 Annex 5 VDE-SAT subsystem parameters."""

    enabled: bool = False
    pair_id: Literal["A", "B", "C", "D", "E", "F"] = "A"
    half_duplex: bool = True
    enable_variable_short_messages: bool = False  # M.2092-2 Table 72 Field 12 (#37/#38)
    additional_rac_link_ids: list[int] = Field(default_factory=lambda: [21, 22, 23, 24])
    rac_15min_access_limit: int = Field(default=VDE_SAT_RAC_15MIN_ACCESS_LIMIT, ge=1)
    enforce_pfd_mask: bool = True  # M.2092-2 § A1-2.1, Tables 57-58
    acm_policy: str = "sat_threshold_hysteresis"
    scheduler: str = "fifo"
    rac_backoff_policy: str = "sat_load_adaptive_mac_si"
    ul_link_id_ref: int = Field(default=24, ge=21, le=24)
    dl_long_link_id_ref: int = Field(default=27, ge=25, le=29)
    dl_short_link_id_ref: int | None = Field(default=34, ge=32, le=34)


class TrafficConfig(BaseModel):
    """Workload arrival generators for short messages and long sessions (SPEC.md § 5.1)."""

    generator: Literal["poisson", "periodic", "burst_storm"] = "poisson"
    ais_ratdma_rate_per_vessel_per_min: float = Field(default=0.0, ge=0.0)
    asm_short_rate_per_vessel_per_min: float = Field(default=0.8, ge=0.0)
    asm_payload_bits: int = Field(default=512, ge=32, le=12000)
    asm_addressed_ratio: float = Field(default=0.5, ge=0.0, le=1.0)
    vde_ter_short_rate_per_vessel_per_min: float = Field(default=1.5, ge=0.0)
    vde_ter_short_payload_bytes: int = Field(default=100, ge=1, le=650)
    vde_ter_short_ack_ratio: float = Field(default=0.7, ge=0.0, le=1.0)
    vde_ter_long_rate_per_vessel_per_min: float = Field(default=0.15, ge=0.0)
    vde_ter_long_payload_bytes: int = Field(default=3072, ge=64, le=500000)
    vde_ter_s2s_ratio: float = Field(default=0.25, ge=0.0, le=1.0)
    vde_sat_ul_short_rate_per_vessel_per_min: float = Field(default=0.4, ge=0.0)
    vde_sat_ul_short_payload_bytes: int = Field(default=5, ge=1, le=932)
    vde_sat_ul_short_payload_tiers: list[int] = Field(default_factory=list)
    vde_sat_ul_short_ack_ratio: float = Field(default=0.5, ge=0.0, le=1.0)
    vde_sat_ul_long_rate_per_vessel_per_min: float = Field(default=0.05, ge=0.0)
    vde_sat_ul_long_payload_bytes: int = Field(default=2048, ge=64, le=500000)
    vde_sat_dl_long_rate_per_min: float = Field(default=0.5, ge=0.0)
    vde_sat_dl_long_payload_bytes: int = Field(default=8192, ge=64, le=500000)
    storm_start_slot: int = Field(default=200, ge=0)
    storm_end_slot: int = Field(default=950, ge=1)
    storm_msgs_per_vessel: int = Field(default=2, ge=1, le=20)

    @field_validator("vde_sat_ul_short_payload_tiers")
    @classmethod
    def _validate_sat_short_tiers(cls, v: list[int]) -> list[int]:
        for size in v:
            if not (1 <= size <= 932):
                raise ValueError(
                    f"vde_sat_ul_short_payload_tiers entries must be in [1, 932] bytes, got {size}"
                )
        return v

    @model_validator(mode="after")
    def _validate_storm_window(self) -> TrafficConfig:
        if self.storm_end_slot <= self.storm_start_slot:
            raise ValueError("storm_end_slot must be > storm_start_slot")
        return self


class SlaConfig(BaseModel):
    """Service-Level Agreement thresholds for empirical capacity knee detection (SPEC.md § 5.3)."""

    min_pdr: float = Field(default=0.95, ge=0.0, le=1.0)
    max_avg_latency_s: float = Field(default=5.0, gt=0.0)
    max_p95_latency_s: float = Field(default=10.0, gt=0.0)
    max_ais_channel_load: float = Field(default=0.50, ge=0.0, le=1.0)


class ScenarioConfig(BaseModel):
    """Complete serializable simulation scenario configuration (YAML / JSON)."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    mode: SimulationMode = SimulationMode.COUPLED
    standalone_subsystem: SubsystemType | None = None
    duration_frames: int = Field(default=2, ge=1, le=120)
    seed: int = 42
    topology: TopologyConfig = Field(default_factory=TopologyConfig)
    phy: PhyConfig = Field(default_factory=PhyConfig)
    ais: AisConfig = Field(default_factory=AisConfig)
    asm: AsmConfig = Field(default_factory=AsmConfig)
    vde_ter: VdeTerConfig = Field(default_factory=VdeTerConfig)
    vde_sat: VdeSatConfig = Field(default_factory=VdeSatConfig)
    traffic: TrafficConfig = Field(default_factory=TrafficConfig)
    sla: SlaConfig = Field(default_factory=SlaConfig)
    capture_waterfall_frames: int | None = Field(default=None, ge=0, le=120)

    @model_validator(mode="after")
    def _validate_mode_consistency(self) -> ScenarioConfig:
        if self.mode == SimulationMode.STANDALONE and self.standalone_subsystem is None:
            # Default to first enabled subsystem if caller did not explicitly specify one
            if self.ais.enabled:
                self.standalone_subsystem = SubsystemType.AIS
            elif self.asm.enabled:
                self.standalone_subsystem = SubsystemType.ASM
            elif self.vde_ter.enabled:
                self.standalone_subsystem = SubsystemType.VDE_TER
            elif self.vde_sat.enabled:
                self.standalone_subsystem = SubsystemType.VDE_SAT
            else:
                raise ValueError("Standalone mode requires standalone_subsystem or an enabled subsystem")
        return self

    def active_subsystems(self) -> list[SubsystemType]:
        """Return ordered list of active subsystems for the configured mode."""
        if self.mode == SimulationMode.STANDALONE:
            assert self.standalone_subsystem is not None
            return [self.standalone_subsystem]
        active: list[SubsystemType] = []
        if self.ais.enabled:
            active.append(SubsystemType.AIS)
        if self.asm.enabled:
            active.append(SubsystemType.ASM)
        if self.vde_ter.enabled:
            active.append(SubsystemType.VDE_TER)
        if self.vde_sat.enabled:
            active.append(SubsystemType.VDE_SAT)
        return active


class ScenarioSummary(BaseModel):
    """Compact summary entry returned by GET /api/v1/scenarios."""

    id: str
    name: str
    description: str
    mode: SimulationMode
    num_vessels: int
    duration_frames: int
    active_subsystems: list[SubsystemType]
    source: Literal["builtin", "custom"] = "builtin"
    updated_at: float | None = None


class ScenarioValidationResult(BaseModel):
    """Validation output returned by POST /api/v1/scenarios/validate."""

    valid: bool
    errors: list[str] = Field(default_factory=list)
    normalized: ScenarioConfig | None = None


class SweepRequest(BaseModel):
    """Multi-parameter Monte Carlo sweep specification (DESIGN.md § 5 & § 6)."""

    base_scenario: ScenarioConfig
    parameter_path: str = Field(default="topology.num_vessels", min_length=1)
    values: list[float | int | bool | str] = Field(min_length=1)
    seeds: list[int] = Field(default_factory=lambda: [42, 43], min_length=1)
    max_workers: int | None = Field(default=None, ge=1, le=32)
    sla: SlaConfig | None = None
    extra_overrides: dict[str, Any] = Field(default_factory=dict)
