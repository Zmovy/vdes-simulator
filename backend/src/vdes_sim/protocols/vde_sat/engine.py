"""VDE-SAT ProtocolEngine implementation & standalone 600 km LEO runner (ITU-R M.2092-2 Annex 5).

Integrates:
- 600 km LEO dynamic orbit geometry, Table 14/56 antenna gains, and § A1-2.1 PFD mask clamping
- Channel Pairs A-F & 3-subframe 810+720+720 SBB Slotmap with half-/full-duplex Guard Slots
- BBSC (#1..#6) & ASC (#10 MAC, #12 Alloc, #13 UL ACK, #34 UL Short ACK, #14/#16 DL Short)
- RAC default 5-slot Link ID 20 & M.2092-2 #37/#38 variable-length (Link IDs 21-24) short messages
- Dynamic MAC #10 SI window adaptation & 15-minute 3-access per-vessel quota
- Uplink long sessions (#20 -> #12 -> #30/#31/#32 -> #13 200-burst sliding window, ACM, power control)
- Downlink long sessions (#12 -> #30/#31/#32 -> #29 6x5-slot DSCH 3-subframe redundant ACK & broadcast)
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from vdes_sim.core.clock import SimClock
from vdes_sim.core.constants import (
    LINK_ID_SPECS,
    SAT_N0_DBM_HZ,
    SHIP_N0_PLUS_I0_DBM_HZ,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
    VDE_SAT_RAC_15MIN_ACCESS_LIMIT,
)
from vdes_sim.core.entities import LeoSatellite, VesselNode
from vdes_sim.core.types import (
    ChannelId,
    PerModelType,
    PreemptReason,
    RxBurstEvent,
    SlotContext,
    SlotState,
    SlotStateView,
    SubsystemType,
    TxPriority,
    TxProposal,
)
from vdes_sim.phy.geometry import leo_elevation_and_slant_range, propagation_delay_ms
from vdes_sim.phy.link_budget import (
    compute_sat_downlink_budget,
    compute_sat_uplink_budget,
    cqi_to_sinr_db,
    sinr_to_c_n0_i0,
)
from vdes_sim.phy.medium import evaluate_vdes_reception
from vdes_sim.plugins.base import (
    DEFAULT_PLUGIN_REGISTRY,
    BaseAcmPolicy,
    BaseRacBackoffPolicy,
    BaseResourceScheduler,
    ProtocolEngine,
)
from vdes_sim.protocols.vde_sat.downlink_session import (
    DownlinkAck29Message,
    VdeSatDownlinkRxSession,
    VdeSatDownlinkTxSession,
)
from vdes_sim.protocols.vde_sat.rac import (
    MacControlMessage,
    MediaAccessPriority,
    SatRacAccessRequest,
    ScheduledSatRacTx,
    VdeSatRacController,
)
from vdes_sim.protocols.vde_sat.slotmap import (
    VDE_SAT_ASC_LINK_ID,
    VDE_SAT_BBSC_LINK_ID,
    VDE_SAT_DEFAULT_ASC_BURSTS,
    VDE_SAT_DEFAULT_BBSC_BURSTS,
    VDE_SAT_DEFAULT_MAX_RETRIES,
    VDE_SAT_DEFAULT_RAC_SI_UNITS,
    VDE_SAT_DSCH_LINK_ID,
    VDE_SAT_RAC_SI_STEP_SLOTS,
    VDE_SAT_UL_DC_LINK_IDS,
    ChannelPairId,
    SatSlotFunction,
    VdeSatMessageType,
    VdeSatSlotmap,
    get_allowed_dl_link_ids,
)
from vdes_sim.protocols.vde_sat.uplink_session import (
    SatAcmControl,
    SatDataFragment,
    SatPowerControl,
    SatResourceAllocationEntry,
    SatSessionState,
    UplinkAck13Message,
    VdeSatUplinkRxSession,
    VdeSatUplinkTxSession,
    apply_power_control_w,
)

# Normative VDE-SAT engine constants (ITU-R M.2092-2 Annex 5)
VDE_SAT_MAX_ALLOCS_PER_MSG12: int = 4  # Table 76 (Ship 1..4 per #12)
VDE_SAT_MAX_ACKS_PER_MSG34: int = 6  # Table 83 (Ship 1..6 per #34)
VDE_SAT_RAC_ACK_TIMEOUT_SLOTS: int = 900  # Wait through next subframe ASC (~24 s)
VDE_SAT_DEFAULT_GOLD_CODE_ID: int = 0  # SS0 per Table 62 / § A5-2.5.2


class SatThresholdHysteresisAcm(BaseAcmPolicy):
    """C/(N0+I0) threshold-with-hysteresis ACM policy for VDE-SAT UL (21-24) and DL (25-29, 32-34).

    Converts reported CQI (at current Link ID's symbol rate) to waveform-invariant C/(N0+I0)
    (M.2092-2 § A2-1.2.8) so transitions across differing symbol rates & spreading factors
    (e.g., Link ID 25 4.2 ksps <-> Link ID 26/27 33.6 ksps, or Link ID 29 with Es/N0=N/A)
    are evaluated on a common physical metric.
    """

    def __init__(
        self,
        *,
        upgrade_margin_db: float = 2.0,
        downgrade_margin_db: float = 0.5,
    ) -> None:
        self.upgrade_margin_db = upgrade_margin_db
        self.downgrade_margin_db = downgrade_margin_db

    def select_link_id(
        self,
        current_link_id: int,
        cqi: int,
        allowed_link_ids: tuple[int, ...],
        all_acked: bool = True,
    ) -> int:
        if current_link_id not in allowed_link_ids:
            raise ValueError(
                f"current_link_id {current_link_id} not in allowed_link_ids {allowed_link_ids}"
            )
        if not all_acked or len(allowed_link_ids) <= 1:
            return current_link_id

        cur_spec = LINK_ID_SPECS[current_link_id]
        sinr_db = cqi_to_sinr_db(cqi)
        c_n0_i0 = sinr_to_c_n0_i0(sinr_db, cur_spec.symbol_rate_ksps)
        idx = allowed_link_ids.index(current_link_id)

        if idx > 0 and c_n0_i0 < cur_spec.c_n0_i0_threshold_db_hz + self.downgrade_margin_db:
            return allowed_link_ids[idx - 1]

        if idx < len(allowed_link_ids) - 1:
            next_lid = allowed_link_ids[idx + 1]
            next_th = LINK_ID_SPECS[next_lid].c_n0_i0_threshold_db_hz
            if c_n0_i0 >= next_th + self.upgrade_margin_db:
                return next_lid

        return current_link_id


DEFAULT_PLUGIN_REGISTRY.register(
    "acm", "sat_threshold_hysteresis", SatThresholdHysteresisAcm, overwrite=True
)


class _DefaultSatFifoScheduler(BaseResourceScheduler):
    """FIFO DC resource scheduler (ordered by created_slot) when standalone without vde_ter."""

    def select_requests(
        self, pending_requests: list[dict[str, Any]], available_channels: int
    ) -> list[dict[str, Any]]:
        if available_channels <= 0 or not pending_requests:
            return []
        return sorted(pending_requests, key=lambda r: int(r.get("created_slot", 0)))[
            :available_channels
        ]


class _DefaultSatSjfScheduler(BaseResourceScheduler):
    """Shortest-Job-First DC resource scheduler."""

    def select_requests(
        self, pending_requests: list[dict[str, Any]], available_channels: int
    ) -> list[dict[str, Any]]:
        if available_channels <= 0 or not pending_requests:
            return []
        return sorted(
            pending_requests,
            key=lambda r: (int(r.get("payload_bytes", 0)), int(r.get("created_slot", 0))),
        )[:available_channels]


class _DefaultSatPriorityScheduler(BaseResourceScheduler):
    """Priority-first DC resource scheduler (lower numeric priority served first)."""

    def select_requests(
        self, pending_requests: list[dict[str, Any]], available_channels: int
    ) -> list[dict[str, Any]]:
        if available_channels <= 0 or not pending_requests:
            return []
        return sorted(
            pending_requests,
            key=lambda r: (int(r.get("priority", 0)), int(r.get("created_slot", 0))),
        )[:available_channels]


for _sched_name, _sched_cls in (
    ("fifo", _DefaultSatFifoScheduler),
    ("sjf", _DefaultSatSjfScheduler),
    ("priority_weighted", _DefaultSatPriorityScheduler),
):
    if _sched_name not in DEFAULT_PLUGIN_REGISTRY.list_plugins("scheduler").get("scheduler", []):
        DEFAULT_PLUGIN_REGISTRY.register("scheduler", _sched_name, _sched_cls)


def select_best_sat_link_id_for_cn0(
    c_n0_i0_db_hz: float,
    allowed_link_ids: tuple[int, ...],
    *,
    margin_db: float = 1.5,
) -> int:
    """Choose the highest-rate Link ID in allowed_link_ids sustainable at c_n0_i0_db_hz."""
    chosen = allowed_link_ids[0]
    for lid in allowed_link_ids:
        if c_n0_i0_db_hz >= LINK_ID_SPECS[lid].c_n0_i0_threshold_db_hz + margin_db:
            chosen = lid
    return chosen


def select_uplink_power_control(
    c_n0_i0_db_hz: float,
    link_id: int,
) -> SatPowerControl:
    """Select Table 82 Field 7 power control command from observed uplink C/(N0+I0) margin."""
    margin_db = c_n0_i0_db_hz - LINK_ID_SPECS[link_id].c_n0_i0_threshold_db_hz
    if margin_db < 1.5:
        return SatPowerControl.INCREASE_3_DB
    if margin_db >= 16.0:
        return SatPowerControl.REDUCE_10_DB
    if margin_db >= 8.0:
        return SatPowerControl.REDUCE_3_DB
    return SatPowerControl.DEFAULT


@dataclass(slots=True)
class VdeSatEngineConfig:
    """Configuration options for the standalone or coupled VDE-SAT protocol engine."""

    seed: int = 42
    pair_id: ChannelPairId = ChannelPairId.A
    half_duplex: bool = True
    enable_bbsc_broadcast: bool = True
    enable_variable_short_messages: bool = False  # M.2092-2 Table 72 Field 12 (#37/#38)
    additional_rac_link_ids: tuple[int, ...] = ()
    initial_rac_si_units: int = VDE_SAT_DEFAULT_RAC_SI_UNITS  # 12 * 15 = 180 slots
    rac_15min_access_limit: int = VDE_SAT_RAC_15MIN_ACCESS_LIMIT  # 3 msgs / 15 min
    max_arq_retries: int = VDE_SAT_DEFAULT_MAX_RETRIES  # 3 retries (Table 72 Field 10)
    enforce_pfd_mask: bool = True  # M.2092-2 § A1-2.1, Tables 57-58
    spreading_code_id: int = VDE_SAT_DEFAULT_GOLD_CODE_ID  # 0=SS0, 1=SS1 (Table 62)
    acm_policy_name: str = "sat_threshold_hysteresis"
    scheduler_name: str = "fifo"
    rac_backoff_policy_name: str = "sat_load_adaptive_mac_si"
    per_model: PerModelType = PerModelType.SIGMOID
    ship_noise_density_dbm_hz: float = SHIP_N0_PLUS_I0_DBM_HZ
    sat_external_i0_dbw_hz: float | None = None
    max_ul_idle_subframes: int = 3  # Release UL DC if 0 UL bursts arrive for N consecutive subframes
    kinematics_step_slots: int = 38


@dataclass(slots=True)
class VdeSatLongSessionRequest:
    """Application-layer uplink long-message session request from a ship."""

    source_node_id: int
    dest_node_id: int
    payload_bytes: int
    created_global_slot: int
    priority: int = 1
    session_id: int | None = None


@dataclass(slots=True)
class VdeSatDownlinkShortRequest:
    """Application-layer satellite-originated short data message (#14 with ACK / #16 no ACK)."""

    msg_type: VdeSatMessageType  # DL_SHORT_ACK (14) or DL_SHORT_NO_ACK (16)
    dest_node_id: int
    payload_bytes: int
    created_global_slot: int
    source_node_id: int = 0
    retries_used: int = 0

    def __post_init__(self) -> None:
        if self.msg_type not in (
            VdeSatMessageType.DL_SHORT_ACK,
            VdeSatMessageType.DL_SHORT_NO_ACK,
        ):
            raise ValueError(f"Expected DL short message 14 or 16, got {self.msg_type}")
        if self.msg_type == VdeSatMessageType.DL_SHORT_ACK and self.dest_node_id == 0:
            raise ValueError("Downlink short #14 requires non-zero destination ship ID")


@dataclass(slots=True)
class _PendingUlShortAckWait:
    request: SatRacAccessRequest
    timeout_global_slot: int


@dataclass(slots=True)
class _PendingDlShort14Wait:
    request: VdeSatDownlinkShortRequest
    timeout_global_slot: int


@dataclass(slots=True)
class _PendingSatUlRequest:
    ship_node_id: int
    dest_node_id: int
    payload_bytes: int
    priority: int
    created_slot: int
    cqi: int
    session_id: int | None = None


@dataclass(slots=True)
class _QueuedDlLongSession:
    dest_node_id: int  # 0 = broadcast
    payload_bytes: int
    created_global_slot: int
    priority: int = 1
    preferred_link_id: int | None = None


@dataclass(slots=True)
class _PlannedSatTx:
    start_global_slot: int
    num_slots: int
    link_id: int
    kind: str  # "bbsc", "asc_mac", "asc_alloc12", "asc_ack13", "asc_ack34", "asc_short14", "asc_short16", "dl_dc"
    dest_node_id: int | None
    payload_meta: dict[str, Any]


@dataclass(slots=True)
class _VesselSatRuntime:
    node_id: int
    rac: VdeSatRacController
    rng: np.random.Generator
    mac: MacControlMessage
    last_dl_cqi: int = 60
    next_local_req_id: int = 1
    rac_queue: list[SatRacAccessRequest] = field(default_factory=list)
    scheduled_rac: list[ScheduledSatRacTx] = field(default_factory=list)
    pending_ul_short_ack: _PendingUlShortAckWait | None = None
    pending_ul_req20: dict[int, tuple[VdeSatLongSessionRequest, int]] = field(default_factory=dict)
    pending_ul_long_queue: list[VdeSatLongSessionRequest] = field(default_factory=list)
    active_ul_sessions: dict[int, VdeSatUplinkTxSession] = field(default_factory=dict)
    ul_dc_plan: dict[int, tuple[int, SatDataFragment, float]] = field(default_factory=dict)
    active_dl_rx_sessions: dict[int, VdeSatDownlinkRxSession] = field(default_factory=dict)
    dl_rx_sf_buffer: dict[tuple[int, int], list[tuple[SatDataFragment | None, bool, int]]] = field(
        default_factory=dict
    )
    planned_dsch_acks: dict[int, DownlinkAck29Message] = field(default_factory=dict)
    own_busy_ul_slots: set[int] = field(default_factory=set)
    own_busy_dl_slots: set[int] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class VdeSatSimulationSummary:
    """Deterministic aggregated metrics from a standalone VDE-SAT simulation run."""

    duration_frames: int
    total_slots: int
    num_vessels: int
    pair_id: str
    half_duplex: bool
    total_tx_bursts: int
    bbsc_tx_count: int
    asc_tx_count: int
    rac_tx_count: int
    ul_dc_tx_count: int
    dl_dc_tx_count: int
    dsch_tx_count: int
    ul_short_acked: int
    ul_short_failed: int
    ul_short_decoded: int
    ul_var_short_tx: int
    dl_short_14_acked: int
    dl_short_14_failed: int
    dl_short_16_decoded: int
    ul_sessions_completed: int
    ul_sessions_failed: int
    ul_payload_bytes_delivered: int
    dl_sessions_completed: int
    dl_sessions_failed: int
    dl_payload_bytes_delivered: int
    effective_ul_throughput_kbps: float
    effective_dl_throughput_kbps: float
    acm_link_changes: int
    rac_rate_limited_count: int
    pfd_clamped_tx_count: int
    total_rx_attempts: int
    total_rx_decoded: int
    total_rx_collisions: int
    total_rx_captured: int
    pdr: float
    preempted_count: int


class VdeSatProtocolEngine(ProtocolEngine):
    """ITU-R M.2092-2 Annex 5 VDE-SAT protocol engine implementing ProtocolEngine ABC."""

    def __init__(
        self,
        vessels: Sequence[VesselNode],
        satellite: LeoSatellite,
        config: VdeSatEngineConfig | None = None,
        *,
        dl_link_id_log: list[int] | None = None,
    ) -> None:
        self.config = config or VdeSatEngineConfig()
        self.satellite = satellite
        self.vessels: dict[int, VesselNode] = {v.node_id: v for v in vessels}
        self._dl_link_id_log = dl_link_id_log

        self.slotmap = VdeSatSlotmap(
            pair_id=self.config.pair_id,
            half_duplex=self.config.half_duplex,
        )
        self.ul_channel: ChannelId = self.slotmap.pair_spec.ul_channel_id
        self.dl_channel: ChannelId = self.slotmap.pair_spec.dl_channel_id

        # Instantiate pluggable ACM, Scheduler, and RAC Backoff policies (DESIGN.md § 4)
        self.acm_policy: BaseAcmPolicy = DEFAULT_PLUGIN_REGISTRY.create(
            "acm", self.config.acm_policy_name
        )
        self.scheduler: BaseResourceScheduler = DEFAULT_PLUGIN_REGISTRY.create(
            "scheduler", self.config.scheduler_name
        )
        self.rac_backoff_policy: BaseRacBackoffPolicy = DEFAULT_PLUGIN_REGISTRY.create(
            "rac_backoff", self.config.rac_backoff_policy_name
        )

        # Build initial satellite MAC #10 message
        extra_mask = 0
        if self.config.enable_variable_short_messages:
            lids = self.config.additional_rac_link_ids or (21, 22, 23, 24)
            extra_mask = MacControlMessage.encode_additional_link_ids(lids)
        self.sat_mac = MacControlMessage(
            satellite_id=satellite.sat_id,
            media_access_priority=MediaAccessPriority.ALL_ALLOWED,
            random_selection_interval_units=self.config.initial_rac_si_units,
            rac_message_access_limit=self.config.rac_15min_access_limit,
            max_arq_retries=self.config.max_arq_retries,
            additional_rac_link_ids_mask=extra_mask,
        )

        # Per-vessel runtimes with deterministic seeded RNG streams
        self._vessel_rt: dict[int, _VesselSatRuntime] = {}
        for idx, v in enumerate(vessels):
            v_rng = np.random.default_rng(self.config.seed + 5000 + idx)
            self._vessel_rt[v.node_id] = _VesselSatRuntime(
                node_id=v.node_id,
                rac=VdeSatRacController(
                    v.node_id, v_rng, max_retries=self.config.max_arq_retries
                ),
                rng=v_rng,
                mac=MacControlMessage(
                    satellite_id=self.sat_mac.satellite_id,
                    media_access_priority=self.sat_mac.media_access_priority,
                    random_selection_interval_units=self.sat_mac.random_selection_interval_units,
                    rac_message_access_limit=self.sat_mac.rac_message_access_limit,
                    max_arq_retries=self.sat_mac.max_arq_retries,
                    additional_rac_link_ids_mask=self.sat_mac.additional_rac_link_ids_mask,
                ),
            )

        # Satellite-side queues and session tables
        self._sat_next_session_id: int = 1
        self._sat_planned_tx: dict[int, list[_PlannedSatTx]] = {}
        self._sat_pending_ul_requests: list[_PendingSatUlRequest] = []
        self._sat_active_ul_rx: dict[tuple[int, int], VdeSatUplinkRxSession] = {}
        self._sat_ul_dc_assignments: dict[int, tuple[int, int]] = {}  # dc_idx -> (ship_id, sess_id)
        self._sat_ul_sf_received_any: dict[tuple[int, int], bool] = {}
        self._sat_ul_idle_subframes: dict[tuple[int, int], int] = {}
        self._sat_ul_dc_allocated_prev_sf: set[tuple[int, int]] = set()
        self._sat_ack13_rr_cursor: int = 0
        self._sat_pending_ul_short_acks: list[int] = []

        self._sat_dl_long_queue: list[_QueuedDlLongSession] = []
        self._sat_active_dl_tx: dict[int, VdeSatDownlinkTxSession] = {}  # sess_id -> tx session
        self._sat_dl_dc_assignments: dict[int, int] = {}  # dc_idx -> sess_id
        self._sat_dl_ack29_received_sf: set[tuple[int, int]] = set()  # (sess_id, global_sf)
        self._sat_dl_sent_in_sf: dict[int, int] = {}  # sess_id -> global_sf

        self._sat_dl_short_queue: list[VdeSatDownlinkShortRequest] = []
        self._sat_pending_dl_short14: dict[int, _PendingDlShort14Wait] = {}

        # Per-subframe RAC observation counters for MAC #10 dynamic SI policy
        self._sf_rac_attempts: int = 0
        self._sf_rac_collisions: int = 0
        self._last_planned_global_sf: int = -1

        # Telemetry counters
        self.total_tx_bursts: int = 0
        self.bbsc_tx_count: int = 0
        self.asc_tx_count: int = 0
        self.rac_tx_count: int = 0
        self.ul_dc_tx_count: int = 0
        self.dl_dc_tx_count: int = 0
        self.dsch_tx_count: int = 0
        self.ul_short_acked: int = 0
        self.ul_short_failed: int = 0
        self.ul_short_decoded: int = 0
        self.ul_var_short_tx: int = 0
        self.dl_short_14_acked: int = 0
        self.dl_short_14_failed: int = 0
        self.dl_short_16_decoded: int = 0
        self.ul_sessions_completed: int = 0
        self.ul_sessions_failed: int = 0
        self.ul_payload_bytes_delivered: int = 0
        self.dl_sessions_completed: int = 0
        self.dl_sessions_failed: int = 0
        self.dl_payload_bytes_delivered: int = 0
        self.acm_link_changes: int = 0
        self.pfd_clamped_tx_count: int = 0
        self.total_rx_attempts: int = 0
        self.total_rx_decoded: int = 0
        self.total_rx_collisions: int = 0
        self.total_rx_captured: int = 0
        self.preempted_count: int = 0

    @property
    def subsystem(self) -> SubsystemType:
        return SubsystemType.VDE_SAT

    # ------------------------------------------------------------------
    # Application-layer traffic injection APIs
    # ------------------------------------------------------------------
    def enqueue_uplink_short_message(
        self,
        source_node_id: int,
        msg_type: VdeSatMessageType,
        *,
        payload_bytes: int = 1,
        dest_node_id: int = 0,
        created_global_slot: int = 0,
        preferred_link_id: int | None = None,
    ) -> None:
        """Enqueue a ship-originated RAC short message (#23, #24-28, #33, #37, #38)."""
        rt = self._vessel_rt[source_node_id]
        rt.rac_queue.append(
            SatRacAccessRequest(
                msg_type=msg_type,
                source_node_id=source_node_id,
                dest_node_id=dest_node_id,
                payload_bytes=payload_bytes,
                created_global_slot=created_global_slot,
                preferred_link_id=preferred_link_id,
            )
        )

    def enqueue_uplink_long_session(self, req: VdeSatLongSessionRequest) -> None:
        """Enqueue a ship-originated uplink long data session (#20 -> #12 -> #30/#31/#32 -> #13)."""
        rt = self._vessel_rt[req.source_node_id]
        rt.pending_ul_long_queue.append(req)

    def enqueue_downlink_long_session(
        self,
        *,
        dest_node_id: int,
        payload_bytes: int,
        created_global_slot: int = 0,
        priority: int = 1,
        preferred_link_id: int | None = None,
    ) -> None:
        """Enqueue a satellite-originated downlink long session (dest_node_id==0 for broadcast)."""
        self._sat_dl_long_queue.append(
            _QueuedDlLongSession(
                dest_node_id=dest_node_id,
                payload_bytes=payload_bytes,
                created_global_slot=created_global_slot,
                priority=priority,
                preferred_link_id=preferred_link_id,
            )
        )

    def enqueue_downlink_short_message(self, req: VdeSatDownlinkShortRequest) -> None:
        """Enqueue a satellite-originated ASC short data message (#14 with ACK / #16 no ACK)."""
        self._sat_dl_short_queue.append(req)

    # ------------------------------------------------------------------
    # Elevation & link-budget helpers for satellite scheduling & ACM
    # ------------------------------------------------------------------
    def _estimate_vessel_dl_cn0(self, vessel_id: int) -> tuple[float, float]:
        """Return (elevation_deg, downlink C/(N0+I0) dB-Hz) for vessel_id."""
        v = self.vessels[vessel_id]
        elev, _, _ = leo_elevation_and_slant_range(
            v.position, self.satellite.subsatellite_point, altitude_km=self.satellite.altitude_km
        )
        if elev < self.satellite.min_elevation_deg:
            return elev, -999.0
        b = compute_sat_downlink_budget(
            elev,
            sat_tx_power_dbw=self.satellite.tx_power_dbw,
            freq_mhz=self.slotmap.pair_spec.dl_freq_mhz,
            channel_bw_khz=self.slotmap.pair_spec.dl_bw_khz,
            altitude_km=self.satellite.altitude_km,
            ship_n0_plus_i0_dbm_hz=self.config.ship_noise_density_dbm_hz,
            enforce_pfd_mask=self.config.enforce_pfd_mask,
        )
        return elev, b.c_n0_i0_db_hz

    def _estimate_vessel_ul_cn0(self, vessel_id: int, power_w: float = 10.0) -> tuple[float, float]:
        """Return (elevation_deg, uplink C/(N0+I0) dB-Hz) for vessel_id."""
        v = self.vessels[vessel_id]
        elev, _, _ = leo_elevation_and_slant_range(
            v.position, self.satellite.subsatellite_point, altitude_km=self.satellite.altitude_km
        )
        if elev < self.satellite.min_elevation_deg:
            return elev, -999.0
        b = compute_sat_uplink_budget(
            elev,
            ship_tx_power_w=power_w,
            freq_mhz=self.slotmap.pair_spec.ul_freq_mhz,
            altitude_km=self.satellite.altitude_km,
            external_i0_dbw_hz=self.config.sat_external_i0_dbw_hz,
        )
        return elev, b.c_n0_i0_db_hz

    def _alloc_sat_session_id(self) -> int:
        sid = self._sat_next_session_id
        self._sat_next_session_id = (self._sat_next_session_id % 255) + 1
        return sid

    def _schedule_sat_tx(self, item: _PlannedSatTx) -> None:
        self._sat_planned_tx.setdefault(item.start_global_slot, []).append(item)

    # ------------------------------------------------------------------
    # Subframe boundary satellite planning (BBSC, ASC, DC0..DC5)
    # ------------------------------------------------------------------
    def _plan_bbsc_for_frame(self, frame_base: int) -> None:
        bbsc_blk = self.slotmap.get_bbsc_block()
        if bbsc_blk is None or not self.config.enable_bbsc_broadcast:
            return
        for k in range(VDE_SAT_DEFAULT_BBSC_BURSTS):
            s_start = frame_base + bbsc_blk.start_slot + k * LINK_ID_SPECS[VDE_SAT_BBSC_LINK_ID].burst_slots
            if s_start + 15 > frame_base + bbsc_blk.end_slot:
                break
            self._schedule_sat_tx(
                _PlannedSatTx(
                    start_global_slot=s_start,
                    num_slots=15,
                    link_id=VDE_SAT_BBSC_LINK_ID,
                    kind="bbsc",
                    dest_node_id=None,
                    payload_meta={
                        "msg_type": int(VdeSatMessageType.SBB_1) + k,
                        "sbb_version": self.sat_mac.sbb_version,
                        "mac": self.sat_mac,
                    },
                )
            )

    def _plan_subframe_at_asc(self, ctx: SlotContext, sf_in_frame: int, global_sf: int) -> None:
        """Execute satellite control decisions at the start of each VDE-SAT subframe's ASC."""
        frame_base = ctx.frame * SLOTS_PER_FRAME

        # 1. Finalize missing #29 ACKs from previous subframe's downlink transmissions
        prev_sf = global_sf - 1
        for sid, dl_tx in list(self._sat_active_dl_tx.items()):
            if self._sat_dl_sent_in_sf.get(sid) == prev_sf:
                if (sid, prev_sf) not in self._sat_dl_ack29_received_sf and not dl_tx.is_broadcast:
                    dl_tx.on_missing_ack29(subframe_idx=prev_sf)
                    if dl_tx.state == SatSessionState.ABORTED_NO_ACK:
                        self.dl_sessions_failed += 1
                        self._sat_active_dl_tx.pop(sid, None)

        # 1b. Reclaim stale UL sessions that received 0 UL bursts across consecutive allocated subframes
        for key in list(self._sat_ul_dc_allocated_prev_sf):
            ul_rx = self._sat_active_ul_rx.get(key)
            if ul_rx is None or ul_rx.is_complete:
                self._sat_ul_idle_subframes.pop(key, None)
                continue
            if self._sat_ul_sf_received_any.get(key, False):
                self._sat_ul_idle_subframes[key] = 0
            else:
                idle_cnt = self._sat_ul_idle_subframes.get(key, 0) + 1
                if idle_cnt >= self.config.max_ul_idle_subframes:
                    self._sat_active_ul_rx.pop(key, None)
                    self._sat_ul_idle_subframes.pop(key, None)
                    self.ul_sessions_failed += 1
                else:
                    self._sat_ul_idle_subframes[key] = idle_cnt
        self._sat_ul_sf_received_any.clear()
        self._sat_ul_dc_allocated_prev_sf.clear()

        # 2. Update dynamic MAC #10 RAC selection interval based on previous subframe RAC stats
        if global_sf > 0:
            rac_blk_prev = self.slotmap.get_rac_block((sf_in_frame - 1) % self.slotmap.num_subframes)
            opp_count = max(1, rac_blk_prev.num_slots // 5)
            obs_load = min(1.0, self._sf_rac_attempts / float(opp_count))
            coll_rate = (
                self._sf_rac_collisions / float(self._sf_rac_attempts)
                if self._sf_rac_attempts > 0
                else 0.0
            )
            new_si = self.rac_backoff_policy.compute_selection_interval(
                self.sat_mac.selection_interval_slots, obs_load, coll_rate
            )
            new_units = max(1, min(255, int(round(new_si / VDE_SAT_RAC_SI_STEP_SLOTS))))
            self.sat_mac.random_selection_interval_units = new_units
        self._sf_rac_attempts = 0
        self._sf_rac_collisions = 0

        # 3. Assemble ASC burst queue with strict 6-burst budget protection (M.2092-2 Figs. 52-53)
        #    Reserve Burst 0 for MAC #10, guarantee #12 allocations and #34 short ACKs are never starved.
        asc_blk = self.slotmap.get_asc_block(sf_in_frame)
        asc_start_g = frame_base + (asc_blk.start_slot if asc_blk is not None else (90 if sf_in_frame == 0 else sf_in_frame * 720 + 90))
        max_asc_bursts = VDE_SAT_DEFAULT_ASC_BURSTS
        mac_burst = ("asc_mac", None, {"msg_type": int(VdeSatMessageType.MAC), "mac": self.sat_mac})
        completed_ack13_bursts: list[tuple[str, int | None, dict[str, Any]]] = []
        continuing_ack13_bursts: list[tuple[str, int | None, dict[str, Any]]] = []

        # 4. Allocate DCs for this subframe: Downlink from DC0 upward, Uplink from DC5 downward
        used_dcs: set[int] = set()
        new_alloc_entries: list[SatResourceAllocationEntry] = []
        self._sat_dl_dc_assignments.clear()
        self._sat_ul_dc_assignments.clear()

        # 4a. Generate #13 Uplink ACKs for completed uplink sessions first (immediately frees DCs)
        continuing_ul_keys: list[tuple[int, int]] = []
        for key, ul_rx in list(self._sat_active_ul_rx.items()):
            ship_id, sess_id = key
            if ul_rx.is_complete:
                ack13 = ul_rx.build_uplink_ack13(
                    resource_reallocation=0,
                    acm_control=SatAcmControl.MAINTAIN,
                    power_control=SatPowerControl.DEFAULT,
                )
                completed_ack13_bursts.append(
                    ("asc_ack13", ship_id, {"msg_type": int(VdeSatMessageType.UL_ACK), "ack13": ack13})
                )
                self.ul_sessions_completed += 1
                self.ul_payload_bytes_delivered += ul_rx.received_payload_bytes
                self._sat_active_ul_rx.pop(key, None)
                self._sat_ul_idle_subframes.pop(key, None)
            else:
                continuing_ul_keys.append(key)

        # 4b. Activate queued downlink long sessions (up to available DL DCs)
        ready_dl_q = [q for q in self._sat_dl_long_queue if q.created_global_slot <= ctx.global_slot]
        for q_item in ready_dl_q:
            # Prefer 90-slot DCs (1..4) for long downlink sessions, else 30-slot DC0/5
            avail_dl_dcs = [
                dc for dc in (1, 2, 3, 4, 0, 5)
                if dc not in used_dcs
                and all(s.dc_index != dc for s in self._sat_active_dl_tx.values())
            ]
            if not avail_dl_dcs:
                break
            dc_idx = avail_dl_dcs[0]
            dc_blk = self.slotmap.get_dc_block(sf_in_frame, dc_idx)
            allowed_dl = get_allowed_dl_link_ids(self.config.pair_id, dc_blk.num_slots)
            if q_item.preferred_link_id is not None and q_item.preferred_link_id in allowed_dl:
                dl_lid = q_item.preferred_link_id
            elif q_item.dest_node_id == 0:
                dl_lid = allowed_dl[0]  # Broadcast uses most robust Link ID for full footprint
            else:
                _, cn0 = self._estimate_vessel_dl_cn0(q_item.dest_node_id)
                dl_lid = select_best_sat_link_id_for_cn0(cn0, allowed_dl)

            sid = self._alloc_sat_session_id()
            dl_sess = VdeSatDownlinkTxSession(
                session_id=sid,
                source_node_id=self.satellite.node_id,
                dest_node_id=q_item.dest_node_id,
                satellite_id=self.satellite.sat_id,
                payload_bytes=q_item.payload_bytes,
                link_id=dl_lid,
                dc_index=dc_idx,
                created_global_slot=q_item.created_global_slot,
                max_retries=self.config.max_arq_retries,
            )
            self._sat_active_dl_tx[sid] = dl_sess
            self._sat_dl_long_queue.remove(q_item)

        # 4c. Plan bursts for active downlink sessions (adapting Link ID to live elevation/CQI!)
        for sid, dl_tx in list(self._sat_active_dl_tx.items()):
            if dl_tx.is_finished:
                self._sat_active_dl_tx.pop(sid, None)
                continue
            dc_idx = dl_tx.dc_index
            if dc_idx in used_dcs:
                # Re-assign another free DL DC if available
                free_dcs = [d for d in self.slotmap.dc_allocation_order("downlink") if d not in used_dcs]
                if not free_dcs:
                    continue
                dc_idx = free_dcs[0]
                dl_tx.dc_index = dc_idx

            dc_blk = self.slotmap.get_dc_block(sf_in_frame, dc_idx)
            allowed_dl = get_allowed_dl_link_ids(self.config.pair_id, dc_blk.num_slots)
            # Live elevation/CQI ACM check for addressed downlink sessions
            if not dl_tx.is_broadcast and len(allowed_dl) > 1:
                elev, est_cn0 = self._estimate_vessel_dl_cn0(dl_tx.dest_node_id)
                if elev >= self.satellite.min_elevation_deg:
                    target_lid = select_best_sat_link_id_for_cn0(est_cn0, allowed_dl, margin_db=1.0)
                    if target_lid != dl_tx.link_id:
                        dl_tx.adapt_link_id(target_lid)
                        self.acm_link_changes += 1

            bursts = dl_tx.plan_subframe_bursts(subframe_idx=global_sf, dc_slots=dc_blk.num_slots)
            if not bursts:
                continue

            used_dcs.add(dc_idx)
            self._sat_dl_dc_assignments[dc_idx] = sid
            self._sat_dl_sent_in_sf[sid] = global_sf
            if self._dl_link_id_log is not None:
                self._dl_link_id_log.append(dl_tx.link_id)

            new_alloc_entries.append(
                SatResourceAllocationEntry(
                    ship_node_id=dl_tx.dest_node_id,
                    dc_index=dc_idx,
                    link_id=dl_tx.link_id,
                    session_id=sid,
                )
            )
            burst_slots = LINK_ID_SPECS[dl_tx.link_id].burst_slots
            for b_idx, frag in enumerate(bursts):
                s_start = frame_base + dc_blk.start_slot + b_idx * burst_slots
                self._schedule_sat_tx(
                    _PlannedSatTx(
                        start_global_slot=s_start,
                        num_slots=burst_slots,
                        link_id=dl_tx.link_id,
                        kind="dl_dc",
                        dest_node_id=None if dl_tx.is_broadcast else dl_tx.dest_node_id,
                        payload_meta={
                            "msg_type": int(frag.msg_type),
                            "fragment": frag,
                            "dc_index": dc_idx,
                            "global_sf": global_sf,
                            "sf_burst_idx": b_idx,
                            "sf_total_bursts": len(bursts),
                        },
                    )
                )

            if dl_tx.is_broadcast and dl_tx.state == SatSessionState.COMPLETED:
                self.dl_sessions_completed += 1
                self.dl_payload_bytes_delivered += dl_tx.payload_bytes
                self._sat_active_dl_tx.pop(sid, None)

        # 4d. Allocate remaining DCs (from DC5 downward) to continuing & new Uplink sessions
        #     Rotate continuing UL sessions via round-robin cursor so no session is starved
        free_ul_dcs = [d for d in self.slotmap.dc_allocation_order("uplink") if d not in used_dcs]
        if continuing_ul_keys:
            rot = self._sat_ack13_rr_cursor % len(continuing_ul_keys)
            continuing_ul_keys = continuing_ul_keys[rot:] + continuing_ul_keys[:rot]
            self._sat_ack13_rr_cursor += 1

        # Continuing uplink sessions get priority + #13 ACK with resource_reallocation
        for key in continuing_ul_keys:
            ship_id, sess_id = key
            ul_rx = self._sat_active_ul_rx[key]
            if not free_ul_dcs:
                ack13 = ul_rx.build_uplink_ack13(
                    resource_reallocation=0,
                    acm_control=SatAcmControl.MAINTAIN,
                    power_control=SatPowerControl.DEFAULT,
                )
                continuing_ack13_bursts.append(
                    ("asc_ack13", ship_id, {"msg_type": int(VdeSatMessageType.UL_ACK), "ack13": ack13})
                )
                continue

            dc_idx = free_ul_dcs.pop(0)
            used_dcs.add(dc_idx)
            self._sat_ul_dc_assignments[dc_idx] = key
            self._sat_ul_dc_allocated_prev_sf.add(key)

            # Evaluate UL ACM & power control via plugin policy
            next_lid = self.acm_policy.select_link_id(
                ul_rx.link_id,
                ul_rx._last_avg_cqi,
                VDE_SAT_UL_DC_LINK_IDS,
                all_acked=True,
            )
            acm_cmd = SatAcmControl.MAINTAIN
            if next_lid > ul_rx.link_id:
                acm_cmd = SatAcmControl.HIGHER_LINK_ID
                self.acm_link_changes += 1
            elif next_lid < ul_rx.link_id:
                acm_cmd = SatAcmControl.LOWER_LINK_ID
                self.acm_link_changes += 1

            est_cn0 = sinr_to_c_n0_i0(
                cqi_to_sinr_db(ul_rx._last_avg_cqi), LINK_ID_SPECS[ul_rx.link_id].symbol_rate_ksps
            )
            pwr_cmd = select_uplink_power_control(est_cn0, ul_rx.link_id)
            ack13 = ul_rx.build_uplink_ack13(
                resource_reallocation=1,
                acm_control=acm_cmd,
                power_control=pwr_cmd,
            )
            continuing_ack13_bursts.append(
                ("asc_ack13", ship_id, {"msg_type": int(VdeSatMessageType.UL_ACK), "ack13": ack13})
            )
            new_alloc_entries.append(
                SatResourceAllocationEntry(
                    ship_node_id=ship_id,
                    dc_index=dc_idx,
                    link_id=ul_rx.link_id,
                    session_id=sess_id,
                    uplink_cqi=ack13.uplink_cqi,
                )
            )

        # New uplink #20 requests scheduled via BaseResourceScheduler
        if free_ul_dcs and self._sat_pending_ul_requests:
            req_dicts = [
                {
                    "idx": i,
                    "ship_node_id": r.ship_node_id,
                    "payload_bytes": r.payload_bytes,
                    "priority": r.priority,
                    "created_slot": r.created_slot,
                }
                for i, r in enumerate(self._sat_pending_ul_requests)
            ]
            chosen_dicts = self.scheduler.select_requests(req_dicts, len(free_ul_dcs))
            chosen_indices = sorted((int(d["idx"]) for d in chosen_dicts), reverse=True)
            chosen_reqs: list[_PendingSatUlRequest] = []
            for idx in chosen_indices:
                chosen_reqs.append(self._sat_pending_ul_requests.pop(idx))
            chosen_reqs.reverse()

            for req_u in chosen_reqs:
                if not free_ul_dcs:
                    break
                dc_idx = free_ul_dcs.pop(0)
                used_dcs.add(dc_idx)
                _, ul_cn0 = self._estimate_vessel_ul_cn0(req_u.ship_node_id)
                ul_lid = select_best_sat_link_id_for_cn0(ul_cn0, VDE_SAT_UL_DC_LINK_IDS)
                sid = req_u.session_id if req_u.session_id is not None else self._alloc_sat_session_id()
                key = (req_u.ship_node_id, sid)
                self._sat_active_ul_rx[key] = VdeSatUplinkRxSession(
                    session_id=sid,
                    source_node_id=req_u.ship_node_id,
                    dest_node_id=req_u.dest_node_id,
                    satellite_id=self.satellite.sat_id,
                    link_id=ul_lid,
                    max_retries=self.config.max_arq_retries,
                )
                self._sat_ul_idle_subframes[key] = 0
                self._sat_ul_dc_assignments[dc_idx] = key
                self._sat_ul_dc_allocated_prev_sf.add(key)
                new_alloc_entries.append(
                    SatResourceAllocationEntry(
                        ship_node_id=req_u.ship_node_id,
                        dc_index=dc_idx,
                        link_id=ul_lid,
                        session_id=sid,
                        uplink_cqi=req_u.cqi,
                    )
                )

        # Pack Resource Allocations #12 (up to 4 entries per burst, Table 76)
        alloc12_bursts: list[tuple[str, int | None, dict[str, Any]]] = []
        for i in range(0, len(new_alloc_entries), VDE_SAT_MAX_ALLOCS_PER_MSG12):
            chunk = new_alloc_entries[i : i + VDE_SAT_MAX_ALLOCS_PER_MSG12]
            alloc12_bursts.append(
                (
                    "asc_alloc12",
                    None,
                    {
                        "msg_type": int(VdeSatMessageType.RESOURCE_ALLOC),
                        "entries": chunk,
                        "sf_in_frame": sf_in_frame,
                        "global_sf": global_sf,
                    },
                )
            )

        # Budget-aware ASC assembly (6 bursts max):
        # 1) Burst 0: MAC #10 (mandatory)
        # 2) #12 Resource Allocations (at most 2 bursts -> covers all 6 DCs)
        # 3) Reserve >= 1 burst for #34 UL Short ACKs whenever pending
        # 4) Completed #13 ACKs, then Continuing #13 ACKs (round-robin bounded)
        # 5) Additional #34 UL Short ACKs if room remains (never drop unsent ACKs!)
        # 6) Queued #14/#16 DL short messages in leftover slots
        asc_bursts_payloads: list[tuple[str, int | None, dict[str, Any]]] = [mac_burst]
        asc_bursts_payloads.extend(alloc12_bursts[:2])

        reserve_for_ack34 = 1 if self._sat_pending_ul_short_acks else 0
        ack13_budget = max(0, max_asc_bursts - len(asc_bursts_payloads) - reserve_for_ack34)
        all_ack13 = completed_ack13_bursts + continuing_ack13_bursts
        asc_bursts_payloads.extend(all_ack13[:ack13_budget])

        # Pack Uplink Short ACKs #34 (up to 6 ships per burst, Table 83) ONLY while ASC slots remain
        while self._sat_pending_ul_short_acks and len(asc_bursts_payloads) < max_asc_bursts:
            ships_batch = self._sat_pending_ul_short_acks[:VDE_SAT_MAX_ACKS_PER_MSG34]
            del self._sat_pending_ul_short_acks[:VDE_SAT_MAX_ACKS_PER_MSG34]
            asc_bursts_payloads.append(
                (
                    "asc_ack34",
                    None,
                    {"msg_type": int(VdeSatMessageType.UL_SHORT_ACK_RESP), "acked_ships": ships_batch},
                )
            )

        # Check pending #14 downlink short timeouts and schedule queued #14/#16 on remaining ASC slots
        for ship_id, wait14 in list(self._sat_pending_dl_short14.items()):
            if ctx.global_slot >= wait14.timeout_global_slot:
                self._sat_pending_dl_short14.pop(ship_id)
                if wait14.request.retries_used < self.config.max_arq_retries:
                    wait14.request.retries_used += 1
                    self._sat_dl_short_queue.insert(0, wait14.request)
                else:
                    self.dl_short_14_failed += 1

        for req_s in list(self._sat_dl_short_queue):
            if len(asc_bursts_payloads) >= max_asc_bursts:
                break
            if req_s.created_global_slot > ctx.global_slot:
                continue
            if req_s.msg_type == VdeSatMessageType.DL_SHORT_ACK:
                if req_s.dest_node_id in self._sat_pending_dl_short14:
                    continue  # § A5-3.2: wait for #36 ACK or timeout before next #14
                self._sat_dl_short_queue.remove(req_s)
                rac_blk = self.slotmap.get_rac_block(sf_in_frame)
                self._sat_pending_dl_short14[req_s.dest_node_id] = _PendingDlShort14Wait(
                    request=req_s,
                    timeout_global_slot=frame_base + rac_blk.end_slot + 10,
                )
                asc_bursts_payloads.append(
                    (
                        "asc_short14",
                        req_s.dest_node_id,
                        {
                            "msg_type": int(VdeSatMessageType.DL_SHORT_ACK),
                            "dest_node_id": req_s.dest_node_id,
                            "payload_bytes": req_s.payload_bytes,
                        },
                    )
                )
            else:
                self._sat_dl_short_queue.remove(req_s)
                asc_bursts_payloads.append(
                    (
                        "asc_short16",
                        req_s.dest_node_id,
                        {
                            "msg_type": int(VdeSatMessageType.DL_SHORT_NO_ACK),
                            "dest_node_id": req_s.dest_node_id,
                            "payload_bytes": req_s.payload_bytes,
                        },
                    )
                )

        # Schedule up to 6 ASC 15-slot Link ID 32 bursts starting at asc_start_g
        for k, (kind, dest, meta) in enumerate(asc_bursts_payloads[:max_asc_bursts]):
            self._schedule_sat_tx(
                _PlannedSatTx(
                    start_global_slot=asc_start_g + k * 15,
                    num_slots=15,
                    link_id=VDE_SAT_ASC_LINK_ID,
                    kind=kind,
                    dest_node_id=dest,
                    payload_meta=meta,
                )
            )

    # ------------------------------------------------------------------
    # ProtocolEngine ABC implementation
    # ------------------------------------------------------------------
    def _ais_busy_checker(self, node_id: int, ctx: SlotContext) -> Callable[[int], bool] | None:
        """Build an AIS-busy slot checker from ctx.shared_ledger when in coupled mode (§ A5-3.14)."""
        ledger = ctx.shared_ledger
        if ledger is None:
            return None

        def _is_busy(gs: int) -> bool:
            s_in_frame = gs % SLOTS_PER_FRAME
            for ch in (ChannelId.AIS1, ChannelId.AIS2):
                st = ledger.get_state(node_id, ch, s_in_frame)
                if st in (SlotState.INTERNAL_TX, SlotState.UNAVAILABLE):
                    return True
            return False

        return _is_busy

    def on_slot_start(self, ctx: SlotContext) -> list[TxProposal]:
        proposals: list[TxProposal] = []
        slot_in_frame = ctx.slot
        global_sf, _, sf_in_frame = self.slotmap.global_slot_to_global_subframe(ctx.global_slot)

        # 1. Satellite frame start -> schedule BBSC (#1..#6)
        if slot_in_frame == 0:
            self._plan_bbsc_for_frame(ctx.frame * SLOTS_PER_FRAME)
            for rt in self._vessel_rt.values():
                rt.own_busy_ul_slots.clear()
                rt.own_busy_dl_slots.clear()

        # 2. Subframe ASC start -> plan MAC #10, #13, #12, #34, #14/#16, and DC bursts
        asc_trigger_slots = (90, 810, 1530)
        if slot_in_frame in asc_trigger_slots and global_sf != self._last_planned_global_sf:
            self._last_planned_global_sf = global_sf
            self._plan_subframe_at_asc(ctx, sf_in_frame, global_sf)

        # 3. Emit satellite scheduled downlink proposals at this global slot
        sat_items = self._sat_planned_tx.pop(ctx.global_slot, [])
        for item in sat_items:
            tx_w = 10.0 ** (self.satellite.tx_power_dbw / 10.0)
            proposals.append(
                TxProposal(
                    node_id=self.satellite.node_id,
                    subsystem=SubsystemType.VDE_SAT,
                    channel=self.dl_channel,
                    start_global_slot=ctx.global_slot,
                    num_slots=item.num_slots,
                    power_w=tx_w,
                    priority=TxPriority.VDE_SAT,
                    link_id=item.link_id,
                    is_uplink=False,
                    dest_node_id=item.dest_node_id,
                    spreading_code_id=(
                        self.config.spreading_code_id
                        if LINK_ID_SPECS[item.link_id].spreading_factor is not None
                        else None
                    ),
                    payload_meta={"kind": item.kind, **item.payload_meta},
                )
            )

        # 4. Per-vessel uplink scheduling & transmission proposals
        ais_checker_cache: dict[int, Callable[[int], bool] | None] = {}
        for vessel_id, rt in self._vessel_rt.items():
            # 4a. Check short-message / #20 ACK timeouts for retries (§ A5-3.14)
            if rt.pending_ul_short_ack is not None:
                if ctx.global_slot >= rt.pending_ul_short_ack.timeout_global_slot:
                    req_s = rt.pending_ul_short_ack.request
                    rt.pending_ul_short_ack = None
                    if rt.rac.can_retry(req_s):
                        req_s.retries_used += 1
                        rt.rac_queue.insert(0, req_s)
                    else:
                        self.ul_short_failed += 1

            for req_key, (long_req, to_slot) in list(rt.pending_ul_req20.items()):
                if ctx.global_slot >= to_slot:
                    rt.pending_ul_req20.pop(req_key)
                    # Re-queue #20 resource request up to 3 retries
                    rt.pending_ul_long_queue.insert(0, long_req)

            # 4b. Convert ready uplink long session requests into #20 RAC requests
            if rt.pending_ul_long_queue and not rt.pending_ul_req20:
                for lreq in list(rt.pending_ul_long_queue):
                    if lreq.created_global_slot <= ctx.global_slot:
                        rt.pending_ul_long_queue.remove(lreq)
                        local_id = rt.next_local_req_id
                        rt.next_local_req_id += 1
                        rt.rac_queue.append(
                            SatRacAccessRequest(
                                msg_type=VdeSatMessageType.RESOURCE_REQUEST,
                                source_node_id=vessel_id,
                                dest_node_id=lreq.dest_node_id,
                                payload_bytes=lreq.payload_bytes,
                                created_global_slot=ctx.global_slot,
                                priority=lreq.priority,
                                meta={"long_req": lreq, "local_req_id": local_id},
                            )
                        )
                        break

            # 4c. Schedule queued RAC requests onto candidate RAC slots
            if rt.rac_queue:
                if vessel_id not in ais_checker_cache:
                    ais_checker_cache[vessel_id] = self._ais_busy_checker(vessel_id, ctx)
                for req in list(rt.rac_queue):
                    if req.created_global_slot > ctx.global_slot:
                        continue
                    # § A5-3.2: Only one unacknowledged short data message in flight at a time
                    if (
                        req.msg_type in (VdeSatMessageType.UL_SHORT_ACK, VdeSatMessageType.VAR_UL_SHORT_ACK)
                        and rt.pending_ul_short_ack is not None
                    ):
                        continue
                    # Skip redundant polling while quota is still exhausted for an already-counted request
                    if (
                        req.rate_limited_counted
                        and req.msg_type != VdeSatMessageType.DL_SHORT_ACK_RESP
                        and rt.rac.remaining_quota(ctx.global_slot, rt.mac) <= 0
                    ):
                        continue
                    sched = rt.rac.schedule_access(
                        req,
                        current_global_slot=ctx.global_slot,
                        slotmap=self.slotmap,
                        mac=rt.mac,
                        ais_busy_checker=ais_checker_cache[vessel_id],
                    )
                    if sched is not None:
                        rt.rac_queue.remove(req)
                        rt.scheduled_rac.append(sched)
                        for s in range(sched.tx_global_slot, sched.tx_global_slot + sched.num_slots):
                            rt.own_busy_ul_slots.add(s % SLOTS_PER_FRAME)
                    else:
                        # Remove permanently unsupported requests (e.g., #37 when disabled)
                        if rt.rac.select_link_id_for_request(req, rt.mac) is None:
                            rt.rac_queue.remove(req)
                            self.ul_short_failed += 1

            # 4d. Emit scheduled RAC bursts starting at ctx.global_slot
            for sched in list(rt.scheduled_rac):
                if sched.tx_global_slot == ctx.global_slot:
                    rt.scheduled_rac.remove(sched)
                    tx_w = LINK_ID_SPECS[sched.link_id].tx_power_w or 12.5
                    proposals.append(
                        TxProposal(
                            node_id=vessel_id,
                            subsystem=SubsystemType.VDE_SAT,
                            channel=self.ul_channel,
                            start_global_slot=ctx.global_slot,
                            num_slots=sched.num_slots,
                            power_w=tx_w,
                            priority=TxPriority.VDE_SAT,
                            link_id=sched.link_id,
                            is_uplink=True,
                            dest_node_id=self.satellite.node_id,
                            payload_bits=sched.request.payload_bytes * 8,
                            payload_meta={
                                "kind": "rac",
                                "request": sched.request,
                                "msg_type": int(sched.request.msg_type),
                                "cqi": rt.last_dl_cqi,
                            },
                        )
                    )

            # 4e. Emit scheduled Uplink DC data fragments (#30/#31/#32)
            ul_dc_item = rt.ul_dc_plan.pop(ctx.global_slot, None)
            if ul_dc_item is not None:
                dc_idx, frag, tx_w = ul_dc_item
                spec = LINK_ID_SPECS[frag.link_id]
                proposals.append(
                    TxProposal(
                        node_id=vessel_id,
                        subsystem=SubsystemType.VDE_SAT,
                        channel=self.ul_channel,
                        start_global_slot=ctx.global_slot,
                        num_slots=spec.burst_slots,
                        power_w=tx_w,
                        priority=TxPriority.VDE_SAT,
                        link_id=frag.link_id,
                        is_uplink=True,
                        dest_node_id=self.satellite.node_id,
                        payload_bits=frag.num_bytes * 8,
                        payload_meta={
                            "kind": "ul_dc",
                            "msg_type": int(frag.msg_type),
                            "fragment": frag,
                            "dc_index": dc_idx,
                        },
                    )
                )

            # 4f. Emit scheduled 5-slot DSCH #29 Downlink ACK bursts (Link ID 20)
            dsch_ack = rt.planned_dsch_acks.pop(ctx.global_slot, None)
            if dsch_ack is not None:
                proposals.append(
                    TxProposal(
                        node_id=vessel_id,
                        subsystem=SubsystemType.VDE_SAT,
                        channel=self.ul_channel,
                        start_global_slot=ctx.global_slot,
                        num_slots=LINK_ID_SPECS[VDE_SAT_DSCH_LINK_ID].burst_slots,
                        power_w=LINK_ID_SPECS[VDE_SAT_DSCH_LINK_ID].tx_power_w or 12.5,
                        priority=TxPriority.VDE_SAT,
                        link_id=VDE_SAT_DSCH_LINK_ID,
                        is_uplink=True,
                        dest_node_id=self.satellite.node_id,
                        payload_meta={
                            "kind": "dsch_ack29",
                            "msg_type": int(VdeSatMessageType.DL_ACK),
                            "ack29": dsch_ack,
                        },
                    )
                )

        return proposals

    def on_tx_granted(self, proposal: TxProposal, ctx: SlotContext) -> None:
        self.total_tx_bursts += 1
        kind = str(proposal.payload_meta.get("kind", ""))
        if kind == "bbsc":
            self.bbsc_tx_count += 1
        elif kind.startswith("asc"):
            self.asc_tx_count += 1
        elif kind == "dl_dc":
            self.dl_dc_tx_count += 1
        elif kind == "ul_dc":
            self.ul_dc_tx_count += 1
        elif kind == "dsch_ack29":
            self.dsch_tx_count += 1
        elif kind == "rac":
            self.rac_tx_count += 1
            self._sf_rac_attempts += 1
            req = proposal.payload_meta.get("request")
            if isinstance(req, SatRacAccessRequest):
                rt = self._vessel_rt.get(proposal.node_id)
                if rt is not None:
                    if req.msg_type != VdeSatMessageType.DL_SHORT_ACK_RESP:
                        rt.rac.record_transmission(ctx.global_slot)
                    if req.msg_type in (
                        VdeSatMessageType.VAR_UL_SHORT_ACK,
                        VdeSatMessageType.VAR_UL_SHORT_NO_ACK,
                    ):
                        self.ul_var_short_tx += 1
                    if req.msg_type in (
                        VdeSatMessageType.UL_SHORT_ACK,
                        VdeSatMessageType.VAR_UL_SHORT_ACK,
                    ):
                        rt.pending_ul_short_ack = _PendingUlShortAckWait(
                            request=req,
                            timeout_global_slot=ctx.global_slot + VDE_SAT_RAC_ACK_TIMEOUT_SLOTS,
                        )
                    elif req.msg_type == VdeSatMessageType.RESOURCE_REQUEST:
                        lreq = req.meta.get("long_req")
                        local_id = req.meta.get("local_req_id")
                        if isinstance(lreq, VdeSatLongSessionRequest) and isinstance(local_id, int):
                            rt.pending_ul_req20[local_id] = (
                                lreq,
                                ctx.global_slot + VDE_SAT_RAC_ACK_TIMEOUT_SLOTS,
                            )

    def on_tx_preempted(
        self, proposal: TxProposal, reason: PreemptReason, ctx: SlotContext
    ) -> None:
        _ = reason
        self.preempted_count += 1
        kind = str(proposal.payload_meta.get("kind", ""))
        if kind == "rac":
            req = proposal.payload_meta.get("request")
            rt = self._vessel_rt.get(proposal.node_id)
            if isinstance(req, SatRacAccessRequest) and rt is not None:
                # § A5-3.14: Retry preempted RAC burst up to 3 times
                if rt.rac.can_retry(req):
                    req.retries_used += 1
                    req.created_global_slot = ctx.global_slot + 1
                    rt.rac_queue.insert(0, req)
                else:
                    self.ul_short_failed += 1

    def on_rx_burst(self, rx_event: RxBurstEvent, ctx: SlotContext) -> None:
        self.total_rx_attempts += 1
        if rx_event.collision:
            self.total_rx_collisions += 1
        if rx_event.captured:
            self.total_rx_captured += 1

        kind = str(rx_event.payload_meta.get("kind", ""))
        if not rx_event.decoded_ok:
            if kind == "rac" and rx_event.collision:
                self._sf_rac_collisions += 1
            elif kind == "ul_dc" and rx_event.rx_node_id == self.satellite.node_id:
                # Record failed burst (bit = 1) in satellite 200-bit UL ACK shift register!
                frag = rx_event.payload_meta.get("fragment")
                if isinstance(frag, SatDataFragment):
                    key = (frag.source_node_id, frag.session_id)
                    ul_rx = self._sat_active_ul_rx.get(key)
                    if ul_rx is not None:
                        self._sat_ul_sf_received_any[key] = True
                        ul_rx.record_burst_reception(None, decoded_ok=False, cqi=rx_event.cqi)
            elif kind == "dl_dc" and rx_event.rx_node_id in self._vessel_rt:
                frag = rx_event.payload_meta.get("fragment")
                if isinstance(frag, SatDataFragment) and frag.dest_node_id == rx_event.rx_node_id:
                    self._record_vessel_dl_dc_reception(rx_event.rx_node_id, rx_event, frag, False)
            return

        self.total_rx_decoded += 1

        # Route decoded bursts by receiver (satellite vs vessel)
        if rx_event.rx_node_id == self.satellite.node_id:
            self._handle_satellite_rx(rx_event, ctx)
        elif rx_event.rx_node_id in self._vessel_rt:
            self._handle_vessel_rx(rx_event, ctx)

    def _handle_satellite_rx(self, rx_event: RxBurstEvent, ctx: SlotContext) -> None:
        kind = str(rx_event.payload_meta.get("kind", ""))
        if kind == "rac":
            req = rx_event.payload_meta.get("request")
            if not isinstance(req, SatRacAccessRequest):
                return
            if req.msg_type == VdeSatMessageType.RESOURCE_REQUEST:
                self._sat_pending_ul_requests.append(
                    _PendingSatUlRequest(
                        ship_node_id=req.source_node_id,
                        dest_node_id=req.dest_node_id,
                        payload_bytes=req.payload_bytes,
                        priority=req.priority,
                        created_slot=ctx.global_slot,
                        cqi=rx_event.cqi,
                    )
                )
            elif req.msg_type == VdeSatMessageType.DL_SHORT_ACK_RESP:
                if req.source_node_id in self._sat_pending_dl_short14:
                    self._sat_pending_dl_short14.pop(req.source_node_id, None)
                    self.dl_short_14_acked += 1
            elif req.is_short_data:
                self.ul_short_decoded += 1
                if req.msg_type in (
                    VdeSatMessageType.UL_SHORT_ACK,
                    VdeSatMessageType.VAR_UL_SHORT_ACK,
                ):
                    self._sat_pending_ul_short_acks.append(req.source_node_id)

        elif kind == "ul_dc":
            frag = rx_event.payload_meta.get("fragment")
            if isinstance(frag, SatDataFragment):
                key = (frag.source_node_id, frag.session_id)
                ul_rx = self._sat_active_ul_rx.get(key)
                if ul_rx is not None:
                    self._sat_ul_sf_received_any[key] = True
                    ul_rx.record_burst_reception(frag, decoded_ok=True, cqi=rx_event.cqi)

        elif kind == "dsch_ack29":
            ack29 = rx_event.payload_meta.get("ack29")
            if isinstance(ack29, DownlinkAck29Message):
                sess_id = self._sat_dl_dc_assignments.get(ack29.dc_index)
                if sess_id is None:
                    return
                dl_tx = self._sat_active_dl_tx.get(sess_id)
                if dl_tx is None or dl_tx.dest_node_id != ack29.ship_node_id:
                    return
                self._sat_dl_ack29_received_sf.add((sess_id, ack29.latest_subframe_idx))
                # Evaluate downlink ACM via pluggable BaseAcmPolicy
                _, _, sf_in_frame = self.slotmap.global_slot_to_global_subframe(ctx.global_slot)
                dc_blk = self.slotmap.get_dc_block(sf_in_frame, dl_tx.dc_index)
                allowed_dl = get_allowed_dl_link_ids(self.config.pair_id, dc_blk.num_slots)
                next_dl_lid = self.acm_policy.select_link_id(
                    dl_tx.link_id,
                    ack29.downlink_cqi,
                    allowed_dl,
                    all_acked=(ack29.ack_nack_mask_2 == 0),
                )
                prev_lid = dl_tx.link_id
                dl_tx.on_downlink_ack29(ack29, new_link_id=next_dl_lid)
                if dl_tx.link_id != prev_lid:
                    self.acm_link_changes += 1
                if dl_tx.state == SatSessionState.COMPLETED:
                    self.dl_sessions_completed += 1
                    self.dl_payload_bytes_delivered += dl_tx.payload_bytes
                    self._sat_active_dl_tx.pop(sess_id, None)
                elif dl_tx.is_finished:
                    self.dl_sessions_failed += 1
                    self._sat_active_dl_tx.pop(sess_id, None)

    def _record_vessel_dl_dc_reception(
        self,
        vessel_id: int,
        rx_event: RxBurstEvent,
        frag: SatDataFragment,
        decoded_ok: bool,
    ) -> None:
        rt = self._vessel_rt[vessel_id]
        dc_idx = int(rx_event.payload_meta.get("dc_index", 0))
        global_sf = int(rx_event.payload_meta.get("global_sf", 0))
        sf_total = int(rx_event.payload_meta.get("sf_total_bursts", 1))
        rx_sess = rt.active_dl_rx_sessions.get(frag.session_id)
        if rx_sess is None:
            rx_sess = VdeSatDownlinkRxSession(
                session_id=frag.session_id,
                source_node_id=frag.source_node_id,
                dest_node_id=vessel_id,
                satellite_id=frag.satellite_id,
                dc_index=dc_idx,
            )
            rt.active_dl_rx_sessions[frag.session_id] = rx_sess

        buf = rt.dl_rx_sf_buffer.setdefault((frag.session_id, global_sf), [])
        buf.append((frag if decoded_ok else None, decoded_ok, rx_event.cqi))
        if len(buf) >= sf_total:
            avg_cqi = int(round(sum(x[2] for x in buf) / len(buf)))
            rx_sess.record_subframe_receptions(
                subframe_idx=global_sf,
                received=[(x[0], x[1]) for x in buf],
                avg_cqi=avg_cqi,
            )
            ack29 = rx_sess.build_downlink_ack29(subframe_idx=global_sf)
            # Schedule #29 on the exact bound 5-slot DSCH subchannel in this subframe!
            frame_idx = global_sf // self.slotmap.num_subframes
            sf_in_frame = global_sf % self.slotmap.num_subframes
            dsch_sub = self.slotmap.get_dsch_subchannel(sf_in_frame, dc_idx)
            dsch_start_g = frame_idx * SLOTS_PER_FRAME + dsch_sub.start_slot
            rt.planned_dsch_acks[dsch_start_g] = ack29
            for s in range(dsch_start_g, dsch_start_g + dsch_sub.num_slots):
                rt.own_busy_ul_slots.add(s % SLOTS_PER_FRAME)
            rt.dl_rx_sf_buffer.pop((frag.session_id, global_sf), None)

    def _handle_vessel_rx(self, rx_event: RxBurstEvent, ctx: SlotContext) -> None:
        rt = self._vessel_rt[rx_event.rx_node_id]
        rt.last_dl_cqi = rx_event.cqi
        kind = str(rx_event.payload_meta.get("kind", ""))

        if kind in ("bbsc", "asc_mac"):
            mac = rx_event.payload_meta.get("mac")
            if isinstance(mac, MacControlMessage):
                rt.mac = MacControlMessage(
                    satellite_id=mac.satellite_id,
                    primary_network_id=mac.primary_network_id,
                    roaming_network_id=mac.roaming_network_id,
                    media_access_priority=mac.media_access_priority,
                    random_selection_interval_units=mac.random_selection_interval_units,
                    rac_message_access_limit=mac.rac_message_access_limit,
                    network_status=mac.network_status,
                    max_arq_retries=mac.max_arq_retries,
                    sbb_version=mac.sbb_version,
                    additional_rac_link_ids_mask=mac.additional_rac_link_ids_mask,
                )

        elif kind == "asc_ack34":
            acked_ships = rx_event.payload_meta.get("acked_ships", [])
            if rx_event.rx_node_id in acked_ships and rt.pending_ul_short_ack is not None:
                rt.pending_ul_short_ack = None
                self.ul_short_acked += 1

        elif kind == "asc_short14":
            if rx_event.payload_meta.get("dest_node_id") == rx_event.rx_node_id:
                # Reply with #36 Downlink Short ACK on RAC (exempt from 15-min cap)
                rt.rac_queue.append(
                    SatRacAccessRequest(
                        msg_type=VdeSatMessageType.DL_SHORT_ACK_RESP,
                        source_node_id=rx_event.rx_node_id,
                        dest_node_id=self.satellite.node_id,
                        payload_bytes=1,
                        created_global_slot=ctx.global_slot + 1,
                    )
                )

        elif kind == "asc_short16":
            dest = rx_event.payload_meta.get("dest_node_id")
            if dest in (0, rx_event.rx_node_id):
                self.dl_short_16_decoded += 1

        elif kind == "asc_ack13":
            ack13 = rx_event.payload_meta.get("ack13")
            if isinstance(ack13, UplinkAck13Message) and ack13.ship_node_id == rx_event.rx_node_id:
                sess = rt.active_ul_sessions.get(ack13.session_id)
                if sess is not None:
                    sess.on_uplink_ack13(ack13)
                    if sess.state == SatSessionState.ABORTED_MAX_RETRIES:
                        self.ul_sessions_failed += 1
                        rt.active_ul_sessions.pop(ack13.session_id, None)
                    elif sess.state == SatSessionState.COMPLETED:
                        rt.active_ul_sessions.pop(ack13.session_id, None)

        elif kind == "asc_alloc12":
            entries = rx_event.payload_meta.get("entries", [])
            sf_in_frame = int(rx_event.payload_meta.get("sf_in_frame", 0))
            frame_base = ctx.frame * SLOTS_PER_FRAME
            for entry in entries:
                if not isinstance(entry, SatResourceAllocationEntry):
                    continue
                if entry.ship_node_id != rx_event.rx_node_id:
                    continue
                dc_blk = self.slotmap.get_dc_block(sf_in_frame, entry.dc_index)
                if entry.is_uplink:
                    sess = rt.active_ul_sessions.get(entry.session_id)
                    if sess is None and rt.pending_ul_req20:
                        # Bind first pending #20 request to this satellite-assigned session ID
                        first_key = next(iter(rt.pending_ul_req20))
                        lreq, _ = rt.pending_ul_req20.pop(first_key)
                        sess = VdeSatUplinkTxSession(
                            session_id=entry.session_id,
                            source_node_id=rx_event.rx_node_id,
                            dest_node_id=lreq.dest_node_id,
                            satellite_id=self.satellite.sat_id,
                            payload_bytes=lreq.payload_bytes,
                            created_global_slot=lreq.created_global_slot,
                            max_retries=rt.mac.max_arq_retries,
                        )
                        rt.active_ul_sessions[entry.session_id] = sess
                    if sess is not None and not sess.is_finished:
                        sess.on_resource_allocated(entry, allocated_subframes=1)
                        bursts = sess.plan_subframe_bursts(dc_slots=dc_blk.num_slots)
                        tx_w = apply_power_control_w(sess.link_id, sess.power_control)
                        b_slots = LINK_ID_SPECS[sess.link_id].burst_slots
                        for b_idx, frag in enumerate(bursts):
                            s_g = frame_base + dc_blk.start_slot + b_idx * b_slots
                            rt.ul_dc_plan[s_g] = (entry.dc_index, frag, tx_w)
                            for s in range(s_g, s_g + b_slots):
                                rt.own_busy_ul_slots.add(s % SLOTS_PER_FRAME)
                else:
                    # Downlink DC assigned to this ship -> mark DL slots as busy in occupancy view
                    for s in range(dc_blk.start_slot, dc_blk.end_slot):
                        rt.own_busy_dl_slots.add(s)

        elif kind == "dl_dc":
            frag = rx_event.payload_meta.get("fragment")
            if isinstance(frag, SatDataFragment) and frag.dest_node_id == rx_event.rx_node_id:
                self._record_vessel_dl_dc_reception(rx_event.rx_node_id, rx_event, frag, True)

    def on_slot_end(self, ctx: SlotContext) -> None:
        _ = ctx

    def get_slot_occupancy_view(self, node_id: int) -> SlotStateView:
        """Return SlotStateView marking BBSC, ASC, and own scheduled VDE-SAT UL/DL slots."""
        dl_map: dict[int, SlotState] = {}
        ul_map: dict[int, SlotState] = {}

        # Per M.2092-2 § A3-4.3.6: slots reserved for BBSC and ASC are UNAVAILABLE for other TX
        bbsc = self.slotmap.get_bbsc_block()
        if bbsc is not None:
            for s in range(bbsc.start_slot, bbsc.end_slot):
                dl_map[s] = SlotState.UNAVAILABLE
        for sf in range(self.slotmap.num_subframes):
            asc = self.slotmap.get_asc_block(sf)
            if asc is not None:
                for s in range(asc.start_slot, asc.end_slot):
                    dl_map[s] = SlotState.UNAVAILABLE

        rt = self._vessel_rt.get(node_id)
        if rt is not None:
            for s in rt.own_busy_dl_slots:
                dl_map[s] = SlotState.UNAVAILABLE
            for s in rt.own_busy_ul_slots:
                ul_map[s] = SlotState.INTERNAL_TX

        return SlotStateView(
            node_id=node_id,
            states_by_channel={
                self.dl_channel: dl_map,
                self.ul_channel: ul_map,
            },
        )


@dataclass(slots=True)
class _ActiveAirBurst:
    proposal: TxProposal
    start_slot: int
    end_slot: int  # Inclusive last global slot of the burst


def run_vde_sat_standalone_simulation(
    vessels: Sequence[VesselNode],
    satellite: LeoSatellite,
    duration_frames: int = 3,
    *,
    config: VdeSatEngineConfig | None = None,
    setup_hook: Callable[[VdeSatProtocolEngine], None] | None = None,
    eirp_audit_log: list[tuple[float, float, float]] | None = None,
    dl_link_id_log: list[int] | None = None,
) -> VdeSatSimulationSummary:
    """Run a deterministic standalone VDE-SAT simulation over a 600 km LEO orbital pass."""
    cfg = config or VdeSatEngineConfig()
    engine = VdeSatProtocolEngine(
        vessels=vessels, satellite=satellite, config=cfg, dl_link_id_log=dl_link_id_log
    )
    if setup_hook is not None:
        setup_hook(engine)

    clock = SimClock()
    total_slots = duration_frames * SLOTS_PER_FRAME
    phy_rng = np.random.default_rng(cfg.seed + 99999)
    vessel_list = list(vessels)
    vessel_ids = [v.node_id for v in vessel_list]

    active_ul: list[_ActiveAirBurst] = []
    active_dl: list[_ActiveAirBurst] = []
    pair = engine.slotmap.pair_spec

    for _ in range(total_slots):
        ref = clock.now()
        if ref.global_slot > 0 and ref.global_slot % cfg.kinematics_step_slots == 0:
            dt_s = cfg.kinematics_step_slots * SLOT_DURATION_S
            satellite.step_orbit(dt_s)
            for v in vessel_list:
                v.step_kinematics(dt_s)

        ctx = SlotContext(
            frame=ref.frame,
            slot=ref.slot,
            global_slot=ref.global_slot,
            time_s=ref.time_s,
            coupled_mode=False,
        )
        proposals = engine.on_slot_start(ctx)

        # Grant proposals & register in-flight multi-slot UL/DL air buffers
        for p in proposals:
            engine.on_tx_granted(p, ctx)
            burst = _ActiveAirBurst(
                proposal=p,
                start_slot=p.start_global_slot,
                end_slot=p.start_global_slot + p.num_slots - 1,
            )
            if p.is_uplink:
                active_ul.append(burst)
            else:
                active_dl.append(burst)

        # Evaluate completing DOWNLINK bursts (satellite -> vessels)
        completing_dl = [b for b in active_dl if b.end_slot == ref.global_slot]
        if completing_dl and vessel_list:
            n_tx = len(active_dl)
            n_rx = len(vessel_list)
            rx_dbm = np.full((n_tx, n_rx), -np.inf, dtype=np.float64)
            delays_ms = np.zeros((n_tx, n_rx), dtype=np.float64)
            lids: list[int] = []
            scodes: list[int | None] = []

            for i, b in enumerate(active_dl):
                lid = b.proposal.link_id
                assert lid is not None
                lids.append(lid)
                scodes.append(b.proposal.spreading_code_id)
                sat_tx_dbw = 10.0 * np.log10(max(1e-12, b.proposal.power_w))
                for j, v in enumerate(vessel_list):
                    elev, slant_km, _ = leo_elevation_and_slant_range(
                        v.position,
                        satellite.subsatellite_point,
                        altitude_km=satellite.altitude_km,
                    )
                    if elev < satellite.min_elevation_deg:
                        continue
                    budget = compute_sat_downlink_budget(
                        elev,
                        sat_tx_power_dbw=sat_tx_dbw,
                        freq_mhz=pair.dl_freq_mhz,
                        channel_bw_khz=pair.dl_bw_khz,
                        altitude_km=satellite.altitude_km,
                        ship_n0_plus_i0_dbm_hz=cfg.ship_noise_density_dbm_hz,
                        enforce_pfd_mask=cfg.enforce_pfd_mask,
                    )
                    rx_dbm[i, j] = budget.rx_power_dbm
                    delays_ms[i, j] = propagation_delay_ms(slant_km)
                    if b in completing_dl:
                        if budget.pfd_margin_db < 0.0 and cfg.enforce_pfd_mask:
                            engine.pfd_clamped_tx_count += 1
                        if eirp_audit_log is not None:
                            eirp_audit_log.append((elev, budget.sat_eirp_dbw, budget.pfd_margin_db))

            res_dl = evaluate_vdes_reception(
                rx_dbm,
                noise_density_dbm_hz=cfg.ship_noise_density_dbm_hz,
                link_ids=lids,
                spreading_codes=scodes,
                per_model=cfg.per_model,
                rng=phy_rng,
            )
            for i, b in enumerate(active_dl):
                if b not in completing_dl:
                    continue
                for j, vid in enumerate(vessel_ids):
                    if not np.isfinite(rx_dbm[i, j]):
                        continue
                    # Only deliver unicast/dc bursts to intended destination (or all for broadcast/ASC/BBSC)
                    dest = b.proposal.dest_node_id
                    if dest is not None and dest != 0 and dest != vid:
                        continue
                    engine.on_rx_burst(
                        RxBurstEvent(
                            rx_node_id=vid,
                            tx_node_id=b.proposal.node_id,
                            subsystem=SubsystemType.VDE_SAT,
                            channel=b.proposal.channel,
                            global_slot=ref.global_slot,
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
            active_dl = [b for b in active_dl if b.end_slot > ref.global_slot]

        # Evaluate completing UPLINK bursts (vessels -> satellite) with exact multi-slot overlap!
        completing_ul = [b for b in active_ul if b.end_slot == ref.global_slot]
        if completing_ul:
            n_tx = len(active_ul)
            rx_dbm_u = np.full((n_tx, 1), -np.inf, dtype=np.float64)
            delays_u = np.zeros(n_tx, dtype=np.float64)
            lids_u: list[int] = []
            scodes_u: list[int | None] = []
            overlap = np.zeros((n_tx, n_tx), dtype=np.float64)

            for i, b in enumerate(active_ul):
                lid = b.proposal.link_id
                assert lid is not None
                lids_u.append(lid)
                scodes_u.append(b.proposal.spreading_code_id)
                v = engine.vessels[b.proposal.node_id]
                elev, slant_km, _ = leo_elevation_and_slant_range(
                    v.position,
                    satellite.subsatellite_point,
                    altitude_km=satellite.altitude_km,
                )
                if elev >= satellite.min_elevation_deg:
                    budget_u = compute_sat_uplink_budget(
                        elev,
                        ship_tx_power_w=b.proposal.power_w,
                        freq_mhz=pair.ul_freq_mhz,
                        altitude_km=satellite.altitude_km,
                        external_i0_dbw_hz=cfg.sat_external_i0_dbw_hz,
                    )
                    rx_dbm_u[i, 0] = budget_u.rx_power_dbm
                    delays_u[i] = propagation_delay_ms(slant_km)
                for k, bk in enumerate(active_ul):
                    if i == k:
                        continue
                    ov_start = max(b.start_slot, bk.start_slot)
                    ov_end = min(b.end_slot, bk.end_slot)
                    if ov_end >= ov_start:
                        overlap[i, k] = (ov_end - ov_start + 1) / float(b.proposal.num_slots)

            # Satellite receiver baseline N0 (+ optional external VHF interference I0)
            if cfg.sat_external_i0_dbw_hz is not None:
                n0_lin = 10.0 ** ((SAT_N0_DBM_HZ - 30.0) / 10.0)
                i0_lin = 10.0 ** (cfg.sat_external_i0_dbw_hz / 10.0)
                sat_noise_dbm_hz = 10.0 * float(np.log10(n0_lin + i0_lin)) + 30.0
            else:
                sat_noise_dbm_hz = SAT_N0_DBM_HZ

            res_ul = evaluate_vdes_reception(
                rx_dbm_u,
                noise_density_dbm_hz=sat_noise_dbm_hz,
                link_ids=lids_u,
                overlap_matrix=overlap,
                spreading_codes=scodes_u,
                per_model=cfg.per_model,
                rng=phy_rng,
            )
            for i, b in enumerate(active_ul):
                if b not in completing_ul:
                    continue
                if not np.isfinite(rx_dbm_u[i, 0]):
                    continue
                engine.on_rx_burst(
                    RxBurstEvent(
                        rx_node_id=satellite.node_id,
                        tx_node_id=b.proposal.node_id,
                        subsystem=SubsystemType.VDE_SAT,
                        channel=b.proposal.channel,
                        global_slot=ref.global_slot,
                        rx_power_dbm=float(rx_dbm_u[i, 0]),
                        sinr_db=float(res_ul.sinr_db[i, 0]),
                        c_n0_i0_db_hz=float(res_ul.c_n0_i0_db_hz[i, 0]),
                        cqi=int(res_ul.cqi[i, 0]),
                        per=float(res_ul.per[i, 0]),
                        decoded_ok=bool(res_ul.decoded_ok[i, 0]),
                        collision=bool(res_ul.collision[i, 0]),
                        captured=bool(res_ul.captured[i, 0]),
                        propagation_delay_ms=float(delays_u[i]),
                        link_id=b.proposal.link_id,
                        payload_meta=b.proposal.payload_meta,
                    ),
                    ctx,
                )
            active_ul = [b for b in active_ul if b.end_slot > ref.global_slot]

        engine.on_slot_end(ctx)
        clock.advance()

    duration_s = total_slots * SLOT_DURATION_S
    ul_kbps = (engine.ul_payload_bytes_delivered * 8.0 / duration_s) / 1000.0 if duration_s > 0 else 0.0
    dl_kbps = (engine.dl_payload_bytes_delivered * 8.0 / duration_s) / 1000.0 if duration_s > 0 else 0.0
    pdr = (
        engine.total_rx_decoded / float(engine.total_rx_attempts)
        if engine.total_rx_attempts > 0
        else 0.0
    )
    total_rate_limited = sum(rt.rac.rate_limited_count for rt in engine._vessel_rt.values())

    return VdeSatSimulationSummary(
        duration_frames=duration_frames,
        total_slots=total_slots,
        num_vessels=len(vessel_list),
        pair_id=cfg.pair_id.value,
        half_duplex=cfg.half_duplex,
        total_tx_bursts=engine.total_tx_bursts,
        bbsc_tx_count=engine.bbsc_tx_count,
        asc_tx_count=engine.asc_tx_count,
        rac_tx_count=engine.rac_tx_count,
        ul_dc_tx_count=engine.ul_dc_tx_count,
        dl_dc_tx_count=engine.dl_dc_tx_count,
        dsch_tx_count=engine.dsch_tx_count,
        ul_short_acked=engine.ul_short_acked,
        ul_short_failed=engine.ul_short_failed,
        ul_short_decoded=engine.ul_short_decoded,
        ul_var_short_tx=engine.ul_var_short_tx,
        dl_short_14_acked=engine.dl_short_14_acked,
        dl_short_14_failed=engine.dl_short_14_failed,
        dl_short_16_decoded=engine.dl_short_16_decoded,
        ul_sessions_completed=engine.ul_sessions_completed,
        ul_sessions_failed=engine.ul_sessions_failed,
        ul_payload_bytes_delivered=engine.ul_payload_bytes_delivered,
        dl_sessions_completed=engine.dl_sessions_completed,
        dl_sessions_failed=engine.dl_sessions_failed,
        dl_payload_bytes_delivered=engine.dl_payload_bytes_delivered,
        effective_ul_throughput_kbps=ul_kbps,
        effective_dl_throughput_kbps=dl_kbps,
        acm_link_changes=engine.acm_link_changes,
        rac_rate_limited_count=total_rate_limited,
        pfd_clamped_tx_count=engine.pfd_clamped_tx_count,
        total_rx_attempts=engine.total_rx_attempts,
        total_rx_decoded=engine.total_rx_decoded,
        total_rx_collisions=engine.total_rx_collisions,
        total_rx_captured=engine.total_rx_captured,
        pdr=pdr,
        preempted_count=engine.preempted_count,
    )


__all__ = [
    "SatThresholdHysteresisAcm",
    "VdeSatDownlinkShortRequest",
    "VdeSatEngineConfig",
    "VdeSatLongSessionRequest",
    "VdeSatProtocolEngine",
    "VdeSatSimulationSummary",
    "run_vde_sat_standalone_simulation",
    "select_best_sat_link_id_for_cn0",
    "select_uplink_power_control",
]
