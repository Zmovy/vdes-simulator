"""VDE-TER ProtocolEngine implementation & standalone simulation runner (ITU-R M.2092-2 Annex 4).

Integrates:
- 25 TDMA frames x 6 interleaved channels x 15 slots = 2250 default Lower/Upper Leg slotmap
- 25 / 50 / 100 kHz Link IDs 11-19 with pluggable BaseAcmPolicy, BaseResourceScheduler, BaseRacBackoffPolicy
- Duplex (Fig. 30) & Simplex (Fig. 29) data sessions (#90 -> #4 -> #74/#75/#76 -> #13)
- Control station service area relay (§ A4-4.3, Fig. 38) vs outside-service-area direct S2S (§ A4-4.26, Fig. 37)
- Short data messages #92 (with ACK, max 3 retries) & #93 (no ACK / broadcast) (§ A4-4.20-4.22)
- Single-vessel 1-LC protection cap & own-AIS conflict fragment reduction (§ A4-4.19.1)
- Configurable `enable_idle_lc_borrowing` toggle (§ A4-4.25) with 5-level AIS/ASM RAC protection (§ A4-4.21.1)
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from vdes_sim.core.clock import SimClock
from vdes_sim.core.constants import (
    CHANNEL_SPECS,
    LINK_ID_SPECS,
    SHIP_N0_PLUS_I0_DBM_HZ,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
)
from vdes_sim.core.entities import ShoreStation, VesselNode
from vdes_sim.core.types import (
    ChannelId,
    GeoPoint,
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
from vdes_sim.phy.geometry import haversine_distance_matrix_km, haversine_distance_nm
from vdes_sim.phy.link_budget import cqi_to_sinr_db, terrestrial_path_loss_db
from vdes_sim.phy.medium import evaluate_vdes_reception
from vdes_sim.plugins.base import (
    DEFAULT_PLUGIN_REGISTRY,
    BaseAcmPolicy,
    BaseRacBackoffPolicy,
    BaseResourceScheduler,
    ProtocolEngine,
)
from vdes_sim.protocols.vde_ter.acm import (
    AcmOrEdnCommand,
    get_allowed_link_ids_for_bandwidth,
    net_short_msg_payload_bytes,
)
from vdes_sim.protocols.vde_ter.session import (
    AckNackMessage,
    ResourceAllocationMessage,
    SessionState,
    VdeTerFragment,
    VdeTerRxSession,
    VdeTerTxSession,
)
from vdes_sim.protocols.vde_ter.slotmap import (
    VDE_TER_BBSC_LINK_ID,
    VDE_TER_CHANNELS,
    VDE_TER_DEFAULT_RAC_SI_SLOTS,
    VDE_TER_MAX_FRAGS_PER_TDMA_FRAME,
    VDE_TER_MAX_RETRIES,
    VDE_TER_NO_RESOURCE_LC,
    LogicalChannelUseMap,
    SlotFunction,
    VdeTerMessageType,
    VdeTerSlotmap,
    select_vde_ter_rac_candidates,
    slot_to_tdma_coords,
)

# Normative VDE-TER defaults (ITU-R M.2092-2 Annex 4)
VDE_TER_DEFAULT_BANDWIDTH_KHZ: int = 100  # § A4-4.14
VDE_TER_DEFAULT_ACK_WAIT_MARGIN_SLOTS: int = 45
VDE_TER_DEFAULT_ALLOC_WAIT_MARGIN_SLOTS: int = 90


@dataclass(slots=True)
class VdeTerEngineConfig:
    """Configuration options for the standalone or coupled VDE-TER protocol engine."""

    seed: int = 42
    bandwidth_khz: int = VDE_TER_DEFAULT_BANDWIDTH_KHZ
    initial_link_id: int | None = None
    duplex: bool = True
    enable_idle_lc_borrowing: bool = False  # ITU-R M.2092-2 § A4-4.25
    max_lcs_per_vessel: int = 1  # ITU-R M.2092-2 § A4-4.19.1 (<= 1/6 worst-case AIS duty)
    rac_selection_interval_slots: int = VDE_TER_DEFAULT_RAC_SI_SLOTS  # § A4-4.21.1
    short_data_msg_limit_per_frame: int = 127  # Table 36 Field 6
    acm_policy_name: str = "threshold_hysteresis"
    scheduler_name: str = "fifo"
    rac_backoff_policy_name: str = "standard_fixed_si"
    enable_tbb_broadcast: bool = True
    ais_conflict_avoidance: bool = True  # § A4-4.19.1
    propagation_model: str = "maritime_two_ray"
    per_model: PerModelType = PerModelType.SIGMOID
    noise_density_dbm_hz: float = SHIP_N0_PLUS_I0_DBM_HZ
    kinematics_step_slots: int = 38


@dataclass(slots=True)
class VdeTerShortMessageRequest:
    """Application-layer VDE-TER short data message request (#92 with ACK or #93 no ACK)."""

    msg_type: VdeTerMessageType  # SHORT_DATA_ACK (92) or SHORT_DATA_NO_ACK (93)
    payload_bytes: int
    created_global_slot: int
    dest_node_id: int = 0  # 0 = broadcast (valid for #93 only, Table 40 & 41)
    link_id: int | None = None
    session_id: int | None = None
    retransmission_no: int = 0

    def __post_init__(self) -> None:
        if self.msg_type not in (
            VdeTerMessageType.SHORT_DATA_ACK,
            VdeTerMessageType.SHORT_DATA_NO_ACK,
        ):
            raise ValueError(f"Expected msg_type 92 or 93, got {self.msg_type}")
        if self.msg_type == VdeTerMessageType.SHORT_DATA_ACK and self.dest_node_id == 0:
            raise ValueError("Short message #92 destination ID may not be 0 (Table 40)")
        if self.payload_bytes <= 0:
            raise ValueError(f"payload_bytes must be > 0, got {self.payload_bytes}")


@dataclass(slots=True)
class VdeTerLongSessionRequest:
    """Application-layer VDE-TER long data session request (#90 -> #4 -> #74/#75/#76 -> #13)."""

    dest_node_id: int
    payload_bytes: int
    created_global_slot: int
    priority: int = 1
    session_id: int | None = None


@dataclass(slots=True)
class _ScheduledRacItem:
    kind: str  # "short_92", "short_93", "req_90", "ack_92", "alloc_4"
    channel: ChannelId
    tx_global_slot: int
    is_borrowed_lc: bool
    link_id: int
    payload: dict[str, Any]


@dataclass(slots=True)
class _PendingShort92Ack:
    request: VdeTerShortMessageRequest
    session_id: int
    channel: ChannelId
    timeout_global_slot: int


@dataclass(slots=True)
class _PendingAscItem:
    kind: str  # "alloc_4", "ack_92", "short_92", "short_93", "shore_session_start"
    link_id: int
    payload: dict[str, Any]


@dataclass(slots=True)
class _PendingShoreRequest90:
    source_id: int
    original_source_id: int
    original_dest_id: int
    session_id: int
    payload_bytes: int
    priority: int
    created_slot: int
    cqi: int


@dataclass(slots=True)
class _VdeTerStationRuntime:
    node_id: int
    position: GeoPoint
    antenna_height_m: float
    is_shore: bool
    lc_use_map: LogicalChannelUseMap
    rng: np.random.Generator
    coverage_radius_nm: float = 0.0
    next_session_id: int = 1
    current_rac_si_slots: int = VDE_TER_DEFAULT_RAC_SI_SLOTS
    short_queue: list[VdeTerShortMessageRequest] = field(default_factory=list)
    long_queue: list[VdeTerLongSessionRequest] = field(default_factory=list)
    scheduled_rac: list[_ScheduledRacItem] = field(default_factory=list)
    pending_92_acks: dict[int, _PendingShort92Ack] = field(default_factory=dict)
    pending_asc: list[_PendingAscItem] = field(default_factory=list)
    pending_shore_req90: list[_PendingShoreRequest90] = field(default_factory=list)
    active_tx_sessions: dict[int, VdeTerTxSession] = field(default_factory=dict)
    active_rx_sessions: dict[tuple[int, int], VdeTerRxSession] = field(default_factory=dict)
    # Per-TDMA-frame fragment slot map for active TX sessions: (session_id, tdma_frame) -> {global_slot: frag}
    tx_frame_slot_plan: dict[tuple[int, int], dict[int, VdeTerFragment]] = field(default_factory=dict)
    # Shore relay map: (orig_src, session_id) -> (orig_dest, payload_bytes, priority)
    relay_targets: dict[tuple[int, int], tuple[int, int, int]] = field(default_factory=dict)
    # Own busy VDE slots in current minute for slot occupancy view
    own_vde_busy: dict[ChannelId, set[int]] = field(
        default_factory=lambda: {ChannelId.VDE_TER_LOWER: set(), ChannelId.VDE_TER_UPPER: set()}
    )
    # Track short messages transmitted in current minute (Table 36 Field 6)
    short_tx_minute: int = -1
    short_tx_count_in_minute: int = 0
    max_concurrent_lcs_seen: int = 0


@dataclass(frozen=True, slots=True)
class VdeTerSimulationSummary:
    """Deterministic aggregated metrics from a standalone VDE-TER simulation run."""

    duration_frames: int
    total_slots: int
    num_vessels: int
    num_shore_stations: int
    total_tx_bursts: int
    bbsc_tx_count: int
    rac_tx_count: int
    asc_tx_count: int
    dc_tx_count: int
    dsch_tx_count: int
    borrowed_lc_rac_tx_count: int
    short_msg_92_acked: int
    short_msg_92_failed: int
    short_msg_92_pdr: float
    short_msg_93_tx: int
    short_msg_93_decoded: int
    long_sessions_completed: int
    long_sessions_failed: int
    long_session_payload_bytes_delivered: int
    effective_throughput_kbps: float
    s2s_shore_relayed_sessions: int
    s2s_direct_sessions: int
    acm_link_changes: int
    total_rx_attempts: int
    total_rx_decoded: int
    total_rx_collisions: int
    total_rx_captured: int
    pdr: float
    preempted_count: int


class VdeTerProtocolEngine(ProtocolEngine):
    """ITU-R M.2092-2 Annex 4 VDE-TER Protocol Engine implementing ProtocolEngine ABC."""

    def __init__(
        self,
        vessels: Sequence[VesselNode],
        shore_stations: Sequence[ShoreStation] = (),
        *,
        config: VdeTerEngineConfig | None = None,
        acm_policy: BaseAcmPolicy | None = None,
        scheduler: BaseResourceScheduler | None = None,
        rac_backoff_policy: BaseRacBackoffPolicy | None = None,
        external_slot_view_provider: Callable[[int], SlotStateView | None] | None = None,
    ) -> None:
        self.config: VdeTerEngineConfig = config if config is not None else VdeTerEngineConfig()
        self.rng: np.random.Generator = np.random.default_rng(self.config.seed)
        self.slotmap: VdeTerSlotmap = VdeTerSlotmap.default()
        self._external_view_provider = external_slot_view_provider

        self.allowed_link_ids: tuple[int, int, int] = get_allowed_link_ids_for_bandwidth(
            self.config.bandwidth_khz
        )
        if self.config.initial_link_id is not None:
            if self.config.initial_link_id not in self.allowed_link_ids:
                raise ValueError(
                    f"initial_link_id {self.config.initial_link_id} not in {self.allowed_link_ids}"
                )
            self.default_data_link_id: int = self.config.initial_link_id
        else:
            # Default to highest rate in tier for DC; RAC uses robust lowest Link ID in tier
            self.default_data_link_id = self.allowed_link_ids[-1]
        self.rac_link_id: int = self.allowed_link_ids[0]

        self.acm_policy: BaseAcmPolicy = (
            acm_policy
            if acm_policy is not None
            else DEFAULT_PLUGIN_REGISTRY.create("acm", self.config.acm_policy_name)
        )
        self.scheduler: BaseResourceScheduler = (
            scheduler
            if scheduler is not None
            else DEFAULT_PLUGIN_REGISTRY.create("scheduler", self.config.scheduler_name)
        )
        self.rac_backoff_policy: BaseRacBackoffPolicy = (
            rac_backoff_policy
            if rac_backoff_policy is not None
            else DEFAULT_PLUGIN_REGISTRY.create("rac_backoff", self.config.rac_backoff_policy_name)
        )

        self._stations: dict[int, _VdeTerStationRuntime] = {}
        self._vessels: dict[int, VesselNode] = {}
        self._shores: dict[int, ShoreStation] = {}

        for v in vessels:
            child_rng = np.random.default_rng(int(self.rng.integers(0, 2**31 - 1)))
            self._vessels[v.node_id] = v
            self._stations[v.node_id] = _VdeTerStationRuntime(
                node_id=v.node_id,
                position=v.position,
                antenna_height_m=v.antenna_height_m,
                is_shore=False,
                lc_use_map=LogicalChannelUseMap(self.slotmap),
                rng=child_rng,
                current_rac_si_slots=self.config.rac_selection_interval_slots,
            )

        for st in shore_stations:
            child_rng = np.random.default_rng(int(self.rng.integers(0, 2**31 - 1)))
            self._shores[st.node_id] = st
            self._stations[st.node_id] = _VdeTerStationRuntime(
                node_id=st.node_id,
                position=st.position,
                antenna_height_m=st.antenna_height_m,
                is_shore=True,
                lc_use_map=LogicalChannelUseMap(self.slotmap),
                rng=child_rng,
                coverage_radius_nm=st.coverage_radius_nm,
                current_rac_si_slots=self.config.rac_selection_interval_slots,
            )

        # Shore-level active LC allocation book: lc_tx -> (owner_vessel_id, session_id, lc_rx, expiry_tdma_frame)
        self._shore_lc_book: dict[int, tuple[int, int, int, int]] = {}
        # Tracks frames where #13 ACK was received for a TxSession: (node_id, session_id) -> set[tdma_frame]
        self._ack_received_frames: dict[tuple[int, int], set[int]] = {}
        # Tracks sessions that already transmitted in a given TDMA frame
        self._tx_active_in_frame: dict[tuple[int, int], int] = {}

        # Telemetry counters
        self.total_tx_bursts: int = 0
        self.bbsc_tx_count: int = 0
        self.rac_tx_count: int = 0
        self.asc_tx_count: int = 0
        self.dc_tx_count: int = 0
        self.dsch_tx_count: int = 0
        self.borrowed_lc_rac_tx_count: int = 0
        self.short_msg_92_acked: int = 0
        self.short_msg_92_failed: int = 0
        self.short_msg_93_tx: int = 0
        self.short_msg_93_decoded: int = 0
        self.long_sessions_completed: int = 0
        self.long_sessions_failed: int = 0
        self.long_session_payload_bytes_delivered: int = 0
        self.s2s_shore_relayed_sessions: int = 0
        self.s2s_direct_sessions: int = 0
        self.acm_link_changes: int = 0
        self.preempted_count: int = 0
        self.rx_attempts: int = 0
        self.rx_decoded: int = 0
        self.rx_collisions: int = 0
        self.rx_captured: int = 0
        # Per-window RAC stats for pluggable BaseRacBackoffPolicy (Table 36 Field 5)
        self._rac_window_attempts: int = 0
        self._rac_window_collisions: int = 0

    def _select_initial_data_link_id(self, cqi: int) -> int:
        """Select initial VDE-TER Link ID within bandwidth tier from #90 CQI (Table 37)."""
        if self.config.initial_link_id is not None or cqi <= 0:
            return self.default_data_link_id
        sinr_db = cqi_to_sinr_db(cqi)
        chosen = self.allowed_link_ids[0]
        for lid in self.allowed_link_ids:
            th = LINK_ID_SPECS[lid].es_n0_awgn_db
            if th is not None and sinr_db >= th:
                chosen = lid
        return chosen

    @property
    def subsystem(self) -> SubsystemType:
        return SubsystemType.VDE_TER

    def max_concurrent_lcs_observed(self, node_id: int) -> int:
        """Return peak number of simultaneously active LCs observed on vessel node_id."""
        rt = self._stations.get(node_id)
        return rt.max_concurrent_lcs_seen if rt is not None else 0

    def enqueue_short_message(self, node_id: int, request: VdeTerShortMessageRequest) -> bool:
        """Enqueue a VDE-TER short data message (#92 or #93) on station node_id."""
        rt = self._stations.get(node_id)
        if rt is None:
            return False
        if request.session_id is None:
            request.session_id = rt.next_session_id
            rt.next_session_id = (rt.next_session_id % 255) + 1
        rt.short_queue.append(request)
        return True

    def enqueue_long_session(self, node_id: int, request: VdeTerLongSessionRequest) -> bool:
        """Enqueue a VDE-TER long data session on station node_id."""
        rt = self._stations.get(node_id)
        if rt is None:
            return False
        if request.session_id is None:
            request.session_id = rt.next_session_id
            rt.next_session_id = (rt.next_session_id % 255) + 1
        rt.long_queue.append(request)
        return True

    def _find_controlling_shore(self, pos: GeoPoint) -> ShoreStation | None:
        """Return nearest ShoreStation whose TBB coverage area contains pos (§ A4-4.3)."""
        best: ShoreStation | None = None
        best_dist = float("inf")
        for st in self._shores.values():
            d_nm = haversine_distance_nm(pos, st.position)
            if d_nm <= st.coverage_radius_nm and d_nm < best_dist:
                best = st
                best_dist = d_nm
        return best

    def _get_external_view(self, node_id: int, ctx: SlotContext) -> SlotStateView | None:
        if ctx.shared_ledger is not None and hasattr(ctx.shared_ledger, "get_view"):
            return ctx.shared_ledger.get_view(node_id)
        if self._external_view_provider is not None:
            return self._external_view_provider(node_id)
        return None

    def _active_vessel_lc_count(self, vessel_id: int) -> int:
        rt = self._stations.get(vessel_id)
        if rt is None:
            return 0
        lcs: set[int] = set()
        for sess in rt.active_tx_sessions.values():
            if not sess.is_finished and sess.lc_tx is not None:
                lcs.add(sess.lc_tx)
        for rx_sess in rt.active_rx_sessions.values():
            if not rx_sess.completed and not rx_sess.aborted and rx_sess.lc_tx is not None:
                lcs.add(rx_sess.lc_tx)
        if len(lcs) > rt.max_concurrent_lcs_seen:
            rt.max_concurrent_lcs_seen = len(lcs)
        return len(lcs)

    def _shore_vessel_allocated_lc_count(self, vessel_id: int, current_tdma_frame: int) -> int:
        self._prune_shore_lc_book(current_tdma_frame)
        return sum(1 for owner, _, _, _ in self._shore_lc_book.values() if owner == vessel_id)

    def _prune_shore_lc_book(self, current_tdma_frame: int) -> None:
        for lc_id, (_, _, _, expiry) in list(self._shore_lc_book.items()):
            if current_tdma_frame >= expiry:
                del self._shore_lc_book[lc_id]

    def _release_shore_lc(self, lc_tx: int | None) -> None:
        if lc_tx is not None:
            self._shore_lc_book.pop(lc_tx, None)

    def _schedule_rac_item(
        self,
        rt: _VdeTerStationRuntime,
        *,
        kind: str,
        channel: ChannelId,
        gslot: int,
        link_id: int,
        payload: dict[str, Any],
        ext_view: SlotStateView | None,
    ) -> bool:
        """Select a random RAC candidate slot per § A4-4.21.1 (+ optional § A4-4.25 borrowing)."""
        sel = select_vde_ter_rac_candidates(
            self.slotmap,
            channel,
            gslot,
            si_slots=rt.current_rac_si_slots,
            external_view=ext_view,
            own_vde_busy_slots=rt.own_vde_busy[channel],
            lc_use_map=rt.lc_use_map,
            enable_idle_lc_borrowing=self.config.enable_idle_lc_borrowing,
        )
        if not sel.sufficient:
            return False
        pick_idx = int(rt.rng.integers(0, len(sel.candidates)))
        chosen = sel.candidates[pick_idx]
        rt.scheduled_rac.append(
            _ScheduledRacItem(
                kind=kind,
                channel=channel,
                tx_global_slot=chosen.global_slot,
                is_borrowed_lc=chosen.is_borrowed_lc,
                link_id=link_id,
                payload=payload,
            )
        )
        rt.scheduled_rac.sort(key=lambda item: item.tx_global_slot)
        return True

    def _select_vessel_rac_channel(self, rt: _VdeTerStationRuntime, dest_node_id: int) -> ChannelId:
        """Choose Lower Leg RAC inside service area / to shore, Upper Leg RAC for outside S2S."""
        if dest_node_id in self._shores:
            return ChannelId.VDE_TER_LOWER
        shore = self._find_controlling_shore(rt.position)
        if shore is not None:
            return ChannelId.VDE_TER_LOWER
        return ChannelId.VDE_TER_UPPER

    def _plan_tx_frame_slots(
        self,
        rt: _VdeTerStationRuntime,
        sess: VdeTerTxSession,
        tdma_frame: int,
        ext_view: SlotStateView | None,
    ) -> dict[int, VdeTerFragment]:
        """Plan DC slot -> fragment mapping for tdma_frame with § A4-4.19.1 AIS conflict avoidance."""
        key = (sess.session_id, tdma_frame)
        if key in rt.tx_frame_slot_plan:
            return rt.tx_frame_slot_plan[key]

        assert sess.lc_tx is not None
        dc_slots = self.slotmap.dc_slots_for_lc_in_tdma_frame(sess.lc_tx, tdma_frame)
        usable_slots: list[int] = []
        if self.config.ais_conflict_avoidance and not rt.is_shore and ext_view is not None:
            for gs in dc_slots:
                s_min = gs % SLOTS_PER_FRAME
                ais1_st = ext_view.get_state(ChannelId.AIS1, s_min)
                ais2_st = ext_view.get_state(ChannelId.AIS2, s_min)
                if SlotState.INTERNAL_TX in (ais1_st, ais2_st):
                    continue
                usable_slots.append(gs)
        else:
            usable_slots = list(dc_slots)

        if not usable_slots:
            usable_slots = dc_slots[:1]

        max_frags = min(VDE_TER_MAX_FRAGS_PER_TDMA_FRAME, len(usable_slots))
        frags = sess.prepare_frame_fragments(tdma_frame, max_frags=max_frags)
        slot_map = {usable_slots[i]: frags[i] for i in range(len(frags))}
        rt.tx_frame_slot_plan[key] = slot_map
        if frags:
            self._tx_active_in_frame[(rt.node_id, sess.session_id)] = tdma_frame
        return slot_map

    def _process_shore_pending_requests(
        self, shore_rt: _VdeTerStationRuntime, current_tdma_frame: int
    ) -> None:
        """Run pluggable BaseResourceScheduler to allocate free LC pairs to queued #90 requests."""
        if not shore_rt.pending_shore_req90:
            return
        self._prune_shore_lc_book(current_tdma_frame)
        pairs = self.slotmap.get_data_lc_pairs(duplex=self.config.duplex, direction="ship_to_shore")
        free_pairs = [
            (lc_tx, lc_rx)
            for lc_tx, lc_rx in pairs
            if lc_tx not in self._shore_lc_book and shore_rt.lc_use_map.is_lc_free(lc_tx, current_tdma_frame + 1)
        ]
        if not free_pairs:
            return

        # Filter out vessels currently at their single-vessel LC cap (§ A4-4.19.1)
        eligible_dicts: list[dict[str, Any]] = []
        for idx, req in enumerate(shore_rt.pending_shore_req90):
            if (
                self._shore_vessel_allocated_lc_count(req.source_id, current_tdma_frame)
                < self.config.max_lcs_per_vessel
            ):
                eligible_dicts.append(
                    {
                        "idx": idx,
                        "source_id": req.source_id,
                        "session_id": req.session_id,
                        "payload_bytes": req.payload_bytes,
                        "priority": req.priority,
                        "created_slot": req.created_slot,
                    }
                )
        if not eligible_dicts:
            return

        chosen = self.scheduler.select_requests(eligible_dicts, len(free_pairs))
        chosen_indices: list[int] = []
        used_vessels: set[int] = set()

        for item in chosen:
            if not free_pairs:
                break
            src_id = int(item["source_id"])
            if (
                src_id in used_vessels
                and self.config.max_lcs_per_vessel <= 1
            ):
                continue
            used_vessels.add(src_id)
            req = shore_rt.pending_shore_req90[int(item["idx"])]
            lc_tx, lc_rx = free_pairs.pop(0)
            chosen_indices.append(int(item["idx"]))

            # Choose initial Link ID within tier based on received #90 CQI
            init_lid = self._select_initial_data_link_id(req.cqi)
            alloc = ResourceAllocationMessage(
                source_id=shore_rt.node_id,
                dest_id=req.source_id,
                lc_tx=lc_tx,
                lc_rx=lc_rx,
                link_id=init_lid,
                tdma_frame_delay=1,
                session_id=req.session_id,
                cqi=req.cqi,
            )
            self._shore_lc_book[lc_tx] = (
                req.source_id,
                req.session_id,
                lc_rx,
                current_tdma_frame + 1 + 4,
            )
            shore_rt.lc_use_map.mark_internal_assigned(
                lc_tx, current_tdma_frame + 1, owner_node_id=req.source_id
            )
            shore_rt.active_rx_sessions[(req.source_id, req.session_id)] = VdeTerRxSession(
                session_id=req.session_id,
                source_id=req.source_id,
                dest_id=shore_rt.node_id,
                link_id=init_lid,
                bandwidth_khz=self.config.bandwidth_khz,
                acm_policy=self.acm_policy,
                lc_tx=lc_tx,
                lc_rx=lc_rx,
                total_expected_bytes=req.payload_bytes,
            )
            if req.original_dest_id != shore_rt.node_id and req.original_dest_id != 0:
                shore_rt.relay_targets[(req.source_id, req.session_id)] = (
                    req.original_dest_id,
                    req.payload_bytes,
                    req.priority,
                )
            shore_rt.pending_asc.append(
                _PendingAscItem(
                    kind="alloc_4",
                    link_id=self.rac_link_id,
                    payload={
                        "msg_type": int(VdeTerMessageType.RESOURCE_ALLOCATION),
                        "alloc": alloc,
                        "dest_node_id": req.source_id,
                        "session_id": req.session_id,
                    },
                )
            )

        for idx in sorted(chosen_indices, reverse=True):
            shore_rt.pending_shore_req90.pop(idx)

    def _start_shore_downlink_session(
        self,
        shore_rt: _VdeTerStationRuntime,
        dest_vessel_id: int,
        payload_bytes: int,
        session_id: int,
        current_tdma_frame: int,
        gslot: int,
        *,
        is_relay_hop: bool = False,
    ) -> bool:
        """Allocate a Shore -> Ship LC pair and queue #90 + #4 announcement on ASC (Fig. 35/38)."""
        self._prune_shore_lc_book(current_tdma_frame)
        if (
            self._shore_vessel_allocated_lc_count(dest_vessel_id, current_tdma_frame)
            >= self.config.max_lcs_per_vessel
        ):
            return False
        pairs = self.slotmap.get_data_lc_pairs(duplex=self.config.duplex, direction="shore_to_ship")
        free_pair: tuple[int, int] | None = None
        for lc_tx, lc_rx in pairs:
            if lc_tx not in self._shore_lc_book and shore_rt.lc_use_map.is_lc_free(
                lc_tx, current_tdma_frame + 1
            ):
                free_pair = (lc_tx, lc_rx)
                break
        if free_pair is None:
            return False

        lc_tx, lc_rx = free_pair
        tx_sess = VdeTerTxSession(
            session_id=session_id,
            source_id=shore_rt.node_id,
            dest_id=dest_vessel_id,
            total_payload_bytes=payload_bytes,
            initial_link_id=self.default_data_link_id,
            bandwidth_khz=self.config.bandwidth_khz,
            created_global_slot=gslot,
            original_dest_id=dest_vessel_id,
            is_relay_hop=is_relay_hop,
        )
        alloc = ResourceAllocationMessage(
            source_id=shore_rt.node_id,
            dest_id=dest_vessel_id,
            lc_tx=lc_tx,
            lc_rx=lc_rx,
            link_id=self.default_data_link_id,
            tdma_frame_delay=1,
            session_id=session_id,
        )
        shore_rt.active_tx_sessions[session_id] = tx_sess
        self._shore_lc_book[lc_tx] = (
            dest_vessel_id,
            session_id,
            lc_rx,
            current_tdma_frame + 2 + 4,
        )
        shore_rt.lc_use_map.mark_internal_assigned(
            lc_tx, current_tdma_frame + 2, owner_node_id=dest_vessel_id
        )
        shore_rt.pending_asc.append(
            _PendingAscItem(
                kind="shore_session_start",
                link_id=self.rac_link_id,
                payload={
                    "msg_type": int(VdeTerMessageType.RESOURCE_ALLOCATION),
                    "alloc": alloc,
                    "shore_downlink_init": True,
                    "payload_bytes": payload_bytes,
                    "dest_node_id": dest_vessel_id,
                    "session_id": session_id,
                },
            )
        )
        return True

    def on_slot_start(self, ctx: SlotContext) -> list[TxProposal]:
        """Generate VDE-TER TxProposals for all managed stations at ctx.global_slot."""
        gslot = ctx.global_slot
        coords = slot_to_tdma_coords(gslot)
        tdma_frame = coords.global_tdma_frame
        proposals: list[TxProposal] = []

        # Periodic vessel kinematics update
        if gslot > 0 and (gslot % self.config.kinematics_step_slots == 0):
            dt_s = self.config.kinematics_step_slots * SLOT_DURATION_S
            for nid, v in self._vessels.items():
                v.step_kinematics(dt_s)
                self._stations[nid].position = v.position

        for rt in self._stations.values():
            ext_view = self._get_external_view(rt.node_id, ctx)

            # Reset per-minute short message counter (Table 36 Field 6)
            if rt.short_tx_minute != coords.frame:
                rt.short_tx_minute = coords.frame
                rt.short_tx_count_in_minute = 0

            # Track peak concurrent LCs for vessel protection telemetry (§ A4-4.19.1)
            if not rt.is_shore:
                self._active_vessel_lc_count(rt.node_id)

            # Shore scheduler drains queued #90 requests into ASC #4 allocations
            if rt.is_shore:
                self._process_shore_pending_requests(rt, tdma_frame)
                # Also launch any queued shore-originated downlink long sessions
                for idx in range(len(rt.long_queue) - 1, -1, -1):
                    lreq = rt.long_queue[idx]
                    if lreq.created_global_slot <= gslot:
                        sid = lreq.session_id if lreq.session_id is not None else 1
                        if self._start_shore_downlink_session(
                            rt, lreq.dest_node_id, lreq.payload_bytes, sid, tdma_frame, gslot
                        ):
                            rt.long_queue.pop(idx)

            # Queue scheduling for vessel short messages (#92/#93)
            if not rt.is_shore and rt.short_queue:
                for idx in range(len(rt.short_queue) - 1, -1, -1):
                    sreq = rt.short_queue[idx]
                    if sreq.created_global_slot > gslot:
                        continue
                    if rt.short_tx_count_in_minute >= self.config.short_data_msg_limit_per_frame:
                        continue
                    ch = self._select_vessel_rac_channel(rt, sreq.dest_node_id)
                    lid = sreq.link_id if sreq.link_id is not None else self.rac_link_id
                    max_bytes = net_short_msg_payload_bytes(
                        lid, with_ack=(sreq.msg_type == VdeTerMessageType.SHORT_DATA_ACK)
                    )
                    if sreq.payload_bytes > max_bytes:
                        # Bump Link ID within bandwidth tier if needed for short message size
                        for cand_lid in self.allowed_link_ids:
                            if sreq.payload_bytes <= net_short_msg_payload_bytes(
                                cand_lid,
                                with_ack=(sreq.msg_type == VdeTerMessageType.SHORT_DATA_ACK),
                            ):
                                lid = cand_lid
                                break
                    kind = (
                        "short_92"
                        if sreq.msg_type == VdeTerMessageType.SHORT_DATA_ACK
                        else "short_93"
                    )
                    scheduled = self._schedule_rac_item(
                        rt,
                        kind=kind,
                        channel=ch,
                        gslot=gslot,
                        link_id=lid,
                        payload={
                            "msg_type": int(sreq.msg_type),
                            "session_id": sreq.session_id,
                            "dest_node_id": sreq.dest_node_id,
                            "payload_bytes": sreq.payload_bytes,
                            "retransmission_no": sreq.retransmission_no,
                            "request": sreq,
                        },
                        ext_view=ext_view,
                    )
                    if scheduled:
                        rt.short_queue.pop(idx)

            # Queue scheduling for vessel long sessions (respecting single-vessel LC cap § A4-4.19.1)
            if not rt.is_shore and rt.long_queue:
                active_or_waiting = sum(
                    1 for s in rt.active_tx_sessions.values() if not s.is_finished
                )
                if active_or_waiting < self.config.max_lcs_per_vessel:
                    # Pick earliest eligible request
                    for idx, lreq in enumerate(rt.long_queue):
                        if lreq.created_global_slot <= gslot:
                            rt.long_queue.pop(idx)
                            sid = lreq.session_id if lreq.session_id is not None else 1
                            shore = self._find_controlling_shore(rt.position)
                            if shore is not None:
                                # Inside control station service area (§ A4-4.3): route via shore
                                node_dest = shore.node_id
                                rac_ch = ChannelId.VDE_TER_LOWER
                            else:
                                # Outside service area (§ A4-4.26): direct S2S on Upper Leg
                                node_dest = lreq.dest_node_id
                                rac_ch = ChannelId.VDE_TER_UPPER
                            sess = VdeTerTxSession(
                                session_id=sid,
                                source_id=rt.node_id,
                                dest_id=node_dest,
                                total_payload_bytes=lreq.payload_bytes,
                                initial_link_id=self.default_data_link_id,
                                bandwidth_khz=self.config.bandwidth_khz,
                                created_global_slot=gslot,
                                original_dest_id=lreq.dest_node_id,
                            )
                            rt.active_tx_sessions[sid] = sess
                            self._schedule_rac_item(
                                rt,
                                kind="req_90",
                                channel=rac_ch,
                                gslot=gslot,
                                link_id=self.rac_link_id,
                                payload={
                                    "msg_type": int(VdeTerMessageType.RESOURCE_REQUEST),
                                    "session_id": sid,
                                    "original_source_id": rt.node_id,
                                    "node_source_id": rt.node_id,
                                    "node_dest_id": node_dest,
                                    "original_dest_id": lreq.dest_node_id,
                                    "dest_node_id": node_dest,
                                    "payload_bytes": lreq.payload_bytes,
                                    "priority": lreq.priority,
                                },
                                ext_view=ext_view,
                            )
                            break

            # Shore-originated short messages -> ASC
            if rt.is_shore and rt.short_queue:
                for idx in range(len(rt.short_queue) - 1, -1, -1):
                    sreq = rt.short_queue[idx]
                    if sreq.created_global_slot > gslot:
                        continue
                    rt.short_queue.pop(idx)
                    lid = sreq.link_id if sreq.link_id is not None else self.rac_link_id
                    rt.pending_asc.append(
                        _PendingAscItem(
                            kind=(
                                "short_92"
                                if sreq.msg_type == VdeTerMessageType.SHORT_DATA_ACK
                                else "short_93"
                            ),
                            link_id=lid,
                            payload={
                                "msg_type": int(sreq.msg_type),
                                "session_id": sreq.session_id,
                                "dest_node_id": sreq.dest_node_id,
                                "payload_bytes": sreq.payload_bytes,
                                "retransmission_no": sreq.retransmission_no,
                                "request": sreq,
                            },
                        )
                    )

            # ---- Emit at most 1 TxProposal for station rt at global_slot ----
            emitted = False

            # Priority 1: DSCH #13 ACK/NACK (+ piggybacked #4 continuation if needed)
            if coords.tdma_slot == VDE_TER_MAX_FRAGS_PER_TDMA_FRAME and coords.tdma_channel >= 1:
                for key, rx_sess in list(rt.active_rx_sessions.items()):
                    if rx_sess.completed or rx_sess.aborted or rx_sess.lc_rx is None:
                        continue
                    rx_lc_info = self.slotmap.get_lc_info(rx_sess.lc_rx)
                    if rx_lc_info.tdma_channel != coords.tdma_channel:
                        continue
                    if rx_sess.last_active_tdma_frame != tdma_frame:
                        continue
                    ack_msg = rx_sess.build_ack_nack(tdma_frame)
                    cont_alloc: ResourceAllocationMessage | None = None
                    if not rx_sess.completed and rx_sess.wants_continuation(tdma_frame):
                        assert rx_sess.lc_tx is not None
                        cont_alloc = ResourceAllocationMessage(
                            source_id=rt.node_id,
                            dest_id=rx_sess.source_id,
                            lc_tx=rx_sess.lc_tx,
                            lc_rx=rx_sess.lc_rx,
                            link_id=rx_sess.current_link_id,
                            tdma_frame_delay=1,
                            session_id=rx_sess.session_id,
                            cqi=ack_msg.cqi,
                        )
                        rt.lc_use_map.mark_internal_assigned(
                            rx_sess.lc_tx, tdma_frame + 1, owner_node_id=rx_sess.source_id
                        )
                        if rt.is_shore and rx_sess.lc_tx in self._shore_lc_book:
                            owner, sid_b, lcrx_b, _ = self._shore_lc_book[rx_sess.lc_tx]
                            self._shore_lc_book[rx_sess.lc_tx] = (
                                owner,
                                sid_b,
                                lcrx_b,
                                tdma_frame + 1 + 4,
                            )
                    elif rx_sess.completed:
                        if rt.is_shore:
                            self._release_shore_lc(rx_sess.lc_tx)
                        rt.lc_use_map.release_lc(rx_sess.lc_tx) if rx_sess.lc_tx is not None else None
                        # If this was Hop 1 of an inside-service-area S2S relay, launch Hop 2!
                        relay_info = rt.relay_targets.pop(key, None)
                        if rt.is_shore and relay_info is not None:
                            orig_dest, pbytes, _prio = relay_info
                            new_sid = rt.next_session_id
                            rt.next_session_id = (rt.next_session_id % 255) + 1
                            if not self._start_shore_downlink_session(
                                rt,
                                orig_dest,
                                pbytes,
                                new_sid,
                                tdma_frame,
                                gslot,
                                is_relay_hop=True,
                            ):
                                rt.long_queue.append(
                                    VdeTerLongSessionRequest(
                                        dest_node_id=orig_dest,
                                        payload_bytes=pbytes,
                                        created_global_slot=gslot + 1,
                                        session_id=new_sid,
                                    )
                                )
                            self.s2s_shore_relayed_sessions += 1

                    lid = rx_sess.current_link_id
                    power_w = LINK_ID_SPECS[lid].tx_power_w or 12.5
                    proposals.append(
                        TxProposal(
                            node_id=rt.node_id,
                            subsystem=SubsystemType.VDE_TER,
                            channel=rx_lc_info.channel,
                            start_global_slot=gslot,
                            num_slots=1,
                            power_w=power_w,
                            priority=TxPriority.VDE_TER,
                            link_id=lid,
                            payload_bits=21 * 8,
                            dest_node_id=rx_sess.source_id,
                            payload_meta={
                                "slot_function": int(SlotFunction.DSCH),
                                "msg_type": int(VdeTerMessageType.ACK_NACK),
                                "ack": ack_msg,
                                "continuation_alloc": cont_alloc,
                                "dest_node_id": rx_sess.source_id,
                                "session_id": rx_sess.session_id,
                            },
                        )
                    )
                    emitted = True
                    break

            if emitted:
                continue

            # Priority 2: DC fragments (#74/#75/#76) for active TX sessions
            if coords.tdma_slot < VDE_TER_MAX_FRAGS_PER_TDMA_FRAME and coords.tdma_channel >= 1:
                for sess in rt.active_tx_sessions.values():
                    if sess.is_finished or sess.lc_tx is None or sess.next_tx_tdma_frame is None:
                        continue
                    if tdma_frame < sess.next_tx_tdma_frame:
                        continue
                    tx_lc_info = self.slotmap.get_lc_info(sess.lc_tx)
                    if tx_lc_info.tdma_channel != coords.tdma_channel:
                        continue
                    slot_plan = self._plan_tx_frame_slots(rt, sess, tdma_frame, ext_view)
                    frag = slot_plan.get(gslot)
                    if frag is None:
                        continue
                    lid = frag.link_id
                    power_w = LINK_ID_SPECS[lid].tx_power_w or 12.5
                    proposals.append(
                        TxProposal(
                            node_id=rt.node_id,
                            subsystem=SubsystemType.VDE_TER,
                            channel=tx_lc_info.channel,
                            start_global_slot=gslot,
                            num_slots=1,
                            power_w=power_w,
                            priority=TxPriority.VDE_TER,
                            link_id=lid,
                            payload_bits=frag.num_bytes * 8,
                            dest_node_id=sess.dest_id,
                            payload_meta={
                                "slot_function": int(SlotFunction.DC),
                                "msg_type": int(frag.msg_type),
                                "fragment": frag,
                                "session_id": sess.session_id,
                                "dest_node_id": sess.dest_id,
                                "tdma_frame": tdma_frame,
                            },
                        )
                    )
                    emitted = True
                    break

            if emitted:
                continue

            # Priority 3: Shore BBSC TBB broadcast on slot 0 of each minute (Link ID 11, § A4-4.8.1)
            if (
                rt.is_shore
                and self.config.enable_tbb_broadcast
                and coords.slot_in_min == 0
            ):
                if gslot > 0:
                    rac_cap = 300.0 + (1750.0 if self.config.enable_idle_lc_borrowing else 0.0)
                    obs_load = min(1.0, self._rac_window_attempts / rac_cap)
                    coll_rate = (
                        self._rac_window_collisions / float(self._rac_window_attempts)
                        if self._rac_window_attempts > 0
                        else 0.0
                    )
                    rt.current_rac_si_slots = self.rac_backoff_policy.compute_selection_interval(
                        rt.current_rac_si_slots, obs_load, coll_rate
                    )
                    self._rac_window_attempts = 0
                    self._rac_window_collisions = 0
                proposals.append(
                    TxProposal(
                        node_id=rt.node_id,
                        subsystem=SubsystemType.VDE_TER,
                        channel=ChannelId.VDE_TER_UPPER,
                        start_global_slot=gslot,
                        num_slots=1,
                        power_w=LINK_ID_SPECS[VDE_TER_BBSC_LINK_ID].tx_power_w or 12.5,
                        priority=TxPriority.VDE_TER,
                        link_id=VDE_TER_BBSC_LINK_ID,
                        payload_bits=40 * 8,
                        payload_meta={
                            "slot_function": int(SlotFunction.BBSC),
                            "msg_type": int(VdeTerMessageType.TBB_START),
                            "bandwidth_khz": self.config.bandwidth_khz,
                            "rac_si_slots": rt.current_rac_si_slots,
                        },
                    )
                )
                continue

            # Priority 4: Shore ASC transmissions on Upper Leg LC 14 (§ A4-4.22)
            if rt.is_shore and rt.pending_asc:
                upper_entry = self.slotmap.get_entry(ChannelId.VDE_TER_UPPER, coords.slot_in_min)
                if upper_entry.function == SlotFunction.ASC:
                    item = rt.pending_asc.pop(0)
                    lid = item.link_id
                    power_w = LINK_ID_SPECS[lid].tx_power_w or 12.5
                    meta = dict(item.payload)
                    meta["slot_function"] = int(SlotFunction.ASC)
                    if item.kind == "shore_session_start":
                        alloc_dl: ResourceAllocationMessage = meta["alloc"]
                        dl_sess = rt.active_tx_sessions.get(int(meta["session_id"]))
                        if dl_sess is not None:
                            dl_sess.on_resource_allocated(alloc_dl, tdma_frame)
                            rt.lc_use_map.mark_internal_assigned(
                                alloc_dl.lc_tx,
                                tdma_frame + alloc_dl.tdma_frame_delay,
                                owner_node_id=alloc_dl.dest_id,
                            )
                            self._shore_lc_book[alloc_dl.lc_tx] = (
                                alloc_dl.dest_id,
                                alloc_dl.session_id,
                                alloc_dl.lc_rx,
                                tdma_frame + alloc_dl.tdma_frame_delay + 4,
                            )
                    elif item.kind == "short_92":
                        req_obj: VdeTerShortMessageRequest = meta["request"]
                        sid = int(meta["session_id"])
                        rt.pending_92_acks[sid] = _PendingShort92Ack(
                            request=req_obj,
                            session_id=sid,
                            channel=ChannelId.VDE_TER_UPPER,
                            timeout_global_slot=gslot
                            + rt.current_rac_si_slots
                            + VDE_TER_DEFAULT_ACK_WAIT_MARGIN_SLOTS,
                        )
                    proposals.append(
                        TxProposal(
                            node_id=rt.node_id,
                            subsystem=SubsystemType.VDE_TER,
                            channel=ChannelId.VDE_TER_UPPER,
                            start_global_slot=gslot,
                            num_slots=1,
                            power_w=power_w,
                            priority=TxPriority.VDE_TER,
                            link_id=lid,
                            payload_bits=int(meta.get("payload_bytes", 24)) * 8,
                            dest_node_id=meta.get("dest_node_id"),
                            payload_meta=meta,
                        )
                    )
                    continue

            # Priority 5: Ship scheduled RAC items (short messages #92/#93, #90, S2S #4, S2S #13)
            while rt.scheduled_rac and rt.scheduled_rac[0].tx_global_slot < gslot:
                rt.scheduled_rac.pop(0)
            if rt.scheduled_rac and rt.scheduled_rac[0].tx_global_slot == gslot:
                rac_item = rt.scheduled_rac.pop(0)
                lid = rac_item.link_id
                power_w = LINK_ID_SPECS[lid].tx_power_w or 12.5
                meta = dict(rac_item.payload)
                meta["slot_function"] = int(SlotFunction.RAC)
                meta["is_borrowed_lc"] = rac_item.is_borrowed_lc

                if rac_item.kind == "short_92":
                    rt.short_tx_count_in_minute += 1
                    req_obj = meta["request"]
                    sid = int(meta["session_id"])
                    rt.pending_92_acks[sid] = _PendingShort92Ack(
                        request=req_obj,
                        session_id=sid,
                        channel=rac_item.channel,
                        timeout_global_slot=gslot
                        + rt.current_rac_si_slots
                        + VDE_TER_DEFAULT_ACK_WAIT_MARGIN_SLOTS,
                    )
                elif rac_item.kind == "short_93":
                    rt.short_tx_count_in_minute += 1
                elif rac_item.kind == "req_90":
                    sid = int(meta["session_id"])
                    sess = rt.active_tx_sessions.get(sid)
                    if sess is not None:
                        sess.on_resource_request_sent(gslot)

                proposals.append(
                    TxProposal(
                        node_id=rt.node_id,
                        subsystem=SubsystemType.VDE_TER,
                        channel=rac_item.channel,
                        start_global_slot=gslot,
                        num_slots=1,
                        power_w=power_w,
                        priority=TxPriority.VDE_TER,
                        link_id=lid,
                        payload_bits=int(meta.get("payload_bytes", 24)) * 8,
                        dest_node_id=meta.get("dest_node_id"),
                        payload_meta=meta,
                    )
                )

        return proposals

    def on_tx_granted(self, proposal: TxProposal, ctx: SlotContext) -> None:
        """Record granted VDE-TER transmission metrics and own slot occupancy."""
        self.total_tx_bursts += 1
        meta = proposal.payload_meta
        fn = meta.get("slot_function")
        if fn == int(SlotFunction.BBSC):
            self.bbsc_tx_count += 1
        elif fn == int(SlotFunction.RAC):
            self.rac_tx_count += 1
            self._rac_window_attempts += 1
            if meta.get("is_borrowed_lc"):
                self.borrowed_lc_rac_tx_count += 1
        elif fn == int(SlotFunction.ASC):
            self.asc_tx_count += 1
        elif fn == int(SlotFunction.DC):
            self.dc_tx_count += 1
        elif fn == int(SlotFunction.DSCH):
            self.dsch_tx_count += 1

        if meta.get("msg_type") == int(VdeTerMessageType.SHORT_DATA_NO_ACK):
            self.short_msg_93_tx += 1

        rt = self._stations.get(proposal.node_id)
        if rt is not None and proposal.channel in VDE_TER_CHANNELS:
            rt.own_vde_busy[proposal.channel].add(ctx.global_slot % SLOTS_PER_FRAME)

    def on_tx_preempted(
        self, proposal: TxProposal, reason: PreemptReason, ctx: SlotContext
    ) -> None:
        """Record VDE-TER preemption (e.g. by higher-priority P1 AIS or P2 ASM in coupled mode)."""
        _ = (proposal, reason, ctx)
        self.preempted_count += 1

    def on_rx_burst(self, rx_event: RxBurstEvent, ctx: SlotContext) -> None:
        """Deliver decoded VDE-TER PHY burst to LC use map, short-message & session state machines."""
        self.rx_attempts += 1
        if rx_event.collision:
            self.rx_collisions += 1
            if rx_event.payload_meta.get("slot_function") == int(SlotFunction.RAC):
                self._rac_window_collisions += 1
        if rx_event.captured:
            self.rx_captured += 1

        rt = self._stations.get(rx_event.rx_node_id)
        if not rx_event.decoded_ok or rt is None:
            return

        self.rx_decoded += 1
        meta = rx_event.payload_meta
        msg_type = meta.get("msg_type")
        coords = slot_to_tdma_coords(ctx.global_slot)
        tdma_frame = coords.global_tdma_frame

        # Any station overhearing #4 Resource Allocation updates its LC use map (§ A4-4.24)
        alloc: ResourceAllocationMessage | None = meta.get("alloc") or meta.get("continuation_alloc")
        if alloc is not None and alloc.lc_tx != VDE_TER_NO_RESOURCE_LC:
            if alloc.dest_id != rt.node_id and alloc.source_id != rt.node_id:
                rt.lc_use_map.mark_external_assigned(
                    alloc.lc_tx, tdma_frame, delay=alloc.tdma_frame_delay, owner_node_id=alloc.dest_id
                )

        # Broadcast #93 short data message (dest_node_id == 0 or addressed to rt)
        dest_id = meta.get("dest_node_id")
        if msg_type == int(VdeTerMessageType.SHORT_DATA_NO_ACK):
            if dest_id in (0, None, rt.node_id):
                self.short_msg_93_decoded += 1
            return

        # TBB broadcast reception
        if msg_type == int(VdeTerMessageType.TBB_START):
            if "rac_si_slots" in meta:
                rt.current_rac_si_slots = int(meta["rac_si_slots"])
            return

        # Filter addressed messages not destined to this station
        if dest_id is not None and dest_id != rt.node_id:
            return

        # Short data message #92 (with ACK) -> queue #13 ACK on ASC (shore) or RAC (vessel)
        if msg_type == int(VdeTerMessageType.SHORT_DATA_ACK):
            sid = int(meta.get("session_id", 0))
            ack_payload = {
                "msg_type": int(VdeTerMessageType.ACK_NACK),
                "is_short_92_ack": True,
                "session_id": sid,
                "dest_node_id": rx_event.tx_node_id,
                "cqi": rx_event.cqi,
            }
            if rt.is_shore:
                rt.pending_asc.append(
                    _PendingAscItem(kind="ack_92", link_id=self.rac_link_id, payload=ack_payload)
                )
            else:
                ext_view = self._get_external_view(rt.node_id, ctx)
                self._schedule_rac_item(
                    rt,
                    kind="ack_92",
                    channel=rx_event.channel,
                    gslot=ctx.global_slot + 1,
                    link_id=self.rac_link_id,
                    payload=ack_payload,
                    ext_view=ext_view,
                )
            return

        # Resource Request #90
        if msg_type == int(VdeTerMessageType.RESOURCE_REQUEST):
            sid = int(meta.get("session_id", 0))
            orig_src = int(meta.get("original_source_id", rx_event.tx_node_id))
            orig_dst = int(meta.get("original_dest_id", rt.node_id))
            pbytes = int(meta.get("payload_bytes", 1000))
            prio = int(meta.get("priority", 1))
            if rt.is_shore:
                # Avoid duplicate queue entry for retried #90
                already = any(
                    r.source_id == rx_event.tx_node_id and r.session_id == sid
                    for r in rt.pending_shore_req90
                ) or ((rx_event.tx_node_id, sid) in rt.active_rx_sessions)
                if not already:
                    rt.pending_shore_req90.append(
                        _PendingShoreRequest90(
                            source_id=rx_event.tx_node_id,
                            original_source_id=orig_src,
                            original_dest_id=orig_dst,
                            session_id=sid,
                            payload_bytes=pbytes,
                            priority=prio,
                            created_slot=ctx.global_slot,
                            cqi=rx_event.cqi,
                        )
                    )
            else:
                # Outside control station service area: receiving ship allocates a random free LC (§ A4-4.26)
                if (rx_event.tx_node_id, sid) in rt.active_rx_sessions:
                    return
                pairs = self.slotmap.get_data_lc_pairs(
                    duplex=False, direction="ship_to_ship_direct"
                )
                free_pairs = [
                    (ltx, lrx)
                    for ltx, lrx in pairs
                    if rt.lc_use_map.is_lc_free(ltx, tdma_frame + 1)
                ]
                if not free_pairs:
                    return
                pick = int(rt.rng.integers(0, len(free_pairs)))
                lc_tx, lc_rx = free_pairs[pick]
                init_s2s_lid = self._select_initial_data_link_id(rx_event.cqi)
                alloc_s2s = ResourceAllocationMessage(
                    source_id=rt.node_id,
                    dest_id=rx_event.tx_node_id,
                    lc_tx=lc_tx,
                    lc_rx=lc_rx,
                    link_id=init_s2s_lid,
                    tdma_frame_delay=1,
                    session_id=sid,
                    cqi=rx_event.cqi,
                )
                rt.lc_use_map.mark_internal_assigned(
                    lc_tx, tdma_frame + 1, owner_node_id=rx_event.tx_node_id
                )
                rt.active_rx_sessions[(rx_event.tx_node_id, sid)] = VdeTerRxSession(
                    session_id=sid,
                    source_id=rx_event.tx_node_id,
                    dest_id=rt.node_id,
                    link_id=init_s2s_lid,
                    bandwidth_khz=self.config.bandwidth_khz,
                    acm_policy=self.acm_policy,
                    lc_tx=lc_tx,
                    lc_rx=lc_rx,
                    total_expected_bytes=pbytes,
                )
                self.s2s_direct_sessions += 1
                ext_view = self._get_external_view(rt.node_id, ctx)
                self._schedule_rac_item(
                    rt,
                    kind="alloc_4",
                    channel=ChannelId.VDE_TER_UPPER,
                    gslot=ctx.global_slot + 1,
                    link_id=self.rac_link_id,
                    payload={
                        "msg_type": int(VdeTerMessageType.RESOURCE_ALLOCATION),
                        "alloc": alloc_s2s,
                        "dest_node_id": rx_event.tx_node_id,
                        "session_id": sid,
                    },
                    ext_view=ext_view,
                )
            return

        # Resource Allocation #4
        if msg_type == int(VdeTerMessageType.RESOURCE_ALLOCATION) and alloc is not None:
            sid = alloc.session_id
            if meta.get("shore_downlink_init"):
                # Shore announced a Shore -> Ship downlink session (Fig. 35 / Fig. 38 Hop 2)
                rt.lc_use_map.mark_internal_assigned(
                    alloc.lc_tx, tdma_frame + alloc.tdma_frame_delay, owner_node_id=rx_event.tx_node_id
                )
                rt.active_rx_sessions[(rx_event.tx_node_id, sid)] = VdeTerRxSession(
                    session_id=sid,
                    source_id=rx_event.tx_node_id,
                    dest_id=rt.node_id,
                    link_id=alloc.link_id,
                    bandwidth_khz=self.config.bandwidth_khz,
                    acm_policy=self.acm_policy,
                    lc_tx=alloc.lc_tx,
                    lc_rx=alloc.lc_rx,
                    total_expected_bytes=int(meta.get("payload_bytes", 0)) or None,
                )
            else:
                sess = rt.active_tx_sessions.get(sid)
                if sess is not None and not sess.is_finished:
                    sess.on_resource_allocated(alloc, tdma_frame)
                    rt.lc_use_map.mark_internal_assigned(
                        alloc.lc_tx, tdma_frame + alloc.tdma_frame_delay, owner_node_id=rt.node_id
                    )
            return

        # Data fragments (#74 / #75 / #76)
        if msg_type in (
            int(VdeTerMessageType.START_FRAGMENT),
            int(VdeTerMessageType.CONT_FRAGMENT),
            int(VdeTerMessageType.END_FRAGMENT),
        ):
            frag: VdeTerFragment | None = meta.get("fragment")
            sid = int(meta.get("session_id", 0))
            rx_sess = rt.active_rx_sessions.get((rx_event.tx_node_id, sid))
            if frag is not None and rx_sess is not None:
                rx_sess.on_fragment_received(frag, tdma_frame, cqi=rx_event.cqi)
            return

        # ACK/NACK #13 (either short-message #92 ACK or long-session DSCH ACK)
        if msg_type == int(VdeTerMessageType.ACK_NACK):
            if meta.get("is_short_92_ack"):
                sid = int(meta.get("session_id", 0))
                if sid in rt.pending_92_acks:
                    del rt.pending_92_acks[sid]
                    self.short_msg_92_acked += 1
                return

            ack_msg: AckNackMessage | None = meta.get("ack")
            if ack_msg is None:
                return
            sess = rt.active_tx_sessions.get(ack_msg.session_id)
            if sess is None or sess.is_finished:
                return
            prev_acm = sess.acm_changes
            cont_alloc: ResourceAllocationMessage | None = meta.get("continuation_alloc")
            self._ack_received_frames.setdefault((rt.node_id, sess.session_id), set()).add(
                tdma_frame
            )
            sess.on_ack_nack(ack_msg, tdma_frame, continuation_alloc=cont_alloc)
            if sess.acm_changes > prev_acm:
                self.acm_link_changes += sess.acm_changes - prev_acm
            if sess.state == SessionState.COMPLETED:
                self._finalize_completed_tx_session(rt, sess)
            elif sess.state == SessionState.FAILED:
                self._finalize_failed_tx_session(rt, sess)
            elif rt.is_shore and sess.lc_tx is not None and sess.lc_tx in self._shore_lc_book:
                owner, sid_b, lcrx_b, _ = self._shore_lc_book[sess.lc_tx]
                self._shore_lc_book[sess.lc_tx] = (owner, sid_b, lcrx_b, tdma_frame + 1 + 4)

    def _finalize_completed_tx_session(
        self, rt: _VdeTerStationRuntime, sess: VdeTerTxSession
    ) -> None:
        if sess.lc_tx is not None:
            rt.lc_use_map.release_lc(sess.lc_tx)
            if rt.is_shore:
                self._release_shore_lc(sess.lc_tx)
        # If this is Hop 1 of an inside-service-area S2S relay (vessel -> shore -> dest_vessel),
        # end-to-end completion is recorded when Hop 2 (shore -> dest_vessel) completes!
        is_hop1_to_relay = (
            not rt.is_shore
            and sess.dest_id in self._shores
            and sess.original_dest_id != sess.dest_id
        )
        if not is_hop1_to_relay:
            self.long_sessions_completed += 1
            self.long_session_payload_bytes_delivered += sess.total_payload_bytes

    def _finalize_failed_tx_session(
        self, rt: _VdeTerStationRuntime, sess: VdeTerTxSession
    ) -> None:
        if sess.lc_tx is not None:
            rt.lc_use_map.release_lc(sess.lc_tx)
            if rt.is_shore:
                self._release_shore_lc(sess.lc_tx)
        self.long_sessions_failed += 1

    def on_slot_end(self, ctx: SlotContext) -> None:
        """Process ACK/allocation timeouts and missed DSCH #13 detection at end of slot."""
        gslot = ctx.global_slot
        coords = slot_to_tdma_coords(gslot)
        tdma_frame = coords.global_tdma_frame

        for rt in self._stations.values():
            ext_view = self._get_external_view(rt.node_id, ctx)

            # 1) Short message #92 ACK timeouts (retry up to 3 times per § A4-4.21 & § A4-4.27)
            for sid, pending in list(rt.pending_92_acks.items()):
                if gslot >= pending.timeout_global_slot:
                    del rt.pending_92_acks[sid]
                    if pending.request.retransmission_no < VDE_TER_MAX_RETRIES:
                        retry_req = VdeTerShortMessageRequest(
                            msg_type=VdeTerMessageType.SHORT_DATA_ACK,
                            payload_bytes=pending.request.payload_bytes,
                            created_global_slot=gslot + 1,
                            dest_node_id=pending.request.dest_node_id,
                            link_id=pending.request.link_id,
                            session_id=sid,
                            retransmission_no=pending.request.retransmission_no + 1,
                        )
                        rt.short_queue.append(retry_req)
                    else:
                        self.short_msg_92_failed += 1

            # 2) #90 Resource Request timeouts (retry up to 3 times)
            for sess in list(rt.active_tx_sessions.values()):
                if sess.state == SessionState.WAIT_ALLOCATION and sess.req90_last_tx_slot is not None:
                    timeout_slot = (
                        sess.req90_last_tx_slot
                        + rt.current_rac_si_slots
                        + VDE_TER_DEFAULT_ALLOC_WAIT_MARGIN_SLOTS
                    )
                    if gslot >= timeout_slot:
                        if sess.req90_retries < VDE_TER_MAX_RETRIES:
                            sess.req90_retries += 1
                            sess.req90_last_tx_slot = None
                            ch = self._select_vessel_rac_channel(rt, sess.dest_id)
                            self._schedule_rac_item(
                                rt,
                                kind="req_90",
                                channel=ch,
                                gslot=gslot + 1,
                                link_id=self.rac_link_id,
                                payload={
                                    "msg_type": int(VdeTerMessageType.RESOURCE_REQUEST),
                                    "session_id": sess.session_id,
                                    "original_source_id": sess.source_id,
                                    "node_source_id": sess.source_id,
                                    "node_dest_id": sess.dest_id,
                                    "original_dest_id": sess.original_dest_id,
                                    "dest_node_id": sess.dest_id,
                                    "payload_bytes": sess.total_payload_bytes,
                                    "priority": 1,
                                },
                                ext_view=ext_view,
                            )
                        else:
                            sess.state = SessionState.FAILED
                            sess.failure_reason = "aborted_alloc_timeout"
                            self._finalize_failed_tx_session(rt, sess)

            # 3) Missed DSCH #13 detection at TDMA slot 14 (§ A4-4.18)
            if coords.tdma_slot == VDE_TER_MAX_FRAGS_PER_TDMA_FRAME and coords.tdma_channel >= 1:
                for sess in list(rt.active_tx_sessions.values()):
                    if sess.is_finished or sess.lc_rx is None:
                        continue
                    rx_info = self.slotmap.get_lc_info(sess.lc_rx)
                    if rx_info.tdma_channel != coords.tdma_channel:
                        continue
                    active_f = self._tx_active_in_frame.get((rt.node_id, sess.session_id))
                    if active_f == tdma_frame:
                        acked_frames = self._ack_received_frames.get((rt.node_id, sess.session_id), set())
                        if tdma_frame not in acked_frames:
                            sess.on_ack_missed(tdma_frame)
                            if sess.state == SessionState.FAILED:
                                self._finalize_failed_tx_session(rt, sess)

            # Clear minute busy map at minute wrap
            if coords.slot_in_min == SLOTS_PER_FRAME - 1:
                rt.own_vde_busy[ChannelId.VDE_TER_LOWER].clear()
                rt.own_vde_busy[ChannelId.VDE_TER_UPPER].clear()

    def get_slot_occupancy_view(self, node_id: int) -> SlotStateView:
        """Export station's VDE-TER Lower/Upper slot states for cross-layer AIS/ASM/SAT queries."""
        rt = self._stations.get(node_id)
        if rt is None:
            return SlotStateView(node_id=node_id)
        states: dict[ChannelId, dict[int, SlotState]] = {}
        for ch in VDE_TER_CHANNELS:
            states[ch] = {s: SlotState.INTERNAL_TX for s in rt.own_vde_busy[ch]}
        return SlotStateView(node_id=node_id, states_by_channel=states)


def run_vde_ter_standalone_simulation(
    vessels: Sequence[VesselNode],
    shore_stations: Sequence[ShoreStation] = (),
    *,
    duration_frames: int = 1,
    config: VdeTerEngineConfig | None = None,
    short_messages: Sequence[tuple[int, VdeTerShortMessageRequest]] = (),
    long_sessions: Sequence[tuple[int, VdeTerLongSessionRequest]] = (),
    engine: VdeTerProtocolEngine | None = None,
    external_slot_view_provider: Callable[[int], SlotStateView | None] | None = None,
) -> VdeTerSimulationSummary:
    """Run a deterministic vectorized standalone VDE-TER simulation for duration_frames minutes."""
    if duration_frames <= 0:
        raise ValueError(f"duration_frames must be positive, got {duration_frames}")

    cfg = config if config is not None else VdeTerEngineConfig()
    if engine is None:
        engine = VdeTerProtocolEngine(
            vessels,
            shore_stations,
            config=cfg,
            external_slot_view_provider=external_slot_view_provider,
        )

    for node_id, sreq in short_messages:
        engine.enqueue_short_message(node_id, sreq)
    for node_id, lreq in long_sessions:
        engine.enqueue_long_session(node_id, lreq)

    all_ids = list(engine._stations.keys())
    id_to_idx = {nid: idx for idx, nid in enumerate(all_ids)}
    phy_rng = np.random.default_rng(cfg.seed + 7919)

    clock = SimClock()
    total_slots = duration_frames * SLOTS_PER_FRAME

    for _ in range(total_slots):
        ref = clock.now()
        ctx = SlotContext(
            frame=ref.frame,
            slot=ref.slot,
            global_slot=ref.global_slot,
            time_s=ref.time_s,
            coupled_mode=False,
        )
        proposals = engine.on_slot_start(ctx)

        if proposals:
            for p in proposals:
                engine.on_tx_granted(p, ctx)

            by_ch: dict[ChannelId, list[TxProposal]] = {}
            for p in proposals:
                by_ch.setdefault(p.channel, []).append(p)

            n_all = len(all_ids)
            all_lats = np.array([engine._stations[nid].position.lat_deg for nid in all_ids])
            all_lons = np.array([engine._stations[nid].position.lon_deg for nid in all_ids])
            all_heights = np.array([engine._stations[nid].antenna_height_m for nid in all_ids])

            for ch, ch_props in by_ch.items():
                n_tx = len(ch_props)
                freq_mhz = CHANNEL_SPECS[ch].center_freq_mhz
                tx_lats = np.array([engine._stations[p.node_id].position.lat_deg for p in ch_props])
                tx_lons = np.array([engine._stations[p.node_id].position.lon_deg for p in ch_props])
                tx_heights = np.array(
                    [engine._stations[p.node_id].antenna_height_m for p in ch_props]
                )
                tx_dbm = np.array(
                    [10.0 * np.log10(max(1e-6, p.power_w)) + 30.0 for p in ch_props],
                    dtype=np.float64,
                )
                link_ids = [
                    p.link_id if p.link_id is not None else engine.rac_link_id for p in ch_props
                ]

                dist_km = haversine_distance_matrix_km(tx_lats, tx_lons, all_lats, all_lons)
                rx_powers = np.full((n_tx, n_all), -np.inf, dtype=np.float64)

                # Vectorized path loss grouped by unique (h_tx, h_rx) pairs
                for i in range(n_tx):
                    h_tx_i = float(tx_heights[i])
                    pl_row = np.empty(n_all, dtype=np.float64)
                    for h_rx_val in np.unique(all_heights):
                        mask = all_heights == h_rx_val
                        pl_row[mask] = terrestrial_path_loss_db(
                            dist_km[i, mask],
                            freq_mhz,
                            h_tx_m=h_tx_i,
                            h_rx_m=float(h_rx_val),
                            model=cfg.propagation_model,
                        )
                    # +2 dBi TX + 2 dBi RX terrestrial antenna gains (M.2092-2 § A2-1.2.10)
                    rx_powers[i, :] = tx_dbm[i] + 4.0 - pl_row
                    rx_powers[i, id_to_idx[ch_props[i].node_id]] = -np.inf

                # Half-duplex blind spot: stations transmitting on any channel in this slot cannot RX
                for p_any in proposals:
                    rx_powers[:, id_to_idx[p_any.node_id]] = -np.inf

                res = evaluate_vdes_reception(
                    rx_powers,
                    noise_density_dbm_hz=cfg.noise_density_dbm_hz,
                    link_ids=link_ids,
                    per_model=cfg.per_model,
                    rng=phy_rng,
                )

                for i, p in enumerate(ch_props):
                    dest = p.dest_node_id
                    if dest is not None and dest != 0 and dest in id_to_idx:
                        rx_indices = [id_to_idx[dest]]
                        # Also allow other stations to overhear #4 / #13 for LC use map (§ A4-4.24)
                        if p.payload_meta.get("alloc") is not None or p.payload_meta.get(
                            "continuation_alloc"
                        ) is not None:
                            rx_indices = [j for j in range(n_all) if j != id_to_idx[p.node_id]]
                    else:
                        rx_indices = [j for j in range(n_all) if j != id_to_idx[p.node_id]]

                    for j in rx_indices:
                        if not np.isfinite(rx_powers[i, j]):
                            continue
                        ev = RxBurstEvent(
                            rx_node_id=all_ids[j],
                            tx_node_id=p.node_id,
                            subsystem=SubsystemType.VDE_TER,
                            channel=ch,
                            global_slot=ref.global_slot,
                            rx_power_dbm=float(rx_powers[i, j]),
                            sinr_db=float(res.sinr_db[i, j]),
                            c_n0_i0_db_hz=float(res.c_n0_i0_db_hz[i, j]),
                            cqi=int(res.cqi[i, j]),
                            per=float(res.per[i, j]),
                            decoded_ok=bool(res.decoded_ok[i, j]),
                            collision=bool(res.collision[i, j]),
                            captured=bool(res.captured[i, j]),
                            link_id=link_ids[i],
                            payload_meta=p.payload_meta,
                        )
                        engine.on_rx_burst(ev, ctx)

        engine.on_slot_end(ctx)
        clock.advance(1)

    total_92 = engine.short_msg_92_acked + engine.short_msg_92_failed
    short_92_pdr = engine.short_msg_92_acked / total_92 if total_92 > 0 else 1.0
    pdr = engine.rx_decoded / engine.rx_attempts if engine.rx_attempts > 0 else 1.0
    duration_s = total_slots * SLOT_DURATION_S
    eff_kbps = (engine.long_session_payload_bytes_delivered * 8.0 / duration_s) / 1000.0

    return VdeTerSimulationSummary(
        duration_frames=duration_frames,
        total_slots=total_slots,
        num_vessels=len(vessels),
        num_shore_stations=len(shore_stations),
        total_tx_bursts=engine.total_tx_bursts,
        bbsc_tx_count=engine.bbsc_tx_count,
        rac_tx_count=engine.rac_tx_count,
        asc_tx_count=engine.asc_tx_count,
        dc_tx_count=engine.dc_tx_count,
        dsch_tx_count=engine.dsch_tx_count,
        borrowed_lc_rac_tx_count=engine.borrowed_lc_rac_tx_count,
        short_msg_92_acked=engine.short_msg_92_acked,
        short_msg_92_failed=engine.short_msg_92_failed,
        short_msg_92_pdr=short_92_pdr,
        short_msg_93_tx=engine.short_msg_93_tx,
        short_msg_93_decoded=engine.short_msg_93_decoded,
        long_sessions_completed=engine.long_sessions_completed,
        long_sessions_failed=engine.long_sessions_failed,
        long_session_payload_bytes_delivered=engine.long_session_payload_bytes_delivered,
        effective_throughput_kbps=eff_kbps,
        s2s_shore_relayed_sessions=engine.s2s_shore_relayed_sessions,
        s2s_direct_sessions=engine.s2s_direct_sessions,
        acm_link_changes=engine.acm_link_changes,
        total_rx_attempts=engine.rx_attempts,
        total_rx_decoded=engine.rx_decoded,
        total_rx_collisions=engine.rx_collisions,
        total_rx_captured=engine.rx_captured,
        pdr=pdr,
        preempted_count=engine.preempted_count,
    )
