"""Unified Slot-Stepped DES Simulator driving Standalone & Full-Stack Coupled modes.

Implements the 5-stage deterministic per-slot pipeline (DESIGN.md § 2.2):
1. Kinematics & Traffic Generation (Poisson / Periodic / Burst-Storm)
2. TX Proposal Collection across enabled ProtocolEngine instances
3. Node-Level Multi-Mode Coexistence Arbitration (P1 AIS > P2 ASM > P3 VDE-TER > P4 VDE-SAT)
4. Vectorized PHY Propagation, Capture/PER Evaluation & Half-Duplex Self-Interference Blocking
5. Protocol State Delivery, 2250-Slot Waterfall Telemetry & Efficiency Loss Attribution
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from vdes_sim.analytics.bounds import AnalyticalBoundsSummary, compute_all_subsystem_bounds
from vdes_sim.core.clock import SimClock
from vdes_sim.core.constants import (
    AIS_CO_CHANNEL_REJECTION_DB,
    AIS_DEFAULT_DATA_BITS,
    AIS_SENSITIVITY_DBM,
    CHANNEL_SPECS,
    LINK_ID_SPECS,
    NAUTICAL_MILE_KM,
    SAT_N0_DBM_HZ,
    SHIP_N0_DBM_HZ,
    SHIP_N0_PLUS_I0_DBM_HZ,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
)
from vdes_sim.core.entities import LeoSatellite, NavStatus, ShoreStation, VesselClass, VesselNode
from vdes_sim.core.types import (
    ChannelId,
    GeoPoint,
    PreemptReason,
    RxBurstEvent,
    SlotContext,
    SubsystemType,
    TxProposal,
)
from vdes_sim.phy.geometry import (
    haversine_distance_matrix_km,
    haversine_distance_nm,
    leo_elevation_and_slant_range,
    propagation_delay_ms,
)
from vdes_sim.phy.link_budget import (
    MaritimeTwoRayModel,
    compute_sat_downlink_budget,
    compute_sat_uplink_budget,
    terrestrial_path_loss_db,
)
from vdes_sim.phy.medium import evaluate_ais_reception, evaluate_vdes_reception
from vdes_sim.plugins.base import (
    DEFAULT_PLUGIN_REGISTRY,
    BasePropagationModel,
    BaseTrafficGenerator,
    ProtocolEngine,
)
from vdes_sim.protocols.ais.access import RatdmaMessage
from vdes_sim.protocols.ais.engine import AisEngineConfig, AisProtocolEngine
from vdes_sim.protocols.asm.engine import AsmEngineConfig, AsmMessageRequest, AsmProtocolEngine
from vdes_sim.protocols.asm.slot_selection import AsmMessageType
from vdes_sim.protocols.vde_sat.engine import (
    VdeSatEngineConfig,
    VdeSatLongSessionRequest,
    VdeSatProtocolEngine,
)
from vdes_sim.protocols.vde_sat.slotmap import ChannelPairId, VdeSatMessageType
from vdes_sim.protocols.vde_ter.engine import (
    VdeTerEngineConfig,
    VdeTerLongSessionRequest,
    VdeTerProtocolEngine,
    VdeTerShortMessageRequest,
)
from vdes_sim.protocols.vde_ter.slotmap import VdeTerMessageType
from vdes_sim.coupling.arbiter import SharedSlotLedger, TransceiverArbiter
from vdes_sim.scenarios.schema import ScenarioConfig, SimulationMode

# ---------------------------------------------------------------------------
# Built-in Traffic Generator & Shadowing Propagation Plugins (DESIGN.md § 4)
# ---------------------------------------------------------------------------


class PoissonTrafficGenerator(BaseTrafficGenerator):
    """Memoryless Poisson arrival generator per node per slot (SPEC.md § 5.1)."""

    def __init__(self, rate_per_node_per_min: float = 1.0) -> None:
        self.rate_per_node_per_min = max(0.0, rate_per_node_per_min)

    def generate_arrivals(
        self,
        global_slot: int,
        node_ids: list[int],
        rng: Any,
    ) -> list[dict[str, Any]]:
        if self.rate_per_node_per_min <= 0.0 or not node_ids:
            return []
        lam_per_slot = self.rate_per_node_per_min / float(SLOTS_PER_FRAME)
        counts = rng.poisson(lam_per_slot, size=len(node_ids))
        arrivals: list[dict[str, Any]] = []
        for idx, count in enumerate(counts):
            if count > 0:
                nid = node_ids[idx]
                for _ in range(int(count)):
                    arrivals.append({"node_id": nid, "global_slot": global_slot})
        return arrivals


class PeriodicTrafficGenerator(BaseTrafficGenerator):
    """Deterministic staggered periodic arrival generator (SPEC.md § 5.1)."""

    def __init__(self, period_slots: int = 375, stagger: bool = False) -> None:
        self.period_slots = max(1, period_slots)
        self.stagger = stagger

    def generate_arrivals(
        self,
        global_slot: int,
        node_ids: list[int],
        rng: Any,
    ) -> list[dict[str, Any]]:
        arrivals: list[dict[str, Any]] = []
        for idx, nid in enumerate(node_ids):
            offset = (idx * 7) % self.period_slots if self.stagger else 0
            if global_slot > 0 and (global_slot - offset) % self.period_slots == 0:
                arrivals.append({"node_id": nid, "global_slot": global_slot})
        return arrivals


class BurstStormTrafficGenerator(BaseTrafficGenerator):
    """Windowed high-concurrency emergency storm burst generator (SPEC.md § 5.1 & § 5.2).

    Differentiates short emergency message storms from long-session requests so long
    transfers scale proportionally to their configured arrival rate instead of firing
    uniformly on every vessel simultaneously.
    """

    def __init__(
        self,
        start_slot: int = 200,
        end_slot: int = 950,
        burst_count_per_node: int = 2,
        *,
        rate_per_node_per_min: float | None = None,
        is_long_session: bool = False,
    ) -> None:
        self.start_slot = max(0, start_slot)
        self.end_slot = max(self.start_slot + 1, end_slot)
        self.burst_count_per_node = max(1, burst_count_per_node)
        self.rate_per_node_per_min = rate_per_node_per_min
        self.is_long_session = is_long_session
        self._schedule: dict[int, list[int]] | None = None

    def _ensure_schedule(self, node_ids: list[int], rng: Any) -> dict[int, list[int]]:
        if self._schedule is None:
            sched: dict[int, list[int]] = {}
            if self.is_long_session:
                # Long sessions during an emergency storm: trigger a realistic rate-scaled
                # subset of vessels inside the storm window rather than N*burst_count_per_node
                rate = self.rate_per_node_per_min if self.rate_per_node_per_min is not None else 0.1
                win_min = max(0.15, (self.end_slot - self.start_slot) / float(SLOTS_PER_FRAME))
                target = int(round(len(node_ids) * rate * win_min * max(1, self.burst_count_per_node)))
                total_sessions = max(2, min(len(node_ids), max(4, target), 24))
                chosen_nodes = rng.choice(node_ids, size=min(total_sessions, len(node_ids)), replace=False)
                for nid in chosen_nodes:
                    s = int(rng.integers(self.start_slot, self.end_slot))
                    sched.setdefault(s, []).append(int(nid))
            else:
                # Short emergency storm messages: rate-modulated concurrency across fleet
                if self.rate_per_node_per_min is not None and self.rate_per_node_per_min < 0.6:
                    frac = min(1.0, max(0.25, self.rate_per_node_per_min / 0.6))
                    k = max(1, int(round(len(node_ids) * frac)))
                    active_nodes = [int(x) for x in rng.choice(node_ids, size=k, replace=False)]
                    per_node = max(1, (self.burst_count_per_node + 1) // 2)
                else:
                    active_nodes = list(node_ids)
                    per_node = self.burst_count_per_node
                for nid in active_nodes:
                    slots = rng.integers(self.start_slot, self.end_slot, size=per_node)
                    for s in slots:
                        sched.setdefault(int(s), []).append(nid)
            self._schedule = sched
        return self._schedule

    def generate_arrivals(
        self,
        global_slot: int,
        node_ids: list[int],
        rng: Any,
    ) -> list[dict[str, Any]]:
        if global_slot < self.start_slot or global_slot >= self.end_slot or not node_ids:
            return []
        sched = self._ensure_schedule(node_ids, rng)
        nids = sched.get(global_slot)
        if not nids:
            return []
        return [{"node_id": nid, "global_slot": global_slot} for nid in nids]


class LogNormalShadowingWrapper(BasePropagationModel):
    """Zero-mean log-normal shadowing wrapper around a base terrestrial propagation model."""

    def __init__(
        self,
        base_model: BasePropagationModel | None = None,
        std_db: float = 4.0,
        seed: int = 42,
    ) -> None:
        self.base_model = base_model if base_model is not None else MaritimeTwoRayModel()
        self.std_db = max(0.0, std_db)
        self._rng = np.random.default_rng(seed)

    def path_loss_db(
        self,
        distance_km: float,
        freq_mhz: float,
        *,
        h_tx_m: float = 15.0,
        h_rx_m: float = 15.0,
        elevation_deg: float | None = None,
    ) -> float:
        base = self.base_model.path_loss_db(
            distance_km, freq_mhz, h_tx_m=h_tx_m, h_rx_m=h_rx_m, elevation_deg=elevation_deg
        )
        if self.std_db <= 0.0:
            return base
        return base + float(self._rng.normal(0.0, self.std_db))


for _t_name, _t_cls in (
    ("poisson", PoissonTrafficGenerator),
    ("periodic", PeriodicTrafficGenerator),
    ("burst_storm", BurstStormTrafficGenerator),
):
    DEFAULT_PLUGIN_REGISTRY.register("traffic", _t_name, _t_cls, overwrite=True)

DEFAULT_PLUGIN_REGISTRY.register(
    "propagation", "log_normal_shadowing", LogNormalShadowingWrapper, overwrite=True
)


# ---------------------------------------------------------------------------
# Result & Telemetry Schemas (Pydantic v2 for clean JSON/WS/API serialization)
# ---------------------------------------------------------------------------


class SlotWaterfallEvent(BaseModel):
    """Single aggregated slot-occupancy unit for the 2250-slot waterfall heatmap (DESIGN.md § 7.1)."""

    frame: int
    slot: int
    lane: str
    status: str  # success | collision | retransmit | signaling | quiet | preempted | self_interference
    subsystem: str
    tx_node_id: int
    mmsi: int = 0
    link_id: int | None = None
    sinr_db: float | None = None
    sinr_avg_db: float | None = None
    msg_type: str = ""
    num_slots: int = 1
    tx_count: int = 1
    collision_count: int = 0
    preempted_count: int = 0


DEFAULT_MAX_WATERFALL_FRAMES: int = 12

# Status merge precedence when multiple RF events occupy the same (frame, lane, slot, num_slots):
# Half-duplex self-interference / cross-system preemption / co-channel collision > ARQ retransmit >
# control signaling > quiet > normal successful TX.
_WATERFALL_STATUS_PRIORITY: dict[str, int] = {
    "success": 1,
    "quiet": 2,
    "signaling": 3,
    "retransmit": 4,
    "collision": 5,
    "preempted": 6,
    "self_interference": 7,
}


class WaterfallData(BaseModel):
    """Per-frame 2250-slot waterfall payload across all physical/logical RF lanes."""

    total_frames: int = 1
    captured_frames: list[int] = Field(default_factory=list)
    frame_event_counts: dict[int, int] = Field(default_factory=dict)
    frame_raw_event_counts: dict[int, int] = Field(default_factory=dict)
    lanes: list[str] = Field(
        default_factory=lambda: [
            "ais1",
            "ais2",
            "ch75",
            "ch76",
            "asm1",
            "asm2",
            "vde_ter_lower",
            "vde_ter_upper",
            "vde_sat_ul",
            "vde_sat_dl",
        ]
    )
    events: list[SlotWaterfallEvent] = Field(default_factory=list)


class EfficiencyLossAttribution(BaseModel):
    """Decomposition of theoretical upper bound vs measured goodput (SPEC.md § 5.3)."""

    theoretical_upper_bound_kbps: float
    measured_throughput_kbps: float
    efficiency_ratio: float
    signaling_overhead_kbps: float
    collision_and_backoff_loss_kbps: float
    phy_error_and_arq_loss_kbps: float
    quiet_and_preemption_loss_kbps: float
    idle_or_underload_gap_kbps: float


class LatencyCdfPoint(BaseModel):
    """Single point on the empirical latency CDF curve."""

    latency_s: float
    cdf: float


class SubsystemMetrics(BaseModel):
    """Aggregated performance and protocol metrics for a single active subsystem."""

    subsystem: str
    tx_bursts: int = 0
    rx_attempts: int = 0
    rx_decoded: int = 0
    rx_collisions: int = 0
    rx_captured: int = 0
    pdr: float = 1.0
    throughput_kbps: float = 0.0
    spatial_aggregate_goodput_kbps: float | None = None
    spatial_reuse_factor: float | None = None
    goodput_scope: str | None = None
    channel_load: float = 0.0
    latency_avg_s: float = 0.0
    latency_p50_s: float = 0.0
    latency_p95_s: float = 0.0
    latency_p99_s: float = 0.0
    preempted_count: int = 0
    self_interference_blocked_count: int = 0


class OverallMetrics(BaseModel):
    """Combined cross-subsystem simulation headline metrics."""

    pdr: float = 1.0
    throughput_kbps: float = 0.0
    latency_avg_s: float = 0.0
    latency_p50_s: float = 0.0
    latency_p95_s: float = 0.0
    latency_p99_s: float = 0.0
    ais_channel_load: float = 0.0
    preempted_count: int = 0
    self_interference_blocked_count: int = 0
    total_tx_bursts: int = 0
    total_rx_collisions: int = 0


class ProtocolDiagnostics(BaseModel):
    """Subsystem-specific diagnostic telemetry for deep-dive dashboard charts."""

    ais_load_ch1: float = 0.0
    ais_load_ch2: float = 0.0
    ais_goodput_scope: str = "terrestrial_single_cell"
    ais_spatial_aggregate_goodput_kbps: float = 0.0
    ais_spatial_reuse_factor: float = 1.0
    ais_class_b_so_congested_frames: int = 0
    ais_intentional_reuse_count: int = 0
    ais_msg27_tx_count: int = 0
    ais_msg27_rx_decoded: int = 0
    ais_msg27_goodput_kbps: float = 0.0
    ais_msg27_ch75_tx_count: int = 0
    ais_msg27_ch76_tx_count: int = 0
    ais_msg27_ch75_decoded: int = 0
    ais_msg27_ch76_decoded: int = 0
    asm_load_ch1: float = 0.0
    asm_load_ch2: float = 0.0
    asm_quiet_time_triggers: int = 0
    asm_rate_limit_blocks: int = 0
    asm_sat_link4_tx_count: int = 0
    asm_sat_link4_rx_decoded: int = 0
    asm_goodput_scope: str = "terrestrial_single_cell"
    vde_ter_acm_link_changes: int = 0
    vde_ter_borrowed_lc_rac_tx: int = 0
    vde_ter_short_92_pdr: float = 1.0
    vde_ter_long_sessions_completed: int = 0
    vde_ter_s2s_relayed: int = 0
    vde_ter_s2s_direct: int = 0
    vde_ter_link_id_counts: dict[str, int] = Field(default_factory=dict)
    vde_sat_pfd_clamped_tx: int = 0
    vde_sat_rac_rate_limited: int = 0
    vde_sat_ul_var_short_tx: int = 0
    vde_sat_ul_sessions_completed: int = 0
    vde_sat_ul_sessions_failed: int = 0
    vde_sat_dl_sessions_completed: int = 0
    vde_sat_acm_link_changes: int = 0
    vde_sat_ul_link_id_counts: dict[str, int] = Field(default_factory=dict)
    vde_sat_dl_link_id_counts: dict[str, int] = Field(default_factory=dict)
    vde_sat_ul_msg_type_counts: dict[str, int] = Field(default_factory=dict)
    vde_sat_dl_msg_type_counts: dict[str, int] = Field(default_factory=dict)
    vde_sat_elevation_samples: list[dict[str, float]] = Field(default_factory=list)


class SimulationResult(BaseModel):
    """Complete output of a single VdesSimulator execution."""

    scenario_id: str
    scenario_name: str
    mode: SimulationMode
    seed: int
    duration_frames: int
    total_slots: int
    num_vessels: int
    overall: OverallMetrics
    subsystems: dict[str, SubsystemMetrics]
    theoretical_bounds: AnalyticalBoundsSummary
    efficiency_attribution: EfficiencyLossAttribution
    latency_cdf: list[LatencyCdfPoint] = Field(default_factory=list)
    waterfall: WaterfallData = Field(default_factory=WaterfallData)
    diagnostics: ProtocolDiagnostics = Field(default_factory=ProtocolDiagnostics)


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------


def _offset_geopoint_nm(origin: GeoPoint, dist_nm: float, bearing_deg: float) -> GeoPoint:
    """Compute a destination WGS-84 point offset by dist_nm along bearing_deg."""
    dist_km = dist_nm * NAUTICAL_MILE_KM
    # Local equirectangular approximation accurate within maritime corridor scales (< 1000 NM)
    bearing_rad = math.radians(bearing_deg)
    dlat = (dist_km * math.cos(bearing_rad)) / 111.32
    cos_lat = max(0.05, math.cos(math.radians(origin.lat_deg)))
    dlon = (dist_km * math.sin(bearing_rad)) / (111.32 * cos_lat)
    lat = max(-89.9, min(89.9, origin.lat_deg + dlat))
    lon = ((origin.lon_deg + dlon + 180.0) % 360.0) - 180.0
    return GeoPoint(lat_deg=lat, lon_deg=lon, altitude_m=origin.altitude_m)


def _channel_to_lane(channel: ChannelId) -> str:
    if channel == ChannelId.CH75:
        return "ch75"
    if channel == ChannelId.CH76:
        return "ch76"
    if channel.value.startswith("vde_sat_") and channel.value.endswith("_ul"):
        return "vde_sat_ul"
    if channel.value.startswith("vde_sat_") and channel.value.endswith("_dl"):
        return "vde_sat_dl"
    return channel.value


def _compute_latency_stats(samples: list[float]) -> tuple[float, float, float, float]:
    if not samples:
        return 0.0, 0.0, 0.0, 0.0
    arr = np.asarray(samples, dtype=np.float64)
    return (
        float(np.mean(arr)),
        float(np.percentile(arr, 50)),
        float(np.percentile(arr, 95)),
        float(np.percentile(arr, 99)),
    )


def _build_latency_cdf(samples: list[float], max_points: int = 40) -> list[LatencyCdfPoint]:
    if not samples:
        return []
    arr = np.sort(np.asarray(samples, dtype=np.float64))
    n = len(arr)
    if n <= max_points:
        return [
            LatencyCdfPoint(latency_s=round(float(v), 4), cdf=round((i + 1) / n, 4))
            for i, v in enumerate(arr)
        ]
    quantiles = np.linspace(0.0, 1.0, max_points)
    vals = np.quantile(arr, quantiles)
    return [
        LatencyCdfPoint(latency_s=round(float(v), 4), cdf=round(float(q), 4))
        for v, q in zip(vals, quantiles, strict=True)
    ]


def compute_bounds_for_scenario(config: ScenarioConfig) -> AnalyticalBoundsSummary:
    """Compute ITU analytical capacity upper bounds aligned with ScenarioConfig."""
    ter_lid = config.vde_ter.initial_link_id
    if ter_lid is None:
        ter_lid = {25: 13, 50: 16, 100: 19}[config.vde_ter.bandwidth_khz]
    sat_rac_lid = (
        min(config.vde_sat.additional_rac_link_ids)
        if config.vde_sat.enable_variable_short_messages
        and config.vde_sat.additional_rac_link_ids
        else 20
    )
    return compute_all_subsystem_bounds(
        ais_reporting_interval_s=config.ais.reporting_interval_ref_s,
        asm_link_id=config.asm.default_link_id,
        vde_ter_link_id=ter_lid,
        vde_ter_duplex=config.vde_ter.duplex,
        vde_ter_idle_lc_borrowing=config.vde_ter.enable_idle_lc_borrowing,
        vde_sat_ul_link_id=config.vde_sat.ul_link_id_ref,
        vde_sat_dl_long_link_id=config.vde_sat.dl_long_link_id_ref,
        vde_sat_dl_short_link_id=config.vde_sat.dl_short_link_id_ref,
        vde_sat_half_duplex=config.vde_sat.half_duplex,
        vde_sat_rac_link_id=sat_rac_lid,
    )


@dataclass(slots=True)
class _WaterfallBucket:
    """Mutable per-(frame, lane, slot, num_slots) aggregation cell."""

    frame: int
    slot: int
    lane: str
    num_slots: int
    status: str
    subsystem: str
    tx_node_id: int
    mmsi: int
    link_id: int | None
    msg_type: str
    tx_count: int = 1
    collision_count: int = 0
    preempted_count: int = 0
    sinr_min_db: float | None = None
    sinr_sum_db: float = 0.0
    sinr_samples: int = 0

    def to_event(self) -> SlotWaterfallEvent:
        sinr_min = round(self.sinr_min_db, 2) if self.sinr_min_db is not None else None
        sinr_avg = (
            round(self.sinr_sum_db / self.sinr_samples, 2) if self.sinr_samples > 0 else None
        )
        return SlotWaterfallEvent(
            frame=self.frame,
            slot=self.slot,
            lane=self.lane,
            status=self.status,
            subsystem=self.subsystem,
            tx_node_id=self.tx_node_id,
            mmsi=self.mmsi,
            link_id=self.link_id,
            sinr_db=sinr_min,
            sinr_avg_db=sinr_avg,
            msg_type=self.msg_type,
            num_slots=self.num_slots,
            tx_count=self.tx_count,
            collision_count=self.collision_count,
            preempted_count=self.preempted_count,
        )


class _WaterfallAggregator:
    """Lossless per-slot-unit waterfall aggregator preventing mid-frame head truncation."""

    def __init__(self, max_events_per_frame: int | None = None) -> None:
        self.max_events_per_frame = max_events_per_frame
        self._buckets_by_frame: dict[int, dict[tuple[str, int, int], _WaterfallBucket]] = {}
        self.frame_raw_event_counts: dict[int, int] = {}

    def ensure_frame(self, frame: int) -> None:
        self._buckets_by_frame.setdefault(frame, {})
        self.frame_raw_event_counts.setdefault(frame, 0)

    def record(
        self,
        *,
        frame: int,
        slot: int,
        lane: str,
        num_slots: int,
        status: str,
        subsystem: str,
        tx_node_id: int,
        mmsi: int,
        link_id: int | None,
        msg_type: str,
    ) -> tuple[int, str, int, int]:
        self.ensure_frame(frame)
        self.frame_raw_event_counts[frame] += 1
        span = max(1, num_slots)
        sub_key = (lane, slot, span)
        frame_map = self._buckets_by_frame[frame]
        bucket = frame_map.get(sub_key)
        if bucket is None:
            bucket = _WaterfallBucket(
                frame=frame,
                slot=slot,
                lane=lane,
                num_slots=span,
                status=status,
                subsystem=subsystem,
                tx_node_id=tx_node_id,
                mmsi=mmsi,
                link_id=link_id,
                msg_type=msg_type,
                tx_count=1,
                collision_count=1 if status == "collision" else 0,
                preempted_count=1 if status == "preempted" else 0,
            )
            frame_map[sub_key] = bucket
        else:
            bucket.tx_count += 1
            if status == "collision":
                bucket.collision_count += 1
            elif status == "preempted":
                bucket.preempted_count += 1
            if _WATERFALL_STATUS_PRIORITY.get(status, 0) > _WATERFALL_STATUS_PRIORITY.get(
                bucket.status, 0
            ):
                bucket.status = status
                bucket.subsystem = subsystem
                bucket.tx_node_id = tx_node_id
                bucket.mmsi = mmsi
                bucket.link_id = link_id
                bucket.msg_type = msg_type
        return (frame, lane, slot, span)

    def update_phy(
        self,
        key: tuple[int, str, int, int],
        *,
        sinr_db: float | None = None,
        status_override: str | None = None,
        tx_node_id: int | None = None,
        mmsi: int | None = None,
        link_id: int | None = None,
        msg_type: str | None = None,
    ) -> None:
        frame, lane, slot, span = key
        frame_map = self._buckets_by_frame.get(frame)
        if frame_map is None:
            return
        bucket = frame_map.get((lane, slot, span))
        if bucket is None:
            return
        if sinr_db is not None and math.isfinite(sinr_db):
            bucket.sinr_min_db = (
                sinr_db if bucket.sinr_min_db is None else min(bucket.sinr_min_db, sinr_db)
            )
            bucket.sinr_sum_db += sinr_db
            bucket.sinr_samples += 1
        if status_override is not None:
            if status_override == "collision":
                bucket.collision_count += 1
            if _WATERFALL_STATUS_PRIORITY.get(status_override, 0) > _WATERFALL_STATUS_PRIORITY.get(
                bucket.status, 0
            ):
                bucket.status = status_override
                if tx_node_id is not None:
                    bucket.tx_node_id = tx_node_id
                if mmsi is not None:
                    bucket.mmsi = mmsi
                if link_id is not None:
                    bucket.link_id = link_id
                if msg_type is not None:
                    bucket.msg_type = msg_type

    def finalize(self) -> tuple[list[SlotWaterfallEvent], list[int], dict[int, int], dict[int, int]]:
        events: list[SlotWaterfallEvent] = []
        captured_frames = sorted(self._buckets_by_frame.keys())
        frame_event_counts: dict[int, int] = {}
        for f in captured_frames:
            buckets = sorted(
                self._buckets_by_frame[f].values(),
                key=lambda b: (b.slot, b.lane, b.num_slots),
            )
            if (
                self.max_events_per_frame is not None
                and len(buckets) > self.max_events_per_frame
            ):
                # Uniformly sample across the full 0..2249 slot timeline rather than head-truncating
                cap = self.max_events_per_frame
                if cap == 1:
                    buckets = [buckets[0]]
                else:
                    n = len(buckets)
                    idxs = [round(i * (n - 1) / (cap - 1)) for i in range(cap)]
                    seen: set[int] = set()
                    sampled: list[_WaterfallBucket] = []
                    for idx in idxs:
                        if idx not in seen:
                            seen.add(idx)
                            sampled.append(buckets[idx])
                    buckets = sampled
            frame_event_counts[f] = len(buckets)
            events.extend(b.to_event() for b in buckets)
        return events, captured_frames, frame_event_counts, dict(self.frame_raw_event_counts)


@dataclass(slots=True)
class _ActiveAirBurst:
    proposal: TxProposal
    start_slot: int
    end_slot: int  # Inclusive last global slot
    waterfall_key: tuple[int, str, int, int] | None = None


class VdesSimulator:
    """Unified full-stack & standalone VDES/AIS Slot-Stepped DES Simulator."""

    def __init__(
        self,
        config: ScenarioConfig,
        *,
        seed: int | None = None,
        max_waterfall_events_per_frame: int | None = None,
    ) -> None:
        self.config = config
        self.seed = config.seed if seed is None else seed
        self.max_waterfall_events_per_frame = (
            None if max_waterfall_events_per_frame is None else max(1, int(max_waterfall_events_per_frame))
        )
        self.rng = np.random.default_rng(self.seed)
        self.phy_rng = np.random.default_rng(self.seed + 31337)
        self.traffic_rng = np.random.default_rng(self.seed + 65537)

        self.vessels: list[VesselNode] = []
        self.shore_stations: list[ShoreStation] = []
        self.satellites: list[LeoSatellite] = []
        self._mmsi_by_node: dict[int, int] = {}

        self._build_topology()

        self.active_subsystems: list[SubsystemType] = config.active_subsystems()
        self.coupled_mode: bool = config.mode == SimulationMode.COUPLED
        self.ship_noise_dbm_hz: float = (
            SHIP_N0_PLUS_I0_DBM_HZ
            if config.phy.ship_noise_mode == "ship_emi"
            else SHIP_N0_DBM_HZ
        )
        # Combine satellite receiver thermal N0 with optional external co-channel I0 (M.2092-2 Table 61)
        if config.phy.sat_external_i0_dbw_hz is not None:
            n0_mw_hz = 10.0 ** (SAT_N0_DBM_HZ / 10.0)
            i0_mw_hz = 10.0 ** ((config.phy.sat_external_i0_dbw_hz + 30.0) / 10.0)
            self.sat_noise_dbm_hz: float = 10.0 * math.log10(n0_mw_hz + i0_mw_hz)
        else:
            self.sat_noise_dbm_hz = SAT_N0_DBM_HZ

        # Build protocol sub-engines
        self.ais_engine: AisProtocolEngine | None = None
        self.asm_engine: AsmProtocolEngine | None = None
        self.vde_ter_engine: VdeTerProtocolEngine | None = None
        self.vde_sat_engine: VdeSatProtocolEngine | None = None
        self._engines: dict[SubsystemType, ProtocolEngine] = {}

        self.ledger = SharedSlotLedger()
        infra_ids = [s.node_id for s in self.shore_stations] + [s.node_id for s in self.satellites]
        self.arbiter = TransceiverArbiter(
            colocated_half_duplex=config.phy.colocated_half_duplex,
            enforce_tbb_spectrum_sharing=config.phy.enforce_tbb_spectrum_sharing,
            infrastructure_node_ids=infra_ids,
        )

        self._init_engines()
        self._update_vessel_service_areas()

    def _build_topology(self) -> None:
        topo = self.config.topology
        origin = GeoPoint(lat_deg=topo.center_lat_deg, lon_deg=topo.center_lon_deg)
        max_dist = topo.max_distance_nm if topo.max_distance_nm is not None else topo.area_radius_nm
        min_dist = min(topo.min_distance_nm, max_dist)

        total_r = topo.class_a_ratio + topo.class_b_so_ratio + topo.class_b_cs_ratio
        p_a = topo.class_a_ratio / total_r
        p_bso = topo.class_b_so_ratio / total_r

        for i in range(topo.num_vessels):
            node_id = i + 1
            mmsi = 200000000 + node_id
            # Area-uniform radial sampling within [min_dist, max_dist]
            u = float(self.rng.random())
            r_nm = math.sqrt(min_dist**2 + u * (max_dist**2 - min_dist**2))
            bearing = float(self.rng.uniform(0.0, 360.0))
            pos = _offset_geopoint_nm(origin, r_nm, bearing)

            cls_draw = float(self.rng.random())
            if cls_draw < p_a:
                v_class = VesselClass.CLASS_A
                tx_pwr = 12.5
                ant_h = 15.0
            elif cls_draw < p_a + p_bso:
                v_class = VesselClass.CLASS_B_SO
                tx_pwr = 5.0
                ant_h = 10.0
            else:
                v_class = VesselClass.CLASS_B_CS
                tx_pwr = 2.0
                ant_h = 8.0

            is_anchored = float(self.rng.random()) < topo.anchored_ratio
            if is_anchored:
                nav_status = NavStatus.AT_ANCHOR
                sog = float(self.rng.uniform(0.0, 0.2))
                rot = 0.0
            else:
                nav_status = NavStatus.UNDER_WAY
                sog = float(self.rng.uniform(topo.speed_min_knots, topo.speed_max_knots))
                rot = (
                    float(self.rng.choice([-12.0, 12.0]))
                    if float(self.rng.random()) < topo.turning_ratio
                    else 0.0
                )

            cog = float(self.rng.uniform(0.0, 360.0))
            vessel = VesselNode(
                node_id=node_id,
                mmsi=mmsi,
                position=pos,
                sog_knots=sog,
                cog_deg=cog,
                heading_deg=cog,
                antenna_height_m=ant_h,
                vessel_class=v_class,
                nav_status=nav_status,
                rate_of_turn_deg_per_min=rot,
                tx_power_high_w=tx_pwr,
            )
            self.vessels.append(vessel)
            self._mmsi_by_node[node_id] = mmsi

        for spec in topo.shore_stations:
            st = ShoreStation(
                node_id=spec.node_id,
                mmsi=spec.mmsi,
                position=GeoPoint(lat_deg=spec.lat_deg, lon_deg=spec.lon_deg),
                antenna_height_m=spec.antenna_height_m,
                coverage_radius_nm=spec.coverage_radius_nm,
                tx_power_w=spec.tx_power_w,
                name=spec.name,
            )
            self.shore_stations.append(st)
            self._mmsi_by_node[st.node_id] = st.mmsi

        for spec in topo.leo_satellites:
            sat = LeoSatellite(
                node_id=spec.node_id,
                sat_id=spec.sat_id,
                subsatellite_point=GeoPoint(
                    lat_deg=spec.subsatellite_lat_deg, lon_deg=spec.subsatellite_lon_deg
                ),
                altitude_km=spec.altitude_km,
                inclination_deg=spec.inclination_deg,
                ground_track_bearing_deg=spec.ground_track_bearing_deg,
                orbital_speed_kms=spec.orbital_speed_kms,
                half_duplex=spec.half_duplex,
                tx_power_dbw=spec.tx_power_dbw,
                min_elevation_deg=spec.min_elevation_deg,
            )
            self.satellites.append(sat)
            self._mmsi_by_node[sat.node_id] = 900000000 + sat.sat_id

        # Ensure VDE-SAT has a default 600 km LEO satellite if enabled without explicit satellites
        if SubsystemType.VDE_SAT in self.config.active_subsystems() and not self.satellites:
            sat = LeoSatellite(
                node_id=20000,
                sat_id=1,
                subsatellite_point=GeoPoint(
                    lat_deg=max(-85.0, topo.center_lat_deg - 2.0),
                    lon_deg=topo.center_lon_deg,
                ),
            )
            self.satellites.append(sat)
            self._mmsi_by_node[sat.node_id] = 900000001

    def _init_engines(self) -> None:
        cfg = self.config
        base_prop_model = (
            "maritime_two_ray"
            if cfg.phy.propagation_model == "log_normal_shadowing"
            else cfg.phy.propagation_model
        )

        if SubsystemType.AIS in self.active_subsystems:
            self.ais_engine = AisProtocolEngine(
                self.vessels,
                shore_stations=self.shore_stations,
                config=AisEngineConfig(
                    seed=self.seed + 101,
                    enable_msg27=cfg.ais.enable_msg27,
                    enable_static_msg5=cfg.ais.enable_static_msg5,
                    skip_init_listen=cfg.ais.skip_init_listen,
                    propagation_model=base_prop_model,
                    per_model=cfg.phy.per_model,
                ),
            )
            self._engines[SubsystemType.AIS] = self.ais_engine
            self.ledger.register_engine(self.ais_engine)

        if SubsystemType.ASM in self.active_subsystems:
            self.asm_engine = AsmProtocolEngine(
                self.vessels,
                shore_stations=self.shore_stations,
                config=AsmEngineConfig(
                    seed=self.seed + 202,
                    skip_init_listen=cfg.asm.skip_init_listen,
                    use_fec=cfg.asm.use_fec,
                    tx_power_w=cfg.asm.tx_power_w,
                    propagation_model=base_prop_model,
                    per_model=cfg.phy.per_model,
                    noise_density_dbm_hz=self.ship_noise_dbm_hz,
                ),
            )
            self._engines[SubsystemType.ASM] = self.asm_engine
            self.ledger.register_engine(self.asm_engine)

        if SubsystemType.VDE_TER in self.active_subsystems:
            self.vde_ter_engine = VdeTerProtocolEngine(
                self.vessels,
                shore_stations=self.shore_stations,
                config=VdeTerEngineConfig(
                    seed=self.seed + 303,
                    bandwidth_khz=cfg.vde_ter.bandwidth_khz,
                    initial_link_id=cfg.vde_ter.initial_link_id,
                    duplex=cfg.vde_ter.duplex,
                    enable_idle_lc_borrowing=cfg.vde_ter.enable_idle_lc_borrowing,
                    max_lcs_per_vessel=cfg.vde_ter.max_lcs_per_vessel,
                    acm_policy_name=cfg.vde_ter.acm_policy,
                    scheduler_name=cfg.vde_ter.scheduler,
                    rac_backoff_policy_name=cfg.vde_ter.rac_backoff_policy,
                    ais_conflict_avoidance=cfg.vde_ter.ais_conflict_avoidance,
                    propagation_model=base_prop_model,
                    per_model=cfg.phy.per_model,
                    noise_density_dbm_hz=self.ship_noise_dbm_hz,
                ),
            )
            self._engines[SubsystemType.VDE_TER] = self.vde_ter_engine
            self.ledger.register_engine(self.vde_ter_engine)

        if SubsystemType.VDE_SAT in self.active_subsystems and self.satellites:
            self.vde_sat_engine = VdeSatProtocolEngine(
                self.vessels,
                self.satellites[0],
                config=VdeSatEngineConfig(
                    seed=self.seed + 404,
                    pair_id=ChannelPairId(cfg.vde_sat.pair_id),
                    half_duplex=cfg.vde_sat.half_duplex,
                    enable_variable_short_messages=cfg.vde_sat.enable_variable_short_messages,
                    additional_rac_link_ids=tuple(cfg.vde_sat.additional_rac_link_ids),
                    rac_15min_access_limit=cfg.vde_sat.rac_15min_access_limit,
                    enforce_pfd_mask=cfg.vde_sat.enforce_pfd_mask,
                    acm_policy_name=cfg.vde_sat.acm_policy,
                    scheduler_name=cfg.vde_sat.scheduler,
                    rac_backoff_policy_name=cfg.vde_sat.rac_backoff_policy,
                    per_model=cfg.phy.per_model,
                    ship_noise_density_dbm_hz=self.ship_noise_dbm_hz,
                    sat_external_i0_dbw_hz=cfg.phy.sat_external_i0_dbw_hz,
                ),
            )
            self._engines[SubsystemType.VDE_SAT] = self.vde_sat_engine
            self.ledger.register_engine(self.vde_sat_engine)

    def _update_vessel_service_areas(self) -> None:
        """Mark whether each vessel falls inside any shore station's VDE-TER TBB control area."""
        if not self.shore_stations or SubsystemType.VDE_TER not in self.active_subsystems:
            for v in self.vessels:
                self.arbiter.set_node_service_area(v.node_id, False)
            return
        for v in self.vessels:
            inside = any(
                haversine_distance_nm(v.position, st.position) <= st.coverage_radius_nm
                for st in self.shore_stations
            )
            self.arbiter.set_node_service_area(v.node_id, inside)

    def _make_generator(
        self, rate_per_node_per_min: float, *, is_long_session: bool = False
    ) -> BaseTrafficGenerator:
        tcfg = self.config.traffic
        if tcfg.generator == "burst_storm":
            return BurstStormTrafficGenerator(
                start_slot=tcfg.storm_start_slot,
                end_slot=tcfg.storm_end_slot,
                burst_count_per_node=tcfg.storm_msgs_per_vessel,
                rate_per_node_per_min=rate_per_node_per_min,
                is_long_session=is_long_session,
            )
        if tcfg.generator == "periodic":
            period = (
                max(15, round(SLOTS_PER_FRAME / rate_per_node_per_min))
                if rate_per_node_per_min > 0.0
                else 10**9
            )
            return PeriodicTrafficGenerator(period_slots=period, stagger=True)
        return PoissonTrafficGenerator(rate_per_node_per_min=rate_per_node_per_min)

    def _pick_dest_vessel(self, src_id: int, *, prefer_nearby_nm: float | None = None) -> int:
        if len(self.vessels) <= 1:
            return self.shore_stations[0].node_id if self.shore_stations else src_id
        if prefer_nearby_nm is not None:
            src_v = next((v for v in self.vessels if v.node_id == src_id), None)
            if src_v is not None:
                nearby = [
                    v.node_id
                    for v in self.vessels
                    if v.node_id != src_id
                    and haversine_distance_nm(src_v.position, v.position) <= prefer_nearby_nm
                ]
                if nearby:
                    return nearby[int(self.traffic_rng.integers(0, len(nearby)))]
        for _ in range(4):
            cand = self.vessels[int(self.traffic_rng.integers(0, len(self.vessels)))].node_id
            if cand != src_id:
                return cand
        return self.vessels[0].node_id if self.vessels[0].node_id != src_id else self.vessels[1].node_id

    def run(
        self,
        *,
        progress_callback: Callable[[float], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> SimulationResult:
        """Execute the full slot-stepped DES simulation and return structured results."""
        cfg = self.config
        duration_frames = cfg.duration_frames
        total_slots = duration_frames * SLOTS_PER_FRAME
        vessel_ids = [v.node_id for v in self.vessels]
        all_terr_nodes: list[VesselNode | ShoreStation] = list(self.vessels) + list(
            self.shore_stations
        )
        terr_id_to_idx = {n.node_id: idx for idx, n in enumerate(all_terr_nodes)}
        terr_heights = np.array([n.antenna_height_m for n in all_terr_nodes], dtype=np.float64)
        unique_terr_h_groups: list[tuple[float, np.ndarray]] = [
            (float(h), np.where(terr_heights == h)[0]) for h in np.unique(terr_heights)
        ]

        tcfg = cfg.traffic
        # Instantiate pluggable traffic generators per active traffic stream
        ais_ratdma_gen = (
            self._make_generator(tcfg.ais_ratdma_rate_per_vessel_per_min)
            if self.ais_engine is not None and tcfg.ais_ratdma_rate_per_vessel_per_min > 0.0
            else None
        )
        asm_gen = (
            self._make_generator(tcfg.asm_short_rate_per_vessel_per_min)
            if self.asm_engine is not None and tcfg.asm_short_rate_per_vessel_per_min > 0.0
            else None
        )
        ter_short_gen = (
            self._make_generator(tcfg.vde_ter_short_rate_per_vessel_per_min)
            if self.vde_ter_engine is not None and tcfg.vde_ter_short_rate_per_vessel_per_min > 0.0
            else None
        )
        ter_long_gen = (
            self._make_generator(tcfg.vde_ter_long_rate_per_vessel_per_min, is_long_session=True)
            if self.vde_ter_engine is not None and tcfg.vde_ter_long_rate_per_vessel_per_min > 0.0
            else None
        )
        sat_ul_short_gen = (
            self._make_generator(tcfg.vde_sat_ul_short_rate_per_vessel_per_min)
            if self.vde_sat_engine is not None and tcfg.vde_sat_ul_short_rate_per_vessel_per_min > 0.0
            else None
        )
        sat_ul_long_gen = (
            self._make_generator(tcfg.vde_sat_ul_long_rate_per_vessel_per_min, is_long_session=True)
            if self.vde_sat_engine is not None and tcfg.vde_sat_ul_long_rate_per_vessel_per_min > 0.0
            else None
        )
        sat_dl_long_gen = (
            PoissonTrafficGenerator(rate_per_node_per_min=tcfg.vde_sat_dl_long_rate_per_min)
            if self.vde_sat_engine is not None and tcfg.vde_sat_dl_long_rate_per_min > 0.0
            else None
        )

        # Active multi-slot air-burst queues
        active_asm_air: list[_ActiveAirBurst] = []
        active_sat_ul: list[_ActiveAirBurst] = []
        active_sat_dl: list[_ActiveAirBurst] = []

        # Telemetry & lossless per-slot-unit waterfall aggregator (never head-truncates frames)
        wf_agg = _WaterfallAggregator(max_events_per_frame=self.max_waterfall_events_per_frame)
        max_wf_frame = (
            min(duration_frames, DEFAULT_MAX_WATERFALL_FRAMES)
            if cfg.capture_waterfall_frames is None
            else min(duration_frames, cfg.capture_waterfall_frames)
        )

        # AIS single-collision-domain scope:
        # - Open-ocean satellite scenarios (LEO sat present, no shore stations): single LEO sat receiver
        #   collision domain on AIS 1/2 (strictly aligned with 12.6 kbps dual-channel ceiling);
        # - Coastal/port/terrestrial scenarios: mean per-node terrestrial single-VHF-cell collision domain.
        ais_use_sat_scope = bool(self.satellites) and not bool(self.shore_stations)
        ais_goodput_scope = (
            "satellite_single_receiver" if ais_use_sat_scope else "terrestrial_single_cell"
        )

        latencies_by_sub: dict[SubsystemType, list[float]] = {s: [] for s in SubsystemType}
        self_interf_by_sub: dict[SubsystemType, int] = {s: 0 for s in SubsystemType}
        tx_created_slot: dict[tuple[SubsystemType, int], list[int]] = {}
        goodput_bits_by_sub: dict[SubsystemType, int] = {s: 0 for s in SubsystemType}
        # Spatial-aggregate vs single-collision-domain counters for terrestrial broadcast subsystems
        ais_spatial_goodput_bits: int = 0
        ais_terr_single_cell_bits_sum: float = 0.0
        ais_terr_busy_node_slots: dict[ChannelId, int] = {
            ChannelId.AIS1: 0,
            ChannelId.AIS2: 0,
        }
        ais_sat_single_rx_bits: int = 0
        ais_sat_rx_attempts: int = 0
        ais_sat_rx_decoded: int = 0
        ais_sat_rx_collisions: int = 0
        ais_sat_rx_captured: int = 0
        ais_sat_busy_slots: dict[ChannelId, set[int]] = {
            ChannelId.AIS1: set(),
            ChannelId.AIS2: set(),
        }
        ais_sat_msg27_decoded: int = 0
        ais_msg27_goodput_bits: int = 0
        ais_msg27_ch75_tx_count: int = 0
        ais_msg27_ch76_tx_count: int = 0
        ais_msg27_ch75_decoded: int = 0
        ais_msg27_ch76_decoded: int = 0

        asm_use_sat_scope = (
            bool(self.satellites)
            and not bool(self.shore_stations)
            and cfg.asm.enable_satellite_uplink
        )
        asm_goodput_scope = (
            "satellite_single_receiver" if asm_use_sat_scope else "terrestrial_single_cell"
        )
        asm_spatial_goodput_bits: int = 0
        asm_terr_single_cell_bits_sum: float = 0.0
        asm_sat_single_rx_bits: int = 0
        asm_sat_link4_rx_decoded: int = 0

        signaling_slots_used: int = 0
        vde_ter_link_id_counts: dict[str, int] = {}
        vde_sat_ul_link_id_counts: dict[str, int] = {}
        vde_sat_dl_link_id_counts: dict[str, int] = {}
        vde_sat_ul_msg_type_counts: dict[str, int] = {}
        vde_sat_dl_msg_type_counts: dict[str, int] = {}
        sat_elevation_samples: list[dict[str, float]] = []
        sat_elev_sample_stride = max(1, total_slots // 50)
        last_sat_elev_sample_slot = -sat_elev_sample_stride

        base_prop_model = (
            "maritime_two_ray"
            if cfg.phy.propagation_model == "log_normal_shadowing"
            else cfg.phy.propagation_model
        )
        shadow_std = (
            cfg.phy.shadowing_std_db
            if cfg.phy.shadowing_std_db > 0.0
            else (4.0 if cfg.phy.propagation_model == "log_normal_shadowing" else 0.0)
        )

        clock = SimClock(start_global_slot=0)
        kinematics_step = 38
        progress_step = max(1, total_slots // 20)

        for _ in range(total_slots):
            if cancel_event is not None and cancel_event.is_set():
                break

            ref = clock.now()
            gslot = ref.global_slot
            frame = ref.frame
            slot = ref.slot

            # --------------------------------------------------------------
            # Stage 1: Kinematics, LEO Orbit & Traffic Arrival Generation
            # --------------------------------------------------------------
            if gslot > 0 and gslot % kinematics_step == 0:
                dt_s = kinematics_step * SLOT_DURATION_S
                for v in self.vessels:
                    v.step_kinematics(dt_s)
                for sat in self.satellites:
                    sat.step_orbit(dt_s)
                self._update_vessel_service_areas()

            self.ledger.advance_frame_if_needed(gslot)

            # Generate arrivals into enabled protocol engines
            if ais_ratdma_gen is not None and self.ais_engine is not None:
                for arr in ais_ratdma_gen.generate_arrivals(gslot, vessel_ids, self.traffic_rng):
                    nid = int(arr["node_id"])
                    self.ais_engine.enqueue_ratdma_message(
                        nid,
                        RatdmaMessage(
                            msg_type=8,
                            num_slots=1,
                            payload_bits=168,
                            created_global_slot=gslot,
                        ),
                        current_global_slot=gslot,
                    )
                    tx_created_slot.setdefault((SubsystemType.AIS, nid), []).append(gslot)

            if asm_gen is not None and self.asm_engine is not None:
                for arr in asm_gen.generate_arrivals(gslot, vessel_ids, self.traffic_rng):
                    nid = int(arr["node_id"])
                    use_sat_asm = (
                        cfg.asm.enable_satellite_uplink
                        and bool(self.satellites)
                        and float(self.traffic_rng.random()) < cfg.asm.satellite_uplink_ratio
                    )
                    if use_sat_asm:
                        # M.2092-2 Table 7 & Table 28: Link ID 4 satellite uplink (8 ms guard, <= 864 bits broadcast)
                        msg_t = AsmMessageType.BROADCAST
                        dest = None
                        payload_bits = min(tcfg.asm_payload_bits, 864)
                    else:
                        is_addr = float(self.traffic_rng.random()) < tcfg.asm_addressed_ratio
                        dest = (
                            self.shore_stations[0].node_id
                            if (is_addr and self.shore_stations)
                            else (self._pick_dest_vessel(nid, prefer_nearby_nm=20.0) if is_addr else None)
                        )
                        msg_t = AsmMessageType.ADDRESSED if dest is not None else AsmMessageType.BROADCAST
                        payload_bits = tcfg.asm_payload_bits
                    self.asm_engine.enqueue_message(
                        nid,
                        AsmMessageRequest(
                            msg_type=msg_t,
                            payload_bits=payload_bits,
                            created_global_slot=gslot,
                            dest_node_id=dest,
                            use_fec=cfg.asm.use_fec,
                            satellite=use_sat_asm,
                        ),
                    )
                    tx_created_slot.setdefault((SubsystemType.ASM, nid), []).append(gslot)

            if ter_short_gen is not None and self.vde_ter_engine is not None:
                for arr in ter_short_gen.generate_arrivals(gslot, vessel_ids, self.traffic_rng):
                    nid = int(arr["node_id"])
                    want_ack = float(self.traffic_rng.random()) < tcfg.vde_ter_short_ack_ratio
                    if want_ack:
                        dest = (
                            self.shore_stations[0].node_id
                            if self.shore_stations
                            else self._pick_dest_vessel(nid, prefer_nearby_nm=18.0)
                        )
                        msg_t = VdeTerMessageType.SHORT_DATA_ACK
                    else:
                        dest = 0
                        msg_t = VdeTerMessageType.SHORT_DATA_NO_ACK
                    self.vde_ter_engine.enqueue_short_message(
                        nid,
                        VdeTerShortMessageRequest(
                            msg_type=msg_t,
                            payload_bytes=tcfg.vde_ter_short_payload_bytes,
                            created_global_slot=gslot,
                            dest_node_id=dest,
                        ),
                    )
                    tx_created_slot.setdefault((SubsystemType.VDE_TER, nid), []).append(gslot)

            if ter_long_gen is not None and self.vde_ter_engine is not None:
                for arr in ter_long_gen.generate_arrivals(gslot, vessel_ids, self.traffic_rng):
                    nid = int(arr["node_id"])
                    is_s2s = float(self.traffic_rng.random()) < tcfg.vde_ter_s2s_ratio
                    dest = (
                        self._pick_dest_vessel(nid, prefer_nearby_nm=18.0)
                        if (is_s2s or not self.shore_stations)
                        else self.shore_stations[0].node_id
                    )
                    self.vde_ter_engine.enqueue_long_session(
                        nid,
                        VdeTerLongSessionRequest(
                            dest_node_id=dest,
                            payload_bytes=tcfg.vde_ter_long_payload_bytes,
                            created_global_slot=gslot,
                        ),
                    )
                    tx_created_slot.setdefault((SubsystemType.VDE_TER, nid), []).append(gslot)

            if sat_ul_short_gen is not None and self.vde_sat_engine is not None:
                tiers = tcfg.vde_sat_ul_short_payload_tiers
                for arr in sat_ul_short_gen.generate_arrivals(gslot, vessel_ids, self.traffic_rng):
                    nid = int(arr["node_id"])
                    want_ack = float(self.traffic_rng.random()) < tcfg.vde_sat_ul_short_ack_ratio
                    payload_b = (
                        int(tiers[int(self.traffic_rng.integers(0, len(tiers)))])
                        if tiers
                        else tcfg.vde_sat_ul_short_payload_bytes
                    )
                    if cfg.vde_sat.enable_variable_short_messages and payload_b > 5:
                        msg_t = (
                            VdeSatMessageType.VAR_UL_SHORT_ACK
                            if want_ack
                            else VdeSatMessageType.VAR_UL_SHORT_NO_ACK
                        )
                    else:
                        msg_t = (
                            VdeSatMessageType.UL_SHORT_ACK
                            if want_ack
                            else VdeSatMessageType.UL_SHORT_5B_0
                        )
                    self.vde_sat_engine.enqueue_uplink_short_message(
                        nid,
                        msg_t,
                        payload_bytes=payload_b,
                        dest_node_id=self.satellites[0].node_id if want_ack else 0,
                        created_global_slot=gslot,
                    )
                    tx_created_slot.setdefault((SubsystemType.VDE_SAT, nid), []).append(gslot)

            if sat_ul_long_gen is not None and self.vde_sat_engine is not None:
                for arr in sat_ul_long_gen.generate_arrivals(gslot, vessel_ids, self.traffic_rng):
                    nid = int(arr["node_id"])
                    self.vde_sat_engine.enqueue_uplink_long_session(
                        VdeSatLongSessionRequest(
                            source_node_id=nid,
                            dest_node_id=self.satellites[0].node_id,
                            payload_bytes=tcfg.vde_sat_ul_long_payload_bytes,
                            created_global_slot=gslot,
                        )
                    )

            if sat_dl_long_gen is not None and self.vde_sat_engine is not None and vessel_ids:
                for _arr in sat_dl_long_gen.generate_arrivals(
                    gslot, [self.satellites[0].node_id], self.traffic_rng
                ):
                    dest_v = vessel_ids[int(self.traffic_rng.integers(0, len(vessel_ids)))]
                    self.vde_sat_engine.enqueue_downlink_long_session(
                        dest_node_id=dest_v,
                        payload_bytes=tcfg.vde_sat_dl_long_payload_bytes,
                        created_global_slot=gslot,
                    )

            # --------------------------------------------------------------
            # Stage 2: TX Proposal Collection across active engines
            # --------------------------------------------------------------
            ctx = SlotContext(
                frame=frame,
                slot=slot,
                global_slot=gslot,
                time_s=ref.time_s,
                coupled_mode=self.coupled_mode,
                shared_ledger=self.ledger if self.coupled_mode else None,
            )

            all_proposals: list[TxProposal] = []
            for sub in self.active_subsystems:
                eng = self._engines.get(sub)
                if eng is not None:
                    all_proposals.extend(eng.on_slot_start(ctx))

            # --------------------------------------------------------------
            # Stage 3: Node-Level Coexistence Arbitration
            # --------------------------------------------------------------
            if self.coupled_mode:
                decision = self.arbiter.arbitrate(all_proposals, gslot)
                granted = decision.granted
                preempted = decision.preempted
            else:
                granted = all_proposals
                preempted = []
                # Still register TX lock in arbiter for standalone half-duplex tracking
                if granted:
                    self.arbiter.arbitrate(granted, gslot)

            capture_wf = frame < max_wf_frame
            if capture_wf:
                wf_agg.ensure_frame(frame)

            for prop, reason in preempted:
                eng = self._engines.get(prop.subsystem)
                if eng is not None:
                    eng.on_tx_preempted(prop, reason, ctx)
                if capture_wf:
                    wf_agg.record(
                        frame=frame,
                        slot=slot,
                        lane=_channel_to_lane(prop.channel),
                        num_slots=prop.num_slots,
                        status="preempted",
                        subsystem=prop.subsystem.value,
                        tx_node_id=prop.node_id,
                        mmsi=self._mmsi_by_node.get(prop.node_id, 0),
                        link_id=prop.link_id,
                        msg_type=str(prop.payload_meta.get("msg_type", "")),
                    )

            granted_by_sub: dict[SubsystemType, list[TxProposal]] = {s: [] for s in SubsystemType}
            wf_key_by_prop_id: dict[int, tuple[int, str, int, int]] = {}

            for prop in granted:
                eng = self._engines.get(prop.subsystem)
                if eng is not None:
                    eng.on_tx_granted(prop, ctx)
                granted_by_sub[prop.subsystem].append(prop)
                self.ledger.record_internal_tx(prop.node_id, prop.channel, gslot, prop.num_slots)

                # Track VDE-TER & VDE-SAT Link ID / message-type histograms & LAIS CH75/76 counts
                if prop.subsystem == SubsystemType.AIS:
                    if prop.channel == ChannelId.CH75:
                        ais_msg27_ch75_tx_count += 1
                    elif prop.channel == ChannelId.CH76:
                        ais_msg27_ch76_tx_count += 1
                elif prop.subsystem == SubsystemType.VDE_TER and prop.link_id is not None:
                    k = str(prop.link_id)
                    vde_ter_link_id_counts[k] = vde_ter_link_id_counts.get(k, 0) + 1
                elif prop.subsystem == SubsystemType.VDE_SAT:
                    mt_label = f"#{prop.payload_meta.get('msg_type', '')}" if prop.payload_meta.get("msg_type") is not None else str(prop.payload_meta.get("kind", ""))
                    if prop.is_uplink:
                        if prop.link_id is not None:
                            k = str(prop.link_id)
                            vde_sat_ul_link_id_counts[k] = vde_sat_ul_link_id_counts.get(k, 0) + 1
                        if mt_label:
                            vde_sat_ul_msg_type_counts[mt_label] = (
                                vde_sat_ul_msg_type_counts.get(mt_label, 0) + 1
                            )
                    else:
                        if prop.link_id is not None:
                            k = str(prop.link_id)
                            vde_sat_dl_link_id_counts[k] = vde_sat_dl_link_id_counts.get(k, 0) + 1
                        if mt_label:
                            vde_sat_dl_msg_type_counts[mt_label] = (
                                vde_sat_dl_msg_type_counts.get(mt_label, 0) + 1
                            )

                msg_t_val = str(prop.payload_meta.get("msg_type", ""))
                is_signaling = prop.payload_meta.get("kind") in (
                    "bbsc",
                    "asc",
                    "dsch",
                    "tbb",
                ) or msg_t_val in ("bbsc", "asc", "4", "10", "12", "13", "29", "34")
                is_retx = bool(
                    prop.payload_meta.get("retransmit_flag")
                    or prop.payload_meta.get("is_retransmission")
                    or prop.payload_meta.get("retransmission_no", 0) > 0
                )
                if is_signaling:
                    signaling_slots_used += prop.num_slots

                if capture_wf:
                    init_status = (
                        "signaling" if is_signaling else ("retransmit" if is_retx else "success")
                    )
                    wf_key_by_prop_id[id(prop)] = wf_agg.record(
                        frame=frame,
                        slot=slot,
                        lane=_channel_to_lane(prop.channel),
                        num_slots=prop.num_slots,
                        status=init_status,
                        subsystem=prop.subsystem.value,
                        tx_node_id=prop.node_id,
                        mmsi=self._mmsi_by_node.get(prop.node_id, 0),
                        link_id=prop.link_id,
                        msg_type=msg_t_val,
                    )

            # --------------------------------------------------------------
            # Stage 4: Vectorized PHY Propagation, Capture & Self-Interference
            # --------------------------------------------------------------
            terr_lats = (
                np.array([n.position.lat_deg for n in all_terr_nodes], dtype=np.float64)
                if all_terr_nodes
                else np.empty(0)
            )
            terr_lons = (
                np.array([n.position.lon_deg for n in all_terr_nodes], dtype=np.float64)
                if all_terr_nodes
                else np.empty(0)
            )
            rx_blocked_terr = (
                np.array(
                    [
                        self.arbiter.is_rx_blocked_by_self_interference(n.node_id, gslot)
                        for n in all_terr_nodes
                    ],
                    dtype=bool,
                )
                if all_terr_nodes
                else np.empty(0, dtype=bool)
            )
            any_rx_blocked_terr = bool(np.any(rx_blocked_terr))

            # --- 4A: AIS PHY (AIS1, AIS2 + CH75/76 satellite reception) ---
            ais_props = granted_by_sub[SubsystemType.AIS]
            if ais_props and self.ais_engine is not None:
                ais_by_ch: dict[ChannelId, list[TxProposal]] = {}
                for p in ais_props:
                    ais_by_ch.setdefault(p.channel, []).append(p)

                for ch in (ChannelId.AIS1, ChannelId.AIS2):
                    ch_props = ais_by_ch.get(ch)
                    if not ch_props or not all_terr_nodes:
                        continue
                    freq_mhz = CHANNEL_SPECS[ch].center_freq_mhz
                    n_tx = len(ch_props)
                    n_rx = len(all_terr_nodes)
                    tx_indices = [terr_id_to_idx[p.node_id] for p in ch_props]
                    dist_km = haversine_distance_matrix_km(
                        terr_lats[tx_indices], terr_lons[tx_indices], terr_lats, terr_lons
                    )
                    rx_pwrs = np.full((n_tx, n_rx), -np.inf, dtype=np.float64)
                    blocked_mask = np.zeros((n_tx, n_rx), dtype=bool)

                    for i, p in enumerate(ch_props):
                        tx_idx = tx_indices[i]
                        tx_dbm = 10.0 * math.log10(max(1e-6, p.power_w)) + 30.0
                        h_tx = all_terr_nodes[tx_idx].antenna_height_m
                        for h_rx, cols in unique_terr_h_groups:
                            pl = terrestrial_path_loss_db(
                                dist_km[i, cols],
                                freq_mhz,
                                h_tx_m=h_tx,
                                h_rx_m=h_rx,
                                model=base_prop_model,
                            )
                            if shadow_std > 0.0:
                                pl = pl + self.phy_rng.normal(0.0, shadow_std, size=len(cols))
                            rx_pwrs[i, cols] = tx_dbm + 4.0 - pl
                        rx_pwrs[i, tx_idx] = -np.inf
                        if any_rx_blocked_terr:
                            blk_cols = rx_blocked_terr.copy()
                            blk_cols[tx_idx] = False
                            if np.any(blk_cols):
                                blocked_mask[i, blk_cols] = (
                                    rx_pwrs[i, blk_cols] >= AIS_SENSITIVITY_DBM - 10.0
                                )
                                rx_pwrs[i, blk_cols] = -np.inf

                    if np.any(blocked_mask):
                        n_blk = int(np.sum(blocked_mask))
                        self.arbiter.record_self_interference_block(n_blk)
                        self_interf_by_sub[SubsystemType.AIS] += n_blk

                    phy_res = evaluate_ais_reception(
                        rx_pwrs,
                        sensitivity_dbm=AIS_SENSITIVITY_DBM,
                        capture_ratio_db=AIS_CO_CHANNEL_REJECTION_DB,
                        per_model=cfg.phy.per_model,
                        rng=self.phy_rng,
                    )

                    # Terrestrial single-cell local busy-slot count (exact per-node collision domain)
                    node_busy = np.any(rx_pwrs >= AIS_SENSITIVITY_DBM, axis=0)
                    node_busy[tx_indices] = True
                    ais_terr_busy_node_slots[ch] += int(np.count_nonzero(node_busy))

                    burst_bits = np.array(
                        [
                            p.payload_bits if p.payload_bits > 0 else AIS_DEFAULT_DATA_BITS
                            for p in ch_props
                        ],
                        dtype=np.float64,
                    )
                    burst_bits_capped = np.minimum(
                        burst_bits,
                        np.array(
                            [AIS_DEFAULT_DATA_BITS * max(1, p.num_slots) for p in ch_props],
                            dtype=np.float64,
                        ),
                    )
                    any_decoded_burst = np.zeros(n_tx, dtype=bool)
                    any_collision_burst = np.zeros(n_tx, dtype=bool)
                    best_sinr_burst: list[float | None] = [None] * n_tx

                    for i, p in enumerate(ch_props):
                        valid_js = np.flatnonzero(
                            np.isfinite(rx_pwrs[i]) & (rx_pwrs[i] >= AIS_SENSITIVITY_DBM - 3.0)
                        )
                        any_decoded = False
                        any_collision = False
                        best_sinr = None
                        for j_val in valid_js:
                            j = int(j_val)
                            rx_node = all_terr_nodes[j]
                            rp = float(rx_pwrs[i, j])
                            dec_ok = bool(phy_res.decoded_ok[i, j])
                            coll = bool(phy_res.collision[i, j])
                            ci_v = (
                                float(phy_res.ci_db[i, j])
                                if math.isfinite(phy_res.ci_db[i, j])
                                else 40.0
                            )
                            if dec_ok:
                                any_decoded = True
                                best_sinr = ci_v if best_sinr is None else max(best_sinr, ci_v)
                            if coll:
                                any_collision = True
                            self.ais_engine.on_rx_burst(
                                RxBurstEvent(
                                    rx_node_id=rx_node.node_id,
                                    tx_node_id=p.node_id,
                                    subsystem=SubsystemType.AIS,
                                    channel=ch,
                                    global_slot=gslot,
                                    rx_power_dbm=rp,
                                    sinr_db=ci_v,
                                    c_n0_i0_db_hz=0.0,
                                    cqi=0,
                                    per=float(phy_res.per[i, j]),
                                    decoded_ok=dec_ok,
                                    collision=coll,
                                    captured=bool(phy_res.captured[i, j]),
                                    payload_meta=p.payload_meta,
                                ),
                                ctx,
                            )
                            if dec_ok:
                                self.ledger.mark_dirty(rx_node.node_id)
                        any_decoded_burst[i] = any_decoded
                        any_collision_burst[i] = any_collision
                        best_sinr_burst[i] = best_sinr
                        if any_decoded:
                            # Deduplicated wide-area terrestrial spatial aggregate (at most once per TX burst)
                            ais_spatial_goodput_bits += int(burst_bits[i])
                            q = tx_created_slot.get((SubsystemType.AIS, p.node_id))
                            if q:
                                latencies_by_sub[SubsystemType.AIS].append(
                                    max(1, gslot - q.pop(0)) * SLOT_DURATION_S
                                )
                        if not ais_use_sat_scope:
                            wf_k = wf_key_by_prop_id.get(id(p))
                            if wf_k is not None:
                                wf_agg.update_phy(
                                    wf_k,
                                    sinr_db=best_sinr,
                                    status_override=(
                                        "collision" if (any_collision and not any_decoded) else None
                                    ),
                                    tx_node_id=p.node_id,
                                    mmsi=self._mmsi_by_node.get(p.node_id, 0),
                                    link_id=p.link_id,
                                    msg_type=str(p.payload_meta.get("msg_type", "")),
                                )

                    # Exact terrestrial single-collision-domain accounting:
                    # Each terrestrial node j can decode at most ONE burst per (ch, gslot)
                    # (or count its own decoded TX burst when half-duplex prevents self-RX).
                    node_slot_bits = np.zeros(n_rx, dtype=np.float64)
                    dec_cols = np.flatnonzero(np.any(phy_res.decoded_ok, axis=0))
                    if dec_cols.size > 0:
                        masked_pwr = np.where(
                            phy_res.decoded_ok[:, dec_cols], rx_pwrs[:, dec_cols], -np.inf
                        )
                        best_tx_for_col = np.argmax(masked_pwr, axis=0)
                        node_slot_bits[dec_cols] = burst_bits_capped[best_tx_for_col]
                    for i, tx_idx in enumerate(tx_indices):
                        if any_decoded_burst[i] and node_slot_bits[tx_idx] == 0.0:
                            node_slot_bits[tx_idx] = burst_bits_capped[i]
                    ais_terr_single_cell_bits_sum += float(np.sum(node_slot_bits))

                    # Satellite single-receiver AIS 1/2 reception for open-ocean satellite scope
                    if ais_use_sat_scope and self.satellites:
                        sat = self.satellites[0]
                        rx_sat_ais = np.full((n_tx, 1), -np.inf, dtype=np.float64)
                        for i, p in enumerate(ch_props):
                            v_node = all_terr_nodes[tx_indices[i]]
                            elev, _, _ = leo_elevation_and_slant_range(
                                v_node.position, sat.subsatellite_point, altitude_km=sat.altitude_km
                            )
                            if elev >= sat.min_elevation_deg:
                                b = compute_sat_uplink_budget(
                                    elev,
                                    ship_tx_power_w=p.power_w,
                                    freq_mhz=freq_mhz,
                                    altitude_km=sat.altitude_km,
                                )
                                rx_sat_ais[i, 0] = b.rx_power_dbm

                        res_sat_12 = evaluate_ais_reception(
                            rx_sat_ais,
                            sensitivity_dbm=AIS_SENSITIVITY_DBM,
                            capture_ratio_db=AIS_CO_CHANNEL_REJECTION_DB,
                            per_model=cfg.phy.per_model,
                            rng=self.phy_rng,
                        )
                        if bool(np.any(rx_sat_ais[:, 0] >= AIS_SENSITIVITY_DBM)):
                            ais_sat_busy_slots[ch].add(gslot)

                        # Single satellite receiver physically decodes at most ONE burst per (ch, gslot)
                        dec_sat_is = np.flatnonzero(res_sat_12.decoded_ok[:, 0])
                        win_sat_i: int | None = None
                        if dec_sat_is.size > 0:
                            win_sat_i = int(dec_sat_is[int(np.argmax(rx_sat_ais[dec_sat_is, 0]))])
                            ais_sat_single_rx_bits += int(burst_bits_capped[win_sat_i])

                        for i, p in enumerate(ch_props):
                            rp_s = float(rx_sat_ais[i, 0])
                            if math.isfinite(rp_s) and rp_s >= AIS_SENSITIVITY_DBM - 15.0:
                                ais_sat_rx_attempts += 1
                                coll_s = bool(res_sat_12.collision[i, 0])
                                dec_s = win_sat_i == i
                                if coll_s:
                                    ais_sat_rx_collisions += 1
                                if dec_s:
                                    ais_sat_rx_decoded += 1
                                    if coll_s:
                                        ais_sat_rx_captured += 1
                                ci_s = (
                                    float(res_sat_12.ci_db[i, 0])
                                    if math.isfinite(res_sat_12.ci_db[i, 0])
                                    else 40.0
                                )
                                wf_k = wf_key_by_prop_id.get(id(p))
                                if wf_k is not None:
                                    wf_agg.update_phy(
                                        wf_k,
                                        sinr_db=ci_s,
                                        status_override="collision" if (coll_s and not dec_s) else None,
                                        tx_node_id=p.node_id,
                                        mmsi=self._mmsi_by_node.get(p.node_id, 0),
                                        link_id=p.link_id,
                                        msg_type=str(p.payload_meta.get("msg_type", "")),
                                    )
                            else:
                                wf_k = wf_key_by_prop_id.get(id(p))
                                if wf_k is not None:
                                    wf_agg.update_phy(
                                        wf_k,
                                        sinr_db=best_sinr_burst[i],
                                        status_override=(
                                            "collision"
                                            if (any_collision_burst[i] and not any_decoded_burst[i])
                                            else None
                                        ),
                                        tx_node_id=p.node_id,
                                        mmsi=self._mmsi_by_node.get(p.node_id, 0),
                                        link_id=p.link_id,
                                        msg_type=str(p.payload_meta.get("msg_type", "")),
                                    )

                # Satellite AIS-LR Msg 27 reception on CH75/76 (tracked separately from AIS 1/2 goodput)
                if self.satellites:
                    sat = self.satellites[0]
                    for ch in (ChannelId.CH75, ChannelId.CH76):
                        ch_props = ais_by_ch.get(ch)
                        if not ch_props:
                            continue
                        freq_mhz = CHANNEL_SPECS[ch].center_freq_mhz
                        rx_sat = np.full((len(ch_props), 1), -np.inf, dtype=np.float64)
                        for i, p in enumerate(ch_props):
                            v_node = all_terr_nodes[terr_id_to_idx[p.node_id]]
                            elev, _, _ = leo_elevation_and_slant_range(
                                v_node.position, sat.subsatellite_point, altitude_km=sat.altitude_km
                            )
                            if elev >= sat.min_elevation_deg:
                                b = compute_sat_uplink_budget(
                                    elev,
                                    ship_tx_power_w=p.power_w,
                                    freq_mhz=freq_mhz,
                                    altitude_km=sat.altitude_km,
                                )
                                rx_sat[i, 0] = b.rx_power_dbm
                        res_sat_ais = evaluate_ais_reception(
                            rx_sat, per_model=cfg.phy.per_model, rng=self.phy_rng
                        )
                        dec_m27 = np.flatnonzero(res_sat_ais.decoded_ok[:, 0])
                        win_m27: int | None = None
                        if dec_m27.size > 0:
                            win_m27 = int(dec_m27[int(np.argmax(rx_sat[dec_m27, 0]))])
                            ais_sat_msg27_decoded += 1
                            ais_msg27_goodput_bits += ch_props[win_m27].payload_bits
                            if ch == ChannelId.CH75:
                                ais_msg27_ch75_decoded += 1
                            elif ch == ChannelId.CH76:
                                ais_msg27_ch76_decoded += 1
                        for i, p in enumerate(ch_props):
                            wf_k = wf_key_by_prop_id.get(id(p))
                            if wf_k is not None:
                                coll_m27 = bool(res_sat_ais.collision[i, 0])
                                ci_m27 = (
                                    float(res_sat_ais.ci_db[i, 0])
                                    if math.isfinite(res_sat_ais.ci_db[i, 0])
                                    else None
                                )
                                wf_agg.update_phy(
                                    wf_k,
                                    sinr_db=ci_m27,
                                    status_override=(
                                        "collision" if (coll_m27 and win_m27 != i) else None
                                    ),
                                    tx_node_id=p.node_id,
                                    mmsi=self._mmsi_by_node.get(p.node_id, 0),
                                    link_id=p.link_id,
                                    msg_type=str(p.payload_meta.get("msg_type", "")),
                                )

            # --- 4B: ASM PHY (ASM1, ASM2 with multi-slot air overlap) ---
            active_asm_air = [b for b in active_asm_air if b.end_slot >= gslot]
            asm_props = granted_by_sub[SubsystemType.ASM]
            for p in asm_props:
                active_asm_air.append(
                    _ActiveAirBurst(
                        proposal=p,
                        start_slot=gslot,
                        end_slot=gslot + max(1, p.num_slots) - 1,
                        waterfall_key=wf_key_by_prop_id.get(id(p)),
                    )
                )
            if asm_props and self.asm_engine is not None and all_terr_nodes:
                starting_ids = {id(p) for p in asm_props}
                by_ch_asm: dict[ChannelId, list[_ActiveAirBurst]] = {}
                for b in active_asm_air:
                    by_ch_asm.setdefault(b.proposal.channel, []).append(b)
                for ch, ch_bursts in by_ch_asm.items():
                    if not any(id(b.proposal) in starting_ids for b in ch_bursts):
                        continue
                    freq_mhz = CHANNEL_SPECS[ch].center_freq_mhz
                    n_tx = len(ch_bursts)
                    n_rx = len(all_terr_nodes)
                    tx_indices = [terr_id_to_idx[b.proposal.node_id] for b in ch_bursts]
                    dist_km = haversine_distance_matrix_km(
                        terr_lats[tx_indices], terr_lons[tx_indices], terr_lats, terr_lons
                    )
                    rx_pwrs = np.full((n_tx, n_rx), -np.inf, dtype=np.float64)
                    for i, b in enumerate(ch_bursts):
                        tx_idx = tx_indices[i]
                        tx_dbm = 10.0 * math.log10(max(1e-6, b.proposal.power_w)) + 30.0
                        h_tx = all_terr_nodes[tx_idx].antenna_height_m
                        for h_rx, cols in unique_terr_h_groups:
                            pl = terrestrial_path_loss_db(
                                dist_km[i, cols],
                                freq_mhz,
                                h_tx_m=h_tx,
                                h_rx_m=h_rx,
                                model=base_prop_model,
                            )
                            if shadow_std > 0.0:
                                pl = pl + self.phy_rng.normal(0.0, shadow_std, size=len(cols))
                            rx_pwrs[i, cols] = tx_dbm + 4.0 - pl
                        rx_pwrs[i, tx_idx] = -np.inf
                        for j, rx_node in enumerate(all_terr_nodes):
                            if j != tx_idx and self.arbiter.is_rx_blocked_by_self_interference(
                                rx_node.node_id, gslot
                            ):
                                if rx_pwrs[i, j] >= -115.0 and id(b.proposal) in starting_ids:
                                    self.arbiter.record_self_interference_block(1)
                                    self_interf_by_sub[SubsystemType.ASM] += 1
                                rx_pwrs[i, j] = -np.inf

                    lids = [b.proposal.link_id if b.proposal.link_id is not None else 5 for b in ch_bursts]
                    res = evaluate_vdes_reception(
                        rx_pwrs,
                        noise_density_dbm_hz=self.ship_noise_dbm_hz,
                        link_ids=lids,
                        per_model=cfg.phy.per_model,
                        rng=self.phy_rng,
                    )
                    for i, b in enumerate(ch_bursts):
                        p = b.proposal
                        if id(p) not in starting_ids or p.link_id == 4:
                            continue
                        any_dec = False
                        any_coll = False
                        best_sinr = None
                        dest_asm = p.dest_node_id
                        for j, rx_node in enumerate(all_terr_nodes):
                            rp_val = float(rx_pwrs[i, j])
                            if not math.isfinite(rp_val):
                                continue
                            # Filter out-of-range broadcast/non-addressed receivers beyond VHF detection
                            # sensitivity (-118 dBm) while always evaluating intended unicast destination
                            is_intended_dest = dest_asm is not None and dest_asm == rx_node.node_id
                            if not is_intended_dest and rp_val < -118.0:
                                continue
                            dec_ok = bool(res.decoded_ok[i, j])
                            coll = bool(res.collision[i, j])
                            if dec_ok:
                                any_dec = True
                                s_v = float(res.sinr_db[i, j])
                                best_sinr = s_v if best_sinr is None else max(best_sinr, s_v)
                            if coll:
                                any_coll = True
                            self.asm_engine.on_rx_burst(
                                RxBurstEvent(
                                    rx_node_id=rx_node.node_id,
                                    tx_node_id=p.node_id,
                                    subsystem=SubsystemType.ASM,
                                    channel=ch,
                                    global_slot=gslot,
                                    rx_power_dbm=rp_val,
                                    sinr_db=float(res.sinr_db[i, j]),
                                    c_n0_i0_db_hz=float(res.c_n0_i0_db_hz[i, j]),
                                    cqi=int(res.cqi[i, j]),
                                    per=float(res.per[i, j]),
                                    decoded_ok=dec_ok,
                                    collision=coll,
                                    captured=bool(res.captured[i, j]),
                                    link_id=p.link_id,
                                    payload_meta=p.payload_meta,
                                ),
                                ctx,
                            )
                            if dec_ok:
                                self.ledger.mark_dirty(rx_node.node_id)
                        if any_dec:
                            asm_spatial_goodput_bits += p.payload_bits
                            q = tx_created_slot.get((SubsystemType.ASM, p.node_id))
                            if q:
                                latencies_by_sub[SubsystemType.ASM].append(
                                    max(1, (gslot + p.num_slots) - q.pop(0)) * SLOT_DURATION_S
                                )
                        if b.waterfall_key is not None:
                            wf_agg.update_phy(
                                b.waterfall_key,
                                sinr_db=best_sinr,
                                status_override="collision" if (any_coll and not any_dec) else None,
                                tx_node_id=p.node_id,
                                mmsi=self._mmsi_by_node.get(p.node_id, 0),
                                link_id=p.link_id,
                                msg_type=str(p.payload_meta.get("msg_type", "")),
                            )

                    # Per-node single-cell ASM goodput accounting (strictly <= single-cell ceiling)
                    start_rows = [
                        i
                        for i, b in enumerate(ch_bursts)
                        if id(b.proposal) in starting_ids and b.proposal.link_id != 4
                    ]
                    if start_rows:
                        asm_node_bits = np.zeros(n_rx, dtype=np.float64)
                        sub_dec = res.decoded_ok[start_rows, :]
                        sub_pwr = rx_pwrs[start_rows, :]
                        sub_bits = np.array(
                            [ch_bursts[i].proposal.payload_bits for i in start_rows],
                            dtype=np.float64,
                        )
                        dec_cols_asm = np.flatnonzero(np.any(sub_dec, axis=0))
                        if dec_cols_asm.size > 0:
                            masked_asm = np.where(
                                sub_dec[:, dec_cols_asm], sub_pwr[:, dec_cols_asm], -np.inf
                            )
                            best_r = np.argmax(masked_asm, axis=0)
                            asm_node_bits[dec_cols_asm] = sub_bits[best_r]
                        for r_idx, i in enumerate(start_rows):
                            tx_idx = tx_indices[i]
                            if bool(np.any(sub_dec[r_idx])) and asm_node_bits[tx_idx] == 0.0:
                                asm_node_bits[tx_idx] = sub_bits[r_idx]
                        asm_terr_single_cell_bits_sum += float(np.sum(asm_node_bits))

                    # Satellite ASM1/ASM2 reception for Link ID 4 uplink bursts (M.2092-2 Table 7, 8 ms guard)
                    if self.satellites and any(
                        id(b.proposal) in starting_ids and b.proposal.link_id == 4
                        for b in ch_bursts
                    ):
                        sat = self.satellites[0]
                        rx_sat_asm = np.full((n_tx, 1), -np.inf, dtype=np.float64)
                        delays_sat_asm = np.zeros(n_tx, dtype=np.float64)
                        overlap_asm = np.zeros((n_tx, n_tx), dtype=np.float64)
                        for i, b in enumerate(ch_bursts):
                            v_node = all_terr_nodes[tx_indices[i]]
                            elev, slant_km, _ = leo_elevation_and_slant_range(
                                v_node.position, sat.subsatellite_point, altitude_km=sat.altitude_km
                            )
                            if elev >= sat.min_elevation_deg:
                                bu = compute_sat_uplink_budget(
                                    elev,
                                    ship_tx_power_w=b.proposal.power_w,
                                    freq_mhz=freq_mhz,
                                    altitude_km=sat.altitude_km,
                                    external_i0_dbw_hz=cfg.phy.sat_external_i0_dbw_hz,
                                )
                                rx_sat_asm[i, 0] = bu.rx_power_dbm
                                delays_sat_asm[i] = propagation_delay_ms(slant_km)
                            for k, bk in enumerate(ch_bursts):
                                if i == k:
                                    continue
                                ov_start = max(b.start_slot, bk.start_slot)
                                ov_end = min(b.end_slot, bk.end_slot)
                                if ov_end >= ov_start:
                                    overlap_asm[i, k] = (ov_end - ov_start + 1) / float(
                                        max(1, b.proposal.num_slots)
                                    )

                        res_sat_asm = evaluate_vdes_reception(
                            rx_sat_asm,
                            noise_density_dbm_hz=self.sat_noise_dbm_hz,
                            link_ids=lids,
                            overlap_matrix=overlap_asm,
                            per_model=cfg.phy.per_model,
                            rng=self.phy_rng,
                        )
                        sat_l4_indices = [
                            i
                            for i, b in enumerate(ch_bursts)
                            if id(b.proposal) in starting_ids and b.proposal.link_id == 4
                        ]
                        # Single satellite receiver decodes at most one winning Link ID 4 burst per (ch, slot)
                        dec_l4 = [
                            i
                            for i in sat_l4_indices
                            if math.isfinite(rx_sat_asm[i, 0]) and bool(res_sat_asm.decoded_ok[i, 0])
                        ]
                        win_l4: int | None = (
                            max(dec_l4, key=lambda idx: float(rx_sat_asm[idx, 0]))
                            if dec_l4
                            else None
                        )
                        for i in sat_l4_indices:
                            b = ch_bursts[i]
                            p = b.proposal
                            rp_s = float(rx_sat_asm[i, 0])
                            if not math.isfinite(rp_s):
                                continue
                            dec_ok = win_l4 == i
                            coll_s = bool(res_sat_asm.collision[i, 0])
                            sinr_s = float(res_sat_asm.sinr_db[i, 0])
                            self.asm_engine.on_rx_burst(
                                RxBurstEvent(
                                    rx_node_id=sat.node_id,
                                    tx_node_id=p.node_id,
                                    subsystem=SubsystemType.ASM,
                                    channel=ch,
                                    global_slot=gslot,
                                    rx_power_dbm=rp_s,
                                    sinr_db=sinr_s,
                                    c_n0_i0_db_hz=float(res_sat_asm.c_n0_i0_db_hz[i, 0]),
                                    cqi=int(res_sat_asm.cqi[i, 0]),
                                    per=float(res_sat_asm.per[i, 0]),
                                    decoded_ok=dec_ok,
                                    collision=coll_s,
                                    captured=bool(res_sat_asm.captured[i, 0]) and dec_ok,
                                    propagation_delay_ms=float(delays_sat_asm[i]),
                                    link_id=p.link_id,
                                    payload_meta=p.payload_meta,
                                ),
                                ctx,
                            )
                            if dec_ok:
                                asm_sat_link4_rx_decoded += 1
                                asm_sat_single_rx_bits += p.payload_bits
                                asm_spatial_goodput_bits += p.payload_bits
                                q = tx_created_slot.get((SubsystemType.ASM, p.node_id))
                                if q:
                                    latencies_by_sub[SubsystemType.ASM].append(
                                        max(1, (gslot + p.num_slots) - q.pop(0)) * SLOT_DURATION_S
                                    )
                            if b.waterfall_key is not None:
                                wf_agg.update_phy(
                                    b.waterfall_key,
                                    sinr_db=sinr_s if math.isfinite(sinr_s) else None,
                                    status_override="collision" if (coll_s and not dec_ok) else None,
                                    tx_node_id=p.node_id,
                                    mmsi=self._mmsi_by_node.get(p.node_id, 0),
                                    link_id=p.link_id,
                                    msg_type=str(p.payload_meta.get("msg_type", "")),
                                )

            # --- 4C: VDE-TER PHY (Lower / Upper Leg) ---
            ter_props = granted_by_sub[SubsystemType.VDE_TER]
            if ter_props and self.vde_ter_engine is not None and all_terr_nodes:
                by_ch_ter: dict[ChannelId, list[TxProposal]] = {}
                for p in ter_props:
                    by_ch_ter.setdefault(p.channel, []).append(p)
                for ch, ch_props in by_ch_ter.items():
                    freq_mhz = CHANNEL_SPECS[ch].center_freq_mhz
                    n_tx = len(ch_props)
                    n_rx = len(all_terr_nodes)
                    tx_indices = [terr_id_to_idx[p.node_id] for p in ch_props]
                    dist_km = haversine_distance_matrix_km(
                        terr_lats[tx_indices], terr_lons[tx_indices], terr_lats, terr_lons
                    )
                    rx_pwrs = np.full((n_tx, n_rx), -np.inf, dtype=np.float64)
                    for i, p in enumerate(ch_props):
                        tx_idx = tx_indices[i]
                        tx_dbm = 10.0 * math.log10(max(1e-6, p.power_w)) + 30.0
                        h_tx = all_terr_nodes[tx_idx].antenna_height_m
                        for h_rx, cols in unique_terr_h_groups:
                            pl = terrestrial_path_loss_db(
                                dist_km[i, cols],
                                freq_mhz,
                                h_tx_m=h_tx,
                                h_rx_m=h_rx,
                                model=base_prop_model,
                            )
                            if shadow_std > 0.0:
                                pl = pl + self.phy_rng.normal(0.0, shadow_std, size=len(cols))
                            rx_pwrs[i, cols] = tx_dbm + 4.0 - pl
                        rx_pwrs[i, tx_idx] = -np.inf
                        for j, rx_node in enumerate(all_terr_nodes):
                            if j != tx_idx and self.arbiter.is_rx_blocked_by_self_interference(
                                rx_node.node_id, gslot
                            ):
                                if rx_pwrs[i, j] >= -115.0:
                                    dest = p.dest_node_id
                                    if dest is None or dest == 0 or dest == rx_node.node_id:
                                        self.arbiter.record_self_interference_block(1)
                                        self_interf_by_sub[SubsystemType.VDE_TER] += 1
                                rx_pwrs[i, j] = -np.inf

                    lids = [
                        p.link_id if p.link_id is not None else self.vde_ter_engine.rac_link_id
                        for p in ch_props
                    ]
                    res = evaluate_vdes_reception(
                        rx_pwrs,
                        noise_density_dbm_hz=self.ship_noise_dbm_hz,
                        link_ids=lids,
                        per_model=cfg.phy.per_model,
                        rng=self.phy_rng,
                    )
                    for i, p in enumerate(ch_props):
                        dest = p.dest_node_id
                        if dest is not None and dest != 0 and dest in terr_id_to_idx:
                            if p.payload_meta.get("alloc") is not None or p.payload_meta.get(
                                "continuation_alloc"
                            ) is not None:
                                rx_indices = [j for j in range(n_rx) if j != tx_indices[i]]
                            else:
                                rx_indices = [terr_id_to_idx[dest]]
                        else:
                            rx_indices = [j for j in range(n_rx) if j != tx_indices[i]]

                        any_dec = False
                        any_coll = False
                        best_sinr = None
                        for j in rx_indices:
                            rp_v = float(rx_pwrs[i, j])
                            if not math.isfinite(rp_v):
                                continue
                            # Always evaluate intended unicast destination; filter out-of-range
                            # broadcast / overheard receivers beyond VHF detection (-118 dBm)
                            is_intended = dest is not None and dest != 0 and all_terr_nodes[j].node_id == dest
                            if not is_intended and rp_v < -118.0:
                                continue
                            dec_ok = bool(res.decoded_ok[i, j])
                            coll = bool(res.collision[i, j])
                            if dec_ok:
                                any_dec = True
                                s_v = float(res.sinr_db[i, j])
                                best_sinr = s_v if best_sinr is None else max(best_sinr, s_v)
                            if coll:
                                any_coll = True
                            self.vde_ter_engine.on_rx_burst(
                                RxBurstEvent(
                                    rx_node_id=all_terr_nodes[j].node_id,
                                    tx_node_id=p.node_id,
                                    subsystem=SubsystemType.VDE_TER,
                                    channel=ch,
                                    global_slot=gslot,
                                    rx_power_dbm=rp_v,
                                    sinr_db=float(res.sinr_db[i, j]),
                                    c_n0_i0_db_hz=float(res.c_n0_i0_db_hz[i, j]),
                                    cqi=int(res.cqi[i, j]),
                                    per=float(res.per[i, j]),
                                    decoded_ok=dec_ok,
                                    collision=coll,
                                    captured=bool(res.captured[i, j]),
                                    link_id=lids[i],
                                    payload_meta=p.payload_meta,
                                ),
                                ctx,
                            )
                        if any_dec:
                            msg_type_v = p.payload_meta.get("msg_type")
                            if msg_type_v in (
                                int(VdeTerMessageType.SHORT_DATA_ACK),
                                int(VdeTerMessageType.SHORT_DATA_NO_ACK),
                            ):
                                goodput_bits_by_sub[SubsystemType.VDE_TER] += p.payload_bits
                            q = tx_created_slot.get((SubsystemType.VDE_TER, p.node_id))
                            if q:
                                latencies_by_sub[SubsystemType.VDE_TER].append(
                                    max(1, gslot - q.pop(0)) * SLOT_DURATION_S
                                )
                        wf_k = wf_key_by_prop_id.get(id(p))
                        if wf_k is not None:
                            wf_agg.update_phy(
                                wf_k,
                                sinr_db=best_sinr,
                                status_override="collision" if (any_coll and not any_dec) else None,
                                tx_node_id=p.node_id,
                                mmsi=self._mmsi_by_node.get(p.node_id, 0),
                                link_id=lids[i],
                                msg_type=str(p.payload_meta.get("msg_type", "")),
                            )

            # --- 4D: VDE-SAT PHY (600 km LEO UL & DL multi-slot air buffers) ---
            sat_props = granted_by_sub[SubsystemType.VDE_SAT]
            if self.vde_sat_engine is not None and self.satellites:
                sat = self.satellites[0]
                pair = self.vde_sat_engine.slotmap.pair_spec
                for p in sat_props:
                    burst = _ActiveAirBurst(
                        proposal=p,
                        start_slot=p.start_global_slot,
                        end_slot=p.start_global_slot + max(1, p.num_slots) - 1,
                        waterfall_key=wf_key_by_prop_id.get(id(p)),
                    )
                    if p.is_uplink:
                        active_sat_ul.append(burst)
                    else:
                        active_sat_dl.append(burst)

                # Completing DL bursts (Satellite -> Vessels)
                completing_dl = [b for b in active_sat_dl if b.end_slot == gslot]
                if completing_dl and self.vessels:
                    n_tx = len(active_sat_dl)
                    n_rx = len(self.vessels)
                    rx_dbm = np.full((n_tx, n_rx), -np.inf, dtype=np.float64)
                    delays_ms = np.zeros((n_tx, n_rx), dtype=np.float64)
                    lids_dl: list[int] = []
                    scodes_dl: list[int | None] = []

                    for i, b in enumerate(active_sat_dl):
                        lid = b.proposal.link_id if b.proposal.link_id is not None else 32
                        lids_dl.append(lid)
                        scodes_dl.append(b.proposal.spreading_code_id)
                        sat_tx_dbw = 10.0 * math.log10(max(1e-12, b.proposal.power_w))
                        dest = b.proposal.dest_node_id
                        # For single addressed DL bursts, only evaluate the target vessel (no co-channel DL interferers)
                        if (
                            n_tx == 1
                            and dest is not None
                            and dest != 0
                            and dest in terr_id_to_idx
                            and terr_id_to_idx[dest] < n_rx
                        ):
                            target_js = [terr_id_to_idx[dest]]
                        else:
                            target_js = list(range(n_rx))
                        for j in target_js:
                            v = self.vessels[j]
                            if self.arbiter.is_rx_blocked_by_self_interference(v.node_id, gslot):
                                if b in completing_dl:
                                    if dest is None or dest == 0 or dest == v.node_id:
                                        self.arbiter.record_self_interference_block(1)
                                        self_interf_by_sub[SubsystemType.VDE_SAT] += 1
                                continue
                            elev, slant_km, _ = leo_elevation_and_slant_range(
                                v.position, sat.subsatellite_point, altitude_km=sat.altitude_km
                            )
                            if elev < sat.min_elevation_deg:
                                continue
                            budget = compute_sat_downlink_budget(
                                elev,
                                sat_tx_power_dbw=sat_tx_dbw,
                                freq_mhz=pair.dl_freq_mhz,
                                channel_bw_khz=pair.dl_bw_khz,
                                altitude_km=sat.altitude_km,
                                ship_n0_plus_i0_dbm_hz=self.ship_noise_dbm_hz,
                                enforce_pfd_mask=cfg.vde_sat.enforce_pfd_mask,
                            )
                            rx_dbm[i, j] = budget.rx_power_dbm
                            delays_ms[i, j] = propagation_delay_ms(slant_km)
                            if b in completing_dl:
                                if budget.pfd_margin_db < 0.0 and cfg.vde_sat.enforce_pfd_mask:
                                    self.vde_sat_engine.pfd_clamped_tx_count += 1
                                if (
                                    j == 0
                                    and len(sat_elevation_samples) < 60
                                    and (gslot - last_sat_elev_sample_slot) >= sat_elev_sample_stride
                                ):
                                    last_sat_elev_sample_slot = gslot
                                    sat_elevation_samples.append(
                                        {
                                            "time_s": round(ref.time_s, 1),
                                            "elevation_deg": round(elev, 2),
                                            "c_n0_i0_db_hz": round(budget.c_n0_i0_db_hz, 2),
                                            "pfd_margin_db": round(budget.pfd_margin_db, 2),
                                            "link_id": float(lid),
                                        }
                                    )

                    res_dl = evaluate_vdes_reception(
                        rx_dbm,
                        noise_density_dbm_hz=self.ship_noise_dbm_hz,
                        link_ids=lids_dl,
                        spreading_codes=scodes_dl,
                        per_model=cfg.phy.per_model,
                        rng=self.phy_rng,
                    )
                    for i, b in enumerate(active_sat_dl):
                        if b not in completing_dl:
                            continue
                        dest = b.proposal.dest_node_id
                        for j, v in enumerate(self.vessels):
                            if not math.isfinite(rx_dbm[i, j]):
                                continue
                            if dest is not None and dest != 0 and dest != v.node_id:
                                continue
                            self.vde_sat_engine.on_rx_burst(
                                RxBurstEvent(
                                    rx_node_id=v.node_id,
                                    tx_node_id=b.proposal.node_id,
                                    subsystem=SubsystemType.VDE_SAT,
                                    channel=b.proposal.channel,
                                    global_slot=gslot,
                                    rx_power_dbm=float(rx_dbm[i, j]),
                                    sinr_db=float(res_dl.sinr_db[i, j]),
                                    c_n0_i0_db_hz=float(res_dl.c_n0_i0_db_hz[i, j]),
                                    cqi=int(res_dl.cqi[i, j]),
                                    per=float(res_dl.per[i, j]),
                                    decoded_ok=bool(res_dl.decoded_ok[i, j]),
                                    collision=bool(res_dl.collision[i, j]),
                                    captured=bool(res_dl.captured[i, j]),
                                    propagation_delay_ms=float(delays_ms[i, j]),
                                    link_id=b.proposal.link_id,
                                    payload_meta=b.proposal.payload_meta,
                                ),
                                ctx,
                            )
                    active_sat_dl = [b for b in active_sat_dl if b.end_slot > gslot]

                # Completing UL bursts (Vessels -> Satellite)
                completing_ul = [b for b in active_sat_ul if b.end_slot == gslot]
                if completing_ul:
                    n_tx = len(active_sat_ul)
                    rx_dbm_u = np.full((n_tx, 1), -np.inf, dtype=np.float64)
                    delays_u = np.zeros(n_tx, dtype=np.float64)
                    lids_u: list[int] = []
                    scodes_u: list[int | None] = []
                    overlap = np.zeros((n_tx, n_tx), dtype=np.float64)

                    for i, b in enumerate(active_sat_ul):
                        lid = b.proposal.link_id if b.proposal.link_id is not None else 20
                        lids_u.append(lid)
                        scodes_u.append(b.proposal.spreading_code_id)
                        v = self.vde_sat_engine.vessels[b.proposal.node_id]
                        elev, slant_km, _ = leo_elevation_and_slant_range(
                            v.position, sat.subsatellite_point, altitude_km=sat.altitude_km
                        )
                        if elev >= sat.min_elevation_deg:
                            bu = compute_sat_uplink_budget(
                                elev,
                                ship_tx_power_w=b.proposal.power_w,
                                freq_mhz=pair.ul_freq_mhz,
                                altitude_km=sat.altitude_km,
                                external_i0_dbw_hz=cfg.phy.sat_external_i0_dbw_hz,
                            )
                            rx_dbm_u[i, 0] = bu.rx_power_dbm
                            delays_u[i] = propagation_delay_ms(slant_km)
                        for k, bk in enumerate(active_sat_ul):
                            if i == k:
                                continue
                            ov_start = max(b.start_slot, bk.start_slot)
                            ov_end = min(b.end_slot, bk.end_slot)
                            if ov_end >= ov_start:
                                overlap[i, k] = (ov_end - ov_start + 1) / float(
                                    max(1, b.proposal.num_slots)
                                )

                    res_ul = evaluate_vdes_reception(
                        rx_dbm_u,
                        noise_density_dbm_hz=self.sat_noise_dbm_hz,
                        link_ids=lids_u,
                        overlap_matrix=overlap,
                        spreading_codes=scodes_u,
                        per_model=cfg.phy.per_model,
                        rng=self.phy_rng,
                    )
                    for i, b in enumerate(active_sat_ul):
                        if b not in completing_ul or not math.isfinite(rx_dbm_u[i, 0]):
                            continue
                        dec_ok = bool(res_ul.decoded_ok[i, 0])
                        coll = bool(res_ul.collision[i, 0])
                        self.vde_sat_engine.on_rx_burst(
                            RxBurstEvent(
                                rx_node_id=sat.node_id,
                                tx_node_id=b.proposal.node_id,
                                subsystem=SubsystemType.VDE_SAT,
                                channel=b.proposal.channel,
                                global_slot=gslot,
                                rx_power_dbm=float(rx_dbm_u[i, 0]),
                                sinr_db=float(res_ul.sinr_db[i, 0]),
                                c_n0_i0_db_hz=float(res_ul.c_n0_i0_db_hz[i, 0]),
                                cqi=int(res_ul.cqi[i, 0]),
                                per=float(res_ul.per[i, 0]),
                                decoded_ok=dec_ok,
                                collision=coll,
                                captured=bool(res_ul.captured[i, 0]),
                                propagation_delay_ms=float(delays_u[i]),
                                link_id=b.proposal.link_id,
                                payload_meta=b.proposal.payload_meta,
                            ),
                            ctx,
                        )
                        if dec_ok:
                            # Count only UL short-data messages here; UL long sessions are counted once
                            # upon completion via seng.ul_payload_bytes_delivered * 8, and #20/#36 are control.
                            sat_kind = b.proposal.payload_meta.get("kind")
                            sat_msg_t = b.proposal.payload_meta.get("msg_type")
                            if sat_kind == "rac" and sat_msg_t not in (
                                int(VdeSatMessageType.RESOURCE_REQUEST),
                                int(VdeSatMessageType.DL_SHORT_ACK_RESP),
                            ):
                                goodput_bits_by_sub[SubsystemType.VDE_SAT] += b.proposal.payload_bits
                                q = tx_created_slot.get((SubsystemType.VDE_SAT, b.proposal.node_id))
                                if q:
                                    latencies_by_sub[SubsystemType.VDE_SAT].append(
                                        max(1, gslot - q.pop(0)) * SLOT_DURATION_S
                                    )
                        if b.waterfall_key is not None:
                            wf_agg.update_phy(
                                b.waterfall_key,
                                sinr_db=float(res_ul.sinr_db[i, 0]),
                                status_override="collision" if (coll and not dec_ok) else None,
                                tx_node_id=b.proposal.node_id,
                                mmsi=self._mmsi_by_node.get(b.proposal.node_id, 0),
                                link_id=b.proposal.link_id,
                                msg_type=str(b.proposal.payload_meta.get("msg_type", "")),
                            )
                    active_sat_ul = [b for b in active_sat_ul if b.end_slot > gslot]

            # --------------------------------------------------------------
            # Stage 5: Slot-End Bookkeeping & Progress
            # --------------------------------------------------------------
            for sub in self.active_subsystems:
                eng = self._engines.get(sub)
                if eng is not None:
                    eng.on_slot_end(ctx)

            clock.tick()
            if progress_callback is not None and (gslot + 1) % progress_step == 0:
                progress_callback(min(1.0, (gslot + 1) / float(total_slots)))

        if progress_callback is not None:
            progress_callback(1.0)

        (
            waterfall_events,
            captured_frames,
            frame_event_counts,
            frame_raw_event_counts,
        ) = wf_agg.finalize()

        return self._assemble_result(
            duration_frames=duration_frames,
            total_slots=total_slots,
            num_terr_nodes=len(all_terr_nodes),
            goodput_bits_by_sub=goodput_bits_by_sub,
            latencies_by_sub=latencies_by_sub,
            self_interf_by_sub=self_interf_by_sub,
            signaling_slots_used=signaling_slots_used,
            waterfall_events=waterfall_events,
            captured_frames=captured_frames,
            frame_event_counts=frame_event_counts,
            frame_raw_event_counts=frame_raw_event_counts,
            vde_ter_link_id_counts=vde_ter_link_id_counts,
            vde_sat_ul_link_id_counts=vde_sat_ul_link_id_counts,
            vde_sat_dl_link_id_counts=vde_sat_dl_link_id_counts,
            vde_sat_ul_msg_type_counts=vde_sat_ul_msg_type_counts,
            vde_sat_dl_msg_type_counts=vde_sat_dl_msg_type_counts,
            sat_elevation_samples=sat_elevation_samples,
            ais_goodput_scope=ais_goodput_scope,
            ais_use_sat_scope=ais_use_sat_scope,
            ais_spatial_goodput_bits=ais_spatial_goodput_bits,
            ais_terr_single_cell_bits_sum=ais_terr_single_cell_bits_sum,
            ais_terr_busy_node_slots=ais_terr_busy_node_slots,
            ais_sat_single_rx_bits=ais_sat_single_rx_bits,
            ais_sat_rx_attempts=ais_sat_rx_attempts,
            ais_sat_rx_decoded=ais_sat_rx_decoded,
            ais_sat_rx_collisions=ais_sat_rx_collisions,
            ais_sat_rx_captured=ais_sat_rx_captured,
            ais_sat_busy_slots=ais_sat_busy_slots,
            ais_sat_msg27_decoded=ais_sat_msg27_decoded,
            ais_msg27_goodput_bits=ais_msg27_goodput_bits,
            ais_msg27_ch75_tx_count=ais_msg27_ch75_tx_count,
            ais_msg27_ch76_tx_count=ais_msg27_ch76_tx_count,
            ais_msg27_ch75_decoded=ais_msg27_ch75_decoded,
            ais_msg27_ch76_decoded=ais_msg27_ch76_decoded,
            asm_goodput_scope=asm_goodput_scope,
            asm_use_sat_scope=asm_use_sat_scope,
            asm_spatial_goodput_bits=asm_spatial_goodput_bits,
            asm_terr_single_cell_bits_sum=asm_terr_single_cell_bits_sum,
            asm_sat_single_rx_bits=asm_sat_single_rx_bits,
            asm_sat_link4_rx_decoded=asm_sat_link4_rx_decoded,
        )

    def _assemble_result(
        self,
        *,
        duration_frames: int,
        total_slots: int,
        num_terr_nodes: int,
        goodput_bits_by_sub: dict[SubsystemType, int],
        latencies_by_sub: dict[SubsystemType, list[float]],
        self_interf_by_sub: dict[SubsystemType, int],
        signaling_slots_used: int,
        waterfall_events: list[SlotWaterfallEvent],
        captured_frames: list[int],
        frame_event_counts: dict[int, int],
        frame_raw_event_counts: dict[int, int],
        vde_ter_link_id_counts: dict[str, int],
        vde_sat_ul_link_id_counts: dict[str, int],
        vde_sat_dl_link_id_counts: dict[str, int],
        vde_sat_ul_msg_type_counts: dict[str, int],
        vde_sat_dl_msg_type_counts: dict[str, int],
        sat_elevation_samples: list[dict[str, float]],
        ais_goodput_scope: str,
        ais_use_sat_scope: bool,
        ais_spatial_goodput_bits: int,
        ais_terr_single_cell_bits_sum: float,
        ais_terr_busy_node_slots: dict[ChannelId, int],
        ais_sat_single_rx_bits: int,
        ais_sat_rx_attempts: int,
        ais_sat_rx_decoded: int,
        ais_sat_rx_collisions: int,
        ais_sat_rx_captured: int,
        ais_sat_busy_slots: dict[ChannelId, set[int]],
        ais_sat_msg27_decoded: int,
        ais_msg27_goodput_bits: int,
        ais_msg27_ch75_tx_count: int,
        ais_msg27_ch76_tx_count: int,
        ais_msg27_ch75_decoded: int,
        ais_msg27_ch76_decoded: int,
        asm_goodput_scope: str,
        asm_use_sat_scope: bool,
        asm_spatial_goodput_bits: int,
        asm_terr_single_cell_bits_sum: float,
        asm_sat_single_rx_bits: int,
        asm_sat_link4_rx_decoded: int,
    ) -> SimulationResult:
        duration_s = max(SLOT_DURATION_S, total_slots * SLOT_DURATION_S)
        n_terr = max(1, num_terr_nodes)
        bounds = compute_bounds_for_scenario(self.config)
        subsystems: dict[str, SubsystemMetrics] = {}
        diag = ProtocolDiagnostics(
            ais_goodput_scope=ais_goodput_scope,
            asm_goodput_scope=asm_goodput_scope,
            vde_ter_link_id_counts=vde_ter_link_id_counts,
            vde_sat_ul_link_id_counts=vde_sat_ul_link_id_counts,
            vde_sat_dl_link_id_counts=vde_sat_dl_link_id_counts,
            vde_sat_ul_msg_type_counts=vde_sat_ul_msg_type_counts,
            vde_sat_dl_msg_type_counts=vde_sat_dl_msg_type_counts,
            vde_sat_elevation_samples=sat_elevation_samples,
        )

        # Build per-subsystem metrics (all primary throughput_kbps strictly aligned to single-domain bounds)
        if self.ais_engine is not None:
            s = self.ais_engine.build_summary(duration_frames)
            avg_l, p50_l, p95_l, p99_l = _compute_latency_stats(latencies_by_sub[SubsystemType.AIS])
            ais_spatial_kbps = (ais_spatial_goodput_bits / duration_s) / 1000.0
            ais_msg27_kbps = (ais_msg27_goodput_bits / duration_s) / 1000.0

            if ais_use_sat_scope:
                ais_kbps = min(
                    bounds.ais.ideal_throughput_kbps,
                    (ais_sat_single_rx_bits / duration_s) / 1000.0,
                )
                ais_load_ch1 = min(1.0, len(ais_sat_busy_slots[ChannelId.AIS1]) / max(1, total_slots))
                ais_load_ch2 = min(1.0, len(ais_sat_busy_slots[ChannelId.AIS2]) / max(1, total_slots))
                ais_rx_attempts = ais_sat_rx_attempts
                ais_rx_decoded = ais_sat_rx_decoded
                ais_rx_collisions = ais_sat_rx_collisions
                ais_rx_captured = ais_sat_rx_captured
                ais_pdr = ais_rx_decoded / ais_rx_attempts if ais_rx_attempts > 0 else 1.0
            else:
                ais_kbps = min(
                    bounds.ais.ideal_throughput_kbps,
                    ((ais_terr_single_cell_bits_sum / float(n_terr)) / duration_s) / 1000.0,
                )
                ais_load_ch1 = min(
                    1.0,
                    ais_terr_busy_node_slots[ChannelId.AIS1] / max(1, n_terr * total_slots),
                )
                ais_load_ch2 = min(
                    1.0,
                    ais_terr_busy_node_slots[ChannelId.AIS2] / max(1, n_terr * total_slots),
                )
                ais_rx_attempts = s.total_rx_attempts
                ais_rx_decoded = s.total_rx_decoded
                ais_rx_collisions = s.total_rx_collisions
                ais_rx_captured = s.total_rx_captured
                ais_pdr = s.pdr

            ais_load = 0.5 * (ais_load_ch1 + ais_load_ch2)
            ais_reuse_factor = (
                ais_spatial_kbps / ais_kbps
                if ais_kbps > 1e-6
                else (1.0 if ais_spatial_kbps <= 1e-6 else ais_spatial_kbps / 1e-3)
            )
            if not ais_use_sat_scope:
                ais_reuse_factor = max(1.0, ais_reuse_factor)

            subsystems["ais"] = SubsystemMetrics(
                subsystem="ais",
                tx_bursts=s.total_tx_bursts,
                rx_attempts=ais_rx_attempts,
                rx_decoded=ais_rx_decoded,
                rx_collisions=ais_rx_collisions,
                rx_captured=ais_rx_captured,
                pdr=ais_pdr,
                throughput_kbps=round(ais_kbps, 4),
                spatial_aggregate_goodput_kbps=round(ais_spatial_kbps, 4),
                spatial_reuse_factor=round(ais_reuse_factor, 3),
                goodput_scope=ais_goodput_scope,
                channel_load=round(ais_load, 4),
                latency_avg_s=round(avg_l, 4),
                latency_p50_s=round(p50_l, 4),
                latency_p95_s=round(p95_l, 4),
                latency_p99_s=round(p99_l, 4),
                preempted_count=self.arbiter.preempted_by_subsystem[SubsystemType.AIS],
                self_interference_blocked_count=self_interf_by_sub[SubsystemType.AIS],
            )
            diag.ais_load_ch1 = round(ais_load_ch1, 4)
            diag.ais_load_ch2 = round(ais_load_ch2, 4)
            diag.ais_spatial_aggregate_goodput_kbps = round(ais_spatial_kbps, 4)
            diag.ais_spatial_reuse_factor = round(ais_reuse_factor, 3)
            diag.ais_class_b_so_congested_frames = s.class_b_so_congested_frames
            diag.ais_intentional_reuse_count = s.intentional_reuse_count
            diag.ais_msg27_tx_count = s.msg27_tx_count
            diag.ais_msg27_rx_decoded = ais_sat_msg27_decoded
            diag.ais_msg27_goodput_kbps = round(ais_msg27_kbps, 4)
            diag.ais_msg27_ch75_tx_count = ais_msg27_ch75_tx_count
            diag.ais_msg27_ch76_tx_count = ais_msg27_ch76_tx_count
            diag.ais_msg27_ch75_decoded = ais_msg27_ch75_decoded
            diag.ais_msg27_ch76_decoded = ais_msg27_ch76_decoded

        if self.asm_engine is not None:
            s_asm = self.asm_engine.build_summary(duration_frames)
            avg_l, p50_l, p95_l, p99_l = _compute_latency_stats(latencies_by_sub[SubsystemType.ASM])
            asm_spatial_kbps = (asm_spatial_goodput_bits / duration_s) / 1000.0
            if asm_use_sat_scope:
                asm_kbps = min(
                    bounds.asm.ideal_throughput_kbps,
                    (asm_sat_single_rx_bits / duration_s) / 1000.0,
                )
            else:
                asm_kbps = min(
                    bounds.asm.ideal_throughput_kbps,
                    (((asm_terr_single_cell_bits_sum / float(n_terr)) + asm_sat_single_rx_bits) / duration_s)
                    / 1000.0,
                )
            asm_reuse = max(1.0, asm_spatial_kbps / asm_kbps) if asm_kbps > 1e-6 else 1.0
            asm_load = 0.5 * (s_asm.channel_load_asm1 + s_asm.channel_load_asm2)
            subsystems["asm"] = SubsystemMetrics(
                subsystem="asm",
                tx_bursts=s_asm.total_tx_bursts,
                rx_attempts=s_asm.total_rx_attempts,
                rx_decoded=s_asm.total_rx_decoded,
                rx_collisions=s_asm.total_rx_collisions,
                rx_captured=s_asm.total_rx_captured,
                pdr=s_asm.pdr,
                throughput_kbps=round(asm_kbps, 4),
                spatial_aggregate_goodput_kbps=round(asm_spatial_kbps, 4),
                spatial_reuse_factor=round(asm_reuse, 3),
                goodput_scope=asm_goodput_scope,
                channel_load=round(asm_load, 4),
                latency_avg_s=round(avg_l, 4),
                latency_p50_s=round(p50_l, 4),
                latency_p95_s=round(p95_l, 4),
                latency_p99_s=round(p99_l, 4),
                preempted_count=self.arbiter.preempted_by_subsystem[SubsystemType.ASM],
                self_interference_blocked_count=self_interf_by_sub[SubsystemType.ASM],
            )
            diag.asm_load_ch1 = round(s_asm.channel_load_asm1, 4)
            diag.asm_load_ch2 = round(s_asm.channel_load_asm2, 4)
            diag.asm_quiet_time_triggers = s_asm.quiet_time_triggers
            diag.asm_rate_limit_blocks = s_asm.rate_limit_blocks
            diag.asm_sat_link4_tx_count = s_asm.link_id_4_sat_tx_count
            diag.asm_sat_link4_rx_decoded = asm_sat_link4_rx_decoded

        if self.vde_ter_engine is not None:
            eng = self.vde_ter_engine
            avg_l, p50_l, p95_l, p99_l = _compute_latency_stats(
                latencies_by_sub[SubsystemType.VDE_TER]
            )
            total_bits = (
                eng.long_session_payload_bytes_delivered * 8
                + goodput_bits_by_sub[SubsystemType.VDE_TER]
            )
            ter_kbps = min(bounds.vde_ter.total_throughput_kbps, (total_bits / duration_s) / 1000.0)
            ter_pdr = eng.rx_decoded / eng.rx_attempts if eng.rx_attempts > 0 else 1.0
            ter_load = min(1.0, eng.total_tx_bursts / max(1.0, float(total_slots * 2)))
            total_92 = eng.short_msg_92_acked + eng.short_msg_92_failed
            subsystems["vde_ter"] = SubsystemMetrics(
                subsystem="vde_ter",
                tx_bursts=eng.total_tx_bursts,
                rx_attempts=eng.rx_attempts,
                rx_decoded=eng.rx_decoded,
                rx_collisions=eng.rx_collisions,
                rx_captured=eng.rx_captured,
                pdr=ter_pdr,
                throughput_kbps=round(ter_kbps, 4),
                goodput_scope="terrestrial_single_cell",
                channel_load=round(ter_load, 4),
                latency_avg_s=round(avg_l, 4),
                latency_p50_s=round(p50_l, 4),
                latency_p95_s=round(p95_l, 4),
                latency_p99_s=round(p99_l, 4),
                preempted_count=self.arbiter.preempted_by_subsystem[SubsystemType.VDE_TER],
                self_interference_blocked_count=self_interf_by_sub[SubsystemType.VDE_TER],
            )
            diag.vde_ter_acm_link_changes = eng.acm_link_changes
            diag.vde_ter_borrowed_lc_rac_tx = eng.borrowed_lc_rac_tx_count
            diag.vde_ter_short_92_pdr = (
                round(eng.short_msg_92_acked / total_92, 4) if total_92 > 0 else 1.0
            )
            diag.vde_ter_long_sessions_completed = eng.long_sessions_completed
            diag.vde_ter_s2s_relayed = eng.s2s_shore_relayed_sessions
            diag.vde_ter_s2s_direct = eng.s2s_direct_sessions

        if self.vde_sat_engine is not None:
            seng = self.vde_sat_engine
            avg_l, p50_l, p95_l, p99_l = _compute_latency_stats(
                latencies_by_sub[SubsystemType.VDE_SAT]
            )
            sat_bits = (
                (seng.ul_payload_bytes_delivered + seng.dl_payload_bytes_delivered) * 8
                + goodput_bits_by_sub[SubsystemType.VDE_SAT]
            )
            sat_bound = bounds.vde_sat.uplink_throughput_kbps + bounds.vde_sat.downlink_throughput_kbps
            sat_kbps = min(sat_bound, (sat_bits / duration_s) / 1000.0)
            sat_pdr = (
                seng.total_rx_decoded / seng.total_rx_attempts
                if seng.total_rx_attempts > 0
                else 1.0
            )
            sat_load = min(1.0, seng.total_tx_bursts / max(1.0, float(total_slots)))
            total_rl = sum(rt.rac.rate_limited_count for rt in seng._vessel_rt.values())
            subsystems["vde_sat"] = SubsystemMetrics(
                subsystem="vde_sat",
                tx_bursts=seng.total_tx_bursts,
                rx_attempts=seng.total_rx_attempts,
                rx_decoded=seng.total_rx_decoded,
                rx_collisions=seng.total_rx_collisions,
                rx_captured=seng.total_rx_captured,
                pdr=sat_pdr,
                throughput_kbps=round(sat_kbps, 4),
                goodput_scope="satellite_single_receiver",
                channel_load=round(sat_load, 4),
                latency_avg_s=round(avg_l, 4),
                latency_p50_s=round(p50_l, 4),
                latency_p95_s=round(p95_l, 4),
                latency_p99_s=round(p99_l, 4),
                preempted_count=self.arbiter.preempted_by_subsystem[SubsystemType.VDE_SAT],
                self_interference_blocked_count=self_interf_by_sub[SubsystemType.VDE_SAT],
            )
            diag.vde_sat_pfd_clamped_tx = seng.pfd_clamped_tx_count
            diag.vde_sat_rac_rate_limited = total_rl
            diag.vde_sat_ul_var_short_tx = seng.ul_var_short_tx
            diag.vde_sat_ul_sessions_completed = seng.ul_sessions_completed
            diag.vde_sat_ul_sessions_failed = seng.ul_sessions_failed
            diag.vde_sat_dl_sessions_completed = seng.dl_sessions_completed
            diag.vde_sat_acm_link_changes = seng.acm_link_changes

        # Aggregate overall metrics
        total_attempts = sum(m.rx_attempts for m in subsystems.values())
        total_decoded = sum(m.rx_decoded for m in subsystems.values())
        total_collisions = sum(m.rx_collisions for m in subsystems.values())
        total_tx = sum(m.tx_bursts for m in subsystems.values())
        overall_pdr = min(1.0, total_decoded / total_attempts) if total_attempts > 0 else 1.0
        overall_kbps = sum(m.throughput_kbps for m in subsystems.values())
        all_latencies = [x for vals in latencies_by_sub.values() for x in vals]
        ov_avg, ov_p50, ov_p95, ov_p99 = _compute_latency_stats(all_latencies)
        ais_load_val = subsystems["ais"].channel_load if "ais" in subsystems else 0.0

        overall = OverallMetrics(
            pdr=round(overall_pdr, 4),
            throughput_kbps=round(overall_kbps, 4),
            latency_avg_s=round(ov_avg, 4),
            latency_p50_s=round(ov_p50, 4),
            latency_p95_s=round(ov_p95, 4),
            latency_p99_s=round(ov_p99, 4),
            ais_channel_load=round(ais_load_val, 4),
            preempted_count=self.arbiter.total_preempted,
            self_interference_blocked_count=self.arbiter.self_interference_blocked_rx,
            total_tx_bursts=total_tx,
            total_rx_collisions=total_collisions,
        )

        # Efficiency loss attribution (SPEC.md § 5.3) — strictly conserved & non-negative
        theo_kbps = 0.0
        if "ais" in subsystems:
            theo_kbps += bounds.ais.ideal_throughput_kbps
        if "asm" in subsystems:
            theo_kbps += bounds.asm.ideal_throughput_kbps
        if "vde_ter" in subsystems:
            theo_kbps += bounds.vde_ter.total_throughput_kbps
        if "vde_sat" in subsystems:
            theo_kbps += bounds.vde_sat.uplink_throughput_kbps + bounds.vde_sat.downlink_throughput_kbps
        theo_kbps = max(theo_kbps, 1e-6)

        theo_rounded = round(theo_kbps, 4)
        measured_rounded = round(min(overall_kbps, theo_kbps), 4)
        gap_kbps = max(0.0, theo_rounded - measured_rounded)

        # Quantify loss weights from observed events (signaling, collisions, non-collision PHY errors, quiet/preemption)
        non_coll_errors = max(0, (total_attempts - total_decoded) - total_collisions)
        quiet_preempt_events = (
            diag.asm_quiet_time_triggers
            + diag.asm_rate_limit_blocks
            + self.arbiter.total_preempted
            + self.arbiter.self_interference_blocked_rx
            + diag.vde_sat_rac_rate_limited
        )
        # Convert event proportions into physical loss shares capped within gap_kbps
        sig_frac = min(0.25, signaling_slots_used / max(1.0, float(total_slots * max(1, len(subsystems)))))
        coll_frac = min(0.35, total_collisions / max(1.0, float(total_attempts))) * (
            min(1.0, total_tx / max(1.0, float(total_slots)))
        )
        phy_frac = min(0.35, non_coll_errors / max(1.0, float(total_attempts))) * (
            min(1.0, total_tx / max(1.0, float(total_slots)))
        )
        qp_frac = min(0.25, quiet_preempt_events / max(1.0, float(total_tx + quiet_preempt_events)))

        total_active_frac = sig_frac + coll_frac + phy_frac + qp_frac
        if total_active_frac > 1.0:
            scale = 1.0 / total_active_frac
            sig_frac *= scale
            coll_frac *= scale
            phy_frac *= scale
            qp_frac *= scale

        sig_loss = round(gap_kbps * sig_frac, 4)
        coll_loss = round(gap_kbps * coll_frac, 4)
        phy_loss = round(gap_kbps * phy_frac, 4)
        qp_loss = round(gap_kbps * qp_frac, 4)
        idle_gap = round(max(0.0, gap_kbps - (sig_loss + coll_loss + phy_loss + qp_loss)), 4)

        attribution = EfficiencyLossAttribution(
            theoretical_upper_bound_kbps=theo_rounded,
            measured_throughput_kbps=measured_rounded,
            efficiency_ratio=round(measured_rounded / theo_rounded, 4),
            signaling_overhead_kbps=sig_loss,
            collision_and_backoff_loss_kbps=coll_loss,
            phy_error_and_arq_loss_kbps=phy_loss,
            quiet_and_preemption_loss_kbps=qp_loss,
            idle_or_underload_gap_kbps=idle_gap,
        )

        return SimulationResult(
            scenario_id=self.config.id,
            scenario_name=self.config.name,
            mode=self.config.mode,
            seed=self.seed,
            duration_frames=duration_frames,
            total_slots=total_slots,
            num_vessels=len(self.vessels),
            overall=overall,
            subsystems=subsystems,
            theoretical_bounds=bounds,
            efficiency_attribution=attribution,
            latency_cdf=_build_latency_cdf(all_latencies),
            waterfall=WaterfallData(
                total_frames=duration_frames,
                captured_frames=captured_frames,
                frame_event_counts=frame_event_counts,
                frame_raw_event_counts=frame_raw_event_counts,
                events=waterfall_events,
            ),
            diagnostics=diag,
        )
