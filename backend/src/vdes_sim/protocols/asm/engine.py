"""ASM ProtocolEngine implementation and standalone simulation wrapper (ITU-R M.2092-2 Annex 3).

Integrates:
- Dual-channel ASM1 (161.950 MHz) / ASM2 (162.000 MHz) alternation & same-channel MITDMA / ACK
- Link IDs 1–7 (including Link ID 4 satellite 8.0 ms guard time & mandatory Link ID 5 ACK / Msg 7)
- 5-level AIS-protection candidate slot selection (SI=235, >=8 candidates, cross-layer AIS/VDE view)
- p-persistent RATDMA (Table 19, Fig. 17)
- MITDMA <= 15-block chaining, last-3-block ACK announcement & Block-0-forced selective retransmit
- Per-channel 50 new + 22 retx slots/min rate limiting & Table 21 1x/2x/3x Mandatory Quiet Time
- Vectorized PHY reception via Phase 1 `evaluate_vdes_reception` & `terrestrial_path_loss_db`
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from vdes_sim.core.clock import SimClock
from vdes_sim.core.constants import (
    ASM_SELECTION_INTERVAL_SLOTS,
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
    SlotStateView,
    SubsystemType,
    TxPriority,
    TxProposal,
)
from vdes_sim.phy.geometry import haversine_distance_matrix_km
from vdes_sim.phy.link_budget import terrestrial_path_loss_db
from vdes_sim.phy.medium import evaluate_vdes_reception
from vdes_sim.plugins.base import ProtocolEngine
from vdes_sim.protocols.asm.mitdma import (
    MitdmaChainSession,
    MitdmaCommState,
    MitdmaReceiverSession,
    segment_payload_into_mitdma_blocks,
)
from vdes_sim.protocols.asm.ratdma import AsmRatdmaController
from vdes_sim.protocols.asm.rate_control import ASM_MAX_RETRANSMISSIONS, AsmRateController
from vdes_sim.protocols.asm.slot_selection import (
    ASM_ACK_LINK_ID,
    ASM_CHANNELS,
    ASM_DLM_LINK_ID,
    AsmFatdmaReservation,
    AsmFrameMap,
    AsmMessageType,
    opposite_asm_channel,
    select_single_packet_link_id,
)

# Normative ASM defaults (ITU-R M.2092-2 Table 15, § A3-4.5.7.6)
ASM_DEFAULT_TX_POWER_HIGH_W: float = 12.5
ASM_DEFAULT_TX_POWER_LOW_W: float = 1.0
ASM_ADDRESSED_MSG4_ACK_WAIT_SLOTS: int = ASM_SELECTION_INTERVAL_SLOTS + 30


@dataclass(slots=True)
class AsmEngineConfig:
    """Configuration options for the standalone or coupled ASM protocol engine."""

    seed: int = 42
    skip_init_listen: bool = False
    use_fec: bool = True
    tx_power_w: float = ASM_DEFAULT_TX_POWER_HIGH_W
    propagation_model: str = "maritime_two_ray"
    per_model: PerModelType = PerModelType.SIGMOID
    noise_density_dbm_hz: float = SHIP_N0_PLUS_I0_DBM_HZ
    kinematics_step_slots: int = 38


@dataclass(slots=True)
class AsmMessageRequest:
    """Application-layer ASM transmission request submitted to a station's queue."""

    msg_type: AsmMessageType
    payload_bits: int
    created_global_slot: int
    dest_node_id: int | None = None
    priority: int = 2
    use_fec: bool = True
    satellite: bool = False
    channel: ChannelId | None = None
    session_id: int | None = None
    retries_done: int = 0
    retransmit: bool = False


@dataclass(slots=True)
class _PendingMsg4Ack:
    request: AsmMessageRequest
    session_id: int
    channel: ChannelId
    link_id: int
    num_slots: int
    timeout_global_slot: int


@dataclass(slots=True)
class _PendingRatdmaAckTx:
    dest_node_id: int
    session_id: int
    channel: ChannelId
    cqi: int
    controller: AsmRatdmaController
    started: bool = False


@dataclass(slots=True)
class _AsmStationRuntime:
    node_id: int
    position: GeoPoint
    antenna_height_m: float
    tx_power_w: float
    is_shore: bool
    frame_map: AsmFrameMap
    rate_ctrl: AsmRateController
    ratdma: AsmRatdmaController
    rng: np.random.Generator
    init_end_global_slot: int = 0
    next_alt_channel: ChannelId = ChannelId.ASM1
    next_session_id: int = 1
    tx_lock_until_slot: int = -1
    queue: list[AsmMessageRequest] = field(default_factory=list)
    active_non_mitdma: tuple[AsmMessageRequest, ChannelId, int, int] | None = None
    active_mitdma: MitdmaChainSession | None = None
    pending_msg4_acks: dict[int, _PendingMsg4Ack] = field(default_factory=dict)
    mitdma_receivers: dict[tuple[int, int], MitdmaReceiverSession] = field(default_factory=dict)
    pending_msg4_ack_txs: list[_PendingRatdmaAckTx] = field(default_factory=list)
    fatdma_reservations: list[AsmFatdmaReservation] = field(default_factory=list)
    next_msg7_slot: int = 120


@dataclass(frozen=True, slots=True)
class AsmSimulationSummary:
    """Deterministic aggregated metrics from a standalone ASM simulation run."""

    duration_frames: int
    total_slots: int
    num_vessels: int
    num_shore_stations: int
    total_tx_bursts: int
    non_mitdma_tx_bursts: int
    mitdma_tx_bursts: int
    ack_tx_count: int
    msg7_tx_count: int
    link_id_4_sat_tx_count: int
    total_rx_attempts: int
    total_rx_decoded: int
    total_rx_collisions: int
    total_rx_captured: int
    pdr: float
    channel_load_asm1: float
    channel_load_asm2: float
    addressed_messages_acked: int
    addressed_messages_failed: int
    quiet_time_triggers: int
    rate_limit_blocks: int
    preempted_count: int


class AsmProtocolEngine(ProtocolEngine):
    """ITU-R M.2092-2 Annex 3 ASM Protocol Engine implementing the unified ProtocolEngine ABC."""

    def __init__(
        self,
        vessels: Sequence[VesselNode],
        shore_stations: Sequence[ShoreStation] = (),
        *,
        config: AsmEngineConfig | None = None,
        external_slot_view_provider: Callable[[int], SlotStateView | None] | None = None,
    ) -> None:
        self.config: AsmEngineConfig = config if config is not None else AsmEngineConfig()
        self.rng: np.random.Generator = np.random.default_rng(self.config.seed)
        self._external_view_provider = external_slot_view_provider

        self._stations: dict[int, _AsmStationRuntime] = {}
        self._vessels: dict[int, VesselNode] = {}
        init_end = 0 if self.config.skip_init_listen else SLOTS_PER_FRAME

        for v in vessels:
            child_rng = np.random.default_rng(int(self.rng.integers(0, 2**31 - 1)))
            self._vessels[v.node_id] = v
            self._stations[v.node_id] = _AsmStationRuntime(
                node_id=v.node_id,
                position=v.position,
                antenna_height_m=v.antenna_height_m,
                tx_power_w=self.config.tx_power_w,
                is_shore=False,
                frame_map=AsmFrameMap(),
                rate_ctrl=AsmRateController(),
                ratdma=AsmRatdmaController(v.node_id, rng=child_rng),
                rng=child_rng,
                init_end_global_slot=init_end,
            )

        for st in shore_stations:
            child_rng = np.random.default_rng(int(self.rng.integers(0, 2**31 - 1)))
            self._stations[st.node_id] = _AsmStationRuntime(
                node_id=st.node_id,
                position=st.position,
                antenna_height_m=st.antenna_height_m,
                tx_power_w=st.tx_power_w,
                is_shore=True,
                frame_map=AsmFrameMap(),
                rate_ctrl=AsmRateController(),
                ratdma=AsmRatdmaController(st.node_id, rng=child_rng),
                rng=child_rng,
                init_end_global_slot=0,
            )
            # Pre-register shore coordinates in mobile maps (representing AIS Msg 4 reception)
            for rt in self._stations.values():
                if not rt.is_shore:
                    rt.frame_map.register_shore_position(st.node_id, st.position, global_slot=0)

        # Telemetry counters
        self.total_tx_bursts: int = 0
        self.non_mitdma_tx_bursts: int = 0
        self.mitdma_tx_bursts: int = 0
        self.ack_tx_count: int = 0
        self.msg7_tx_count: int = 0
        self.link_id_4_sat_tx_count: int = 0
        self.addressed_messages_acked: int = 0
        self.addressed_messages_failed: int = 0
        self.preempted_count: int = 0
        self.rx_attempts: int = 0
        self.rx_decoded: int = 0
        self.rx_collisions: int = 0
        self.rx_captured: int = 0
        self._busy_slots_asm1: set[int] = set()
        self._busy_slots_asm2: set[int] = set()
        self._last_global_slot: int = 0

    @property
    def subsystem(self) -> SubsystemType:
        return SubsystemType.ASM

    def add_fatdma_reservation(self, reservation: AsmFatdmaReservation) -> None:
        """Attach an ASM Msg 7 FATDMA reservation to a shore station."""
        rt = self._stations.get(reservation.base_node_id)
        if rt is None or not rt.is_shore:
            raise KeyError(f"Shore station {reservation.base_node_id} not registered")
        rt.fatdma_reservations.append(reservation)

    def enqueue_message(self, node_id: int, request: AsmMessageRequest) -> bool:
        """Enqueue an ASM transmission request for node_id (priority + FIFO per § A3-5.2)."""
        rt = self._stations.get(node_id)
        if rt is None:
            return False
        if request.session_id is None:
            request.session_id = rt.next_session_id
            rt.next_session_id = (rt.next_session_id % 63) + 1  # 6-bit Session ID (1..63)
        rt.queue.append(request)
        return True

    def _get_external_view(self, node_id: int, ctx: SlotContext) -> SlotStateView | None:
        if ctx.shared_ledger is not None and hasattr(ctx.shared_ledger, "get_view"):
            return ctx.shared_ledger.get_view(node_id)
        if self._external_view_provider is not None:
            return self._external_view_provider(node_id)
        return None

    def _choose_channel(self, rt: _AsmStationRuntime, preferred: ChannelId | None) -> ChannelId:
        if preferred in ASM_CHANNELS:
            return preferred
        ch = rt.next_alt_channel
        rt.next_alt_channel = opposite_asm_channel(ch)
        return ch

    def _activate_next_queued_request(
        self,
        rt: _AsmStationRuntime,
        gslot: int,
        ext_view: SlotStateView | None,
    ) -> None:
        if rt.active_non_mitdma is not None or rt.active_mitdma is not None:
            return
        if not rt.queue or rt.rate_ctrl.is_in_quiet_time(gslot):
            return

        # Priority order (lower number = higher priority), FIFO within same priority (§ A3-5.2)
        rt.queue.sort(key=lambda r: (r.priority, r.created_global_slot))
        # Pick earliest eligible message whose created_global_slot <= gslot
        pick_idx: int | None = None
        for idx, req in enumerate(rt.queue):
            if req.created_global_slot <= gslot:
                pick_idx = idx
                break
        if pick_idx is None:
            return

        req = rt.queue.pop(pick_idx)
        ch = self._choose_channel(rt, req.channel)
        use_fec = req.use_fec and self.config.use_fec

        # Decide whether MITDMA chaining is needed (§ A3-6.4)
        single_lid: int | None = None
        if req.msg_type not in (
            AsmMessageType.SCHEDULED_BROADCAST,
            AsmMessageType.SCHEDULED_ADDRESSED,
        ):
            single_lid = select_single_packet_link_id(
                req.payload_bits, req.msg_type, use_fec=use_fec, satellite=req.satellite
            )

        if single_lid is None and not req.satellite:
            addressed = req.msg_type in (
                AsmMessageType.SCHEDULED_ADDRESSED,
                AsmMessageType.ADDRESSED,
            )
            blocks = segment_payload_into_mitdma_blocks(
                req.payload_bits, addressed=addressed, use_fec=use_fec
            )
            total_slots = sum(b.num_slots for b in blocks)
            if not rt.is_shore and not rt.rate_ctrl.can_transmit_new(ch, total_slots, gslot):
                rt.queue.insert(0, req)
                return
            rt.active_mitdma = MitdmaChainSession(
                source_id=rt.node_id,
                dest_id=req.dest_node_id,
                session_id=req.session_id if req.session_id is not None else 1,
                channel=ch,
                blocks=blocks,
                addressed=addressed,
                rng=rt.rng,
            )
            return

        if single_lid is None:
            # Satellite payload exceeded Link ID 4 single-packet max (864/832 bits)
            return

        num_slots = LINK_ID_SPECS[single_lid].burst_slots
        if not rt.is_shore:
            if req.retransmit:
                if not rt.rate_ctrl.can_transmit_retransmit(ch, num_slots, gslot):
                    self.addressed_messages_failed += 1
                    return
            elif not rt.rate_ctrl.can_transmit_new(ch, num_slots, gslot):
                rt.queue.insert(0, req)
                return

        started = rt.ratdma.begin(
            ch,
            num_slots=num_slots,
            current_global_slot=gslot,
            frame_map=rt.frame_map,
            external_view=ext_view,
        )
        if not started:
            # Insufficient <8 candidates -> reschedule next slot (Fig. 16)
            req.channel = ch
            rt.queue.insert(0, req)
            return
        rt.active_non_mitdma = (req, ch, single_lid, num_slots)

    def on_slot_start(self, ctx: SlotContext) -> list[TxProposal]:
        """Generate ASM TxProposals for all managed stations at ctx.global_slot."""
        gslot = ctx.global_slot
        self._last_global_slot = gslot
        proposals: list[TxProposal] = []

        # Periodic vessel kinematics update
        if gslot > 0 and (gslot % self.config.kinematics_step_slots == 0):
            dt_s = self.config.kinematics_step_slots * SLOT_DURATION_S
            for nid, v in self._vessels.items():
                v.step_kinematics(dt_s)
                self._stations[nid].position = v.position

        for rt in self._stations.values():
            if gslot < rt.init_end_global_slot or gslot < rt.tx_lock_until_slot:
                continue
            ext_view = self._get_external_view(rt.node_id, ctx)

            # 1) Check Msg 4 addressed ACK timeouts (retransmit up to 3 times via 22-slot retx cap)
            for sid, pending in list(rt.pending_msg4_acks.items()):
                if gslot >= pending.timeout_global_slot:
                    del rt.pending_msg4_acks[sid]
                    if pending.request.retries_done < ASM_MAX_RETRANSMISSIONS:
                        retry = AsmMessageRequest(
                            msg_type=pending.request.msg_type,
                            payload_bits=pending.request.payload_bits,
                            created_global_slot=gslot,
                            dest_node_id=pending.request.dest_node_id,
                            priority=pending.request.priority,
                            use_fec=pending.request.use_fec,
                            satellite=pending.request.satellite,
                            channel=pending.channel,
                            session_id=pending.session_id,
                            retries_done=pending.request.retries_done + 1,
                            retransmit=True,
                        )
                        rt.queue.append(retry)
                    else:
                        self.addressed_messages_failed += 1

            emitted = False

            # 2) Highest priority: scheduled MITDMA Msg 5 ACK at exact pre-announced ACK slot
            for key, rx_sess in list(rt.mitdma_receivers.items()):
                ack_ev = rx_sess.step_slot(gslot)
                if ack_ev is not None:
                    proposals.append(
                        TxProposal(
                            node_id=rt.node_id,
                            subsystem=SubsystemType.ASM,
                            channel=ack_ev.channel,
                            start_global_slot=gslot,
                            num_slots=1,
                            power_w=rt.tx_power_w,
                            priority=TxPriority.ASM,
                            link_id=ASM_ACK_LINK_ID,
                            payload_bits=103,
                            dest_node_id=ack_ev.dest_source_id,
                            payload_meta={
                                "msg_type": int(AsmMessageType.ACK),
                                "session_id": ack_ev.session_id,
                                "dest_node_id": ack_ev.dest_source_id,
                                "ack_nack_mask": ack_ev.ack_nack_mask,
                                "cqi": ack_ev.cqi,
                                "is_mitdma_ack": True,
                            },
                        )
                    )
                    if rx_sess.is_complete:
                        del rt.mitdma_receivers[key]
                    emitted = True
                    break

            # 3) Next: RATDMA Msg 5 ACK for received Msg 4 (same channel, Link ID 5)
            if not emitted and rt.pending_msg4_ack_txs:
                ack_tx = rt.pending_msg4_ack_txs[0]
                if not ack_tx.started:
                    ack_tx.started = ack_tx.controller.begin(
                        ack_tx.channel,
                        num_slots=1,
                        current_global_slot=gslot,
                        frame_map=rt.frame_map,
                        external_view=ext_view,
                    )
                if ack_tx.started:
                    dec = ack_tx.controller.step_slot(gslot, rt.frame_map, external_view=ext_view)
                    if dec is not None and dec.reschedule_required:
                        ack_tx.started = False
                    elif dec is not None and dec.transmitted:
                        rt.pending_msg4_ack_txs.pop(0)
                        proposals.append(
                            TxProposal(
                                node_id=rt.node_id,
                                subsystem=SubsystemType.ASM,
                                channel=ack_tx.channel,
                                start_global_slot=gslot,
                                num_slots=1,
                                power_w=rt.tx_power_w,
                                priority=TxPriority.ASM,
                                link_id=ASM_ACK_LINK_ID,
                                payload_bits=103,
                                dest_node_id=ack_tx.dest_node_id,
                                payload_meta={
                                    "msg_type": int(AsmMessageType.ACK),
                                    "session_id": ack_tx.session_id,
                                    "dest_node_id": ack_tx.dest_node_id,
                                    "ack_nack_mask": 0,
                                    "cqi": ack_tx.cqi,
                                    "is_mitdma_ack": False,
                                },
                            )
                        )
                        emitted = True

            # 4) Shore station periodic Msg 7 FATDMA DLM broadcast (Link ID 5, Table 33)
            if not emitted and rt.is_shore and rt.fatdma_reservations and gslot >= rt.next_msg7_slot:
                rt.next_msg7_slot = gslot + SLOTS_PER_FRAME
                res = rt.fatdma_reservations[0]
                ch = res.channel if res.channel in ASM_CHANNELS else ChannelId.ASM1
                proposals.append(
                    TxProposal(
                        node_id=rt.node_id,
                        subsystem=SubsystemType.ASM,
                        channel=ch,
                        start_global_slot=gslot,
                        num_slots=1,
                        power_w=rt.tx_power_w,
                        priority=TxPriority.ASM,
                        link_id=ASM_DLM_LINK_ID,
                        payload_bits=256,
                        payload_meta={
                            "msg_type": int(AsmMessageType.DLM),
                            "fatdma_reservations": list(rt.fatdma_reservations),
                        },
                    )
                )
                emitted = True

            if emitted:
                continue

            # 5) Activate queued request if transceiver idle & out of quiet time
            self._activate_next_queued_request(rt, gslot, ext_view)

            # 6) Step active MITDMA chain
            if rt.active_mitdma is not None:
                mev = rt.active_mitdma.step_slot(
                    gslot,
                    frame_map=rt.frame_map,
                    rate_controller=rt.rate_ctrl,
                    external_view=ext_view,
                )
                if mev is not None:
                    msg_type = (
                        AsmMessageType.SCHEDULED_ADDRESSED
                        if rt.active_mitdma.addressed
                        else AsmMessageType.SCHEDULED_BROADCAST
                    )
                    proposals.append(
                        TxProposal(
                            node_id=rt.node_id,
                            subsystem=SubsystemType.ASM,
                            channel=mev.channel,
                            start_global_slot=gslot,
                            num_slots=mev.num_slots,
                            power_w=rt.tx_power_w,
                            priority=TxPriority.ASM,
                            link_id=mev.link_id,
                            payload_bits=mev.payload_bits,
                            dest_node_id=mev.dest_id,
                            payload_meta={
                                "msg_type": int(msg_type),
                                "session_id": mev.session_id,
                                "dest_node_id": mev.dest_id,
                                "block_id": mev.block_id,
                                "comm_state": mev.comm_state,
                                "retransmit_flag": mev.retransmit_flag,
                                "is_mitdma": True,
                            },
                        )
                    )
                if rt.active_mitdma.is_complete:
                    if rt.active_mitdma.addressed:
                        if rt.active_mitdma.succeeded:
                            self.addressed_messages_acked += 1
                        else:
                            self.addressed_messages_failed += 1
                    rt.active_mitdma = None
                continue

            # 7) Step active Non-MITDMA RATDMA packet
            if rt.active_non_mitdma is not None:
                req, ch, lid, num_slots = rt.active_non_mitdma
                dec = rt.ratdma.step_slot(gslot, rt.frame_map, external_view=ext_view)
                if dec is not None and dec.reschedule_required:
                    rt.active_non_mitdma = None
                    req.channel = ch
                    rt.queue.insert(0, req)
                elif dec is not None and dec.transmitted:
                    rt.active_non_mitdma = None
                    if not rt.is_shore:
                        if req.retransmit:
                            rt.rate_ctrl.record_retx_tx(ch, num_slots, gslot)
                        else:
                            rt.rate_ctrl.record_new_tx(ch, num_slots, gslot)
                        load = rt.frame_map.channel_load_ratio(ch, gslot)
                        rt.rate_ctrl.start_quiet_time(
                            tx_slots=num_slots,
                            channel_load_ratio=load,
                            completion_global_slot=gslot + num_slots - 1,
                        )
                    if req.msg_type == AsmMessageType.ADDRESSED and req.dest_node_id is not None:
                        sid = req.session_id if req.session_id is not None else 1
                        rt.pending_msg4_acks[sid] = _PendingMsg4Ack(
                            request=req,
                            session_id=sid,
                            channel=ch,
                            link_id=lid,
                            num_slots=num_slots,
                            timeout_global_slot=gslot + num_slots + ASM_ADDRESSED_MSG4_ACK_WAIT_SLOTS,
                        )
                    proposals.append(
                        TxProposal(
                            node_id=rt.node_id,
                            subsystem=SubsystemType.ASM,
                            channel=ch,
                            start_global_slot=gslot,
                            num_slots=num_slots,
                            power_w=rt.tx_power_w,
                            priority=TxPriority.ASM,
                            link_id=lid,
                            payload_bits=req.payload_bits,
                            dest_node_id=req.dest_node_id,
                            payload_meta={
                                "msg_type": int(req.msg_type),
                                "session_id": req.session_id,
                                "dest_node_id": req.dest_node_id,
                                "retransmit_flag": req.retransmit,
                                "is_mitdma": False,
                                "satellite": req.satellite,
                            },
                        )
                    )

        return proposals

    def on_tx_granted(self, proposal: TxProposal, ctx: SlotContext) -> None:
        """Record granted ASM transmission and lock transmitter for multi-slot bursts."""
        self.total_tx_bursts += 1
        meta = proposal.payload_meta
        msg_type = meta.get("msg_type")
        if msg_type == int(AsmMessageType.ACK):
            self.ack_tx_count += 1
        elif msg_type == int(AsmMessageType.DLM):
            self.msg7_tx_count += 1
        elif meta.get("is_mitdma"):
            self.mitdma_tx_bursts += 1
        else:
            self.non_mitdma_tx_bursts += 1

        if proposal.link_id == 4:
            self.link_id_4_sat_tx_count += 1

        if proposal.channel == ChannelId.ASM1:
            for off in range(proposal.num_slots):
                self._busy_slots_asm1.add(ctx.global_slot + off)
        elif proposal.channel == ChannelId.ASM2:
            for off in range(proposal.num_slots):
                self._busy_slots_asm2.add(ctx.global_slot + off)

        rt = self._stations.get(proposal.node_id)
        if rt is not None:
            rt.frame_map.record_detected_activity(
                proposal.channel, ctx.global_slot, num_slots=proposal.num_slots
            )
            rt.frame_map.mark_internal(
                proposal.channel,
                ctx.global_slot % SLOTS_PER_FRAME,
                proposal.node_id,
                ctx.global_slot,
                num_slots=proposal.num_slots,
                duration_slots=proposal.num_slots,
            )
            if proposal.num_slots > 1:
                rt.tx_lock_until_slot = ctx.global_slot + proposal.num_slots

    def on_tx_preempted(
        self, proposal: TxProposal, reason: PreemptReason, ctx: SlotContext
    ) -> None:
        """Record ASM transmission preemption (e.g., preempted by P1 AIS in coupled mode)."""
        _ = (proposal, reason, ctx)
        self.preempted_count += 1

    def on_rx_burst(self, rx_event: RxBurstEvent, ctx: SlotContext) -> None:
        """Deliver received ASM PHY burst to station frame map, MITDMA & ACK handlers."""
        self.rx_attempts += 1
        if rx_event.collision:
            self.rx_collisions += 1
        if rx_event.captured:
            self.rx_captured += 1

        rt = self._stations.get(rx_event.rx_node_id)
        num_slots = (
            LINK_ID_SPECS[rx_event.link_id].burst_slots
            if rx_event.link_id in LINK_ID_SPECS
            else 1
        )
        if rt is not None and rx_event.channel in ASM_CHANNELS:
            rt.frame_map.record_detected_activity(
                rx_event.channel, rx_event.global_slot, num_slots=num_slots
            )

        if not rx_event.decoded_ok:
            return

        self.rx_decoded += 1
        if rt is None:
            return
        meta = rx_event.payload_meta
        msg_type = meta.get("msg_type")
        slot = rx_event.global_slot % SLOTS_PER_FRAME

        # Mark externally allocated slots & notify active RATDMA for Fig. 17 complement
        rt.frame_map.mark_external_allocated(
            rx_event.channel,
            slot,
            owner_id=rx_event.tx_node_id,
            global_slot=rx_event.global_slot,
            num_slots=num_slots,
        )
        ext_view = self._get_external_view(rt.node_id, ctx)
        rt.ratdma.on_external_slot_allocated(
            rx_event.channel,
            rx_event.global_slot,
            current_global_slot=ctx.global_slot,
            frame_map=rt.frame_map,
            external_view=ext_view,
            allocated_num_slots=num_slots,
        )

        # External MITDMA pre-reservations must be marked UNAVAILABLE (§ A3-4.5.7.2)
        comm_state: MitdmaCommState | None = meta.get("comm_state")
        if comm_state is not None:
            for res_gslot, res_ns in comm_state.resolve_reservations(rx_event.global_slot):
                rt.frame_map.mark_unavailable(
                    rx_event.channel,
                    res_gslot % SLOTS_PER_FRAME,
                    rx_event.global_slot,
                    owner_id=rx_event.tx_node_id,
                    num_slots=res_ns,
                )

        # Msg 7 FATDMA reservation processing (Table 33)
        if msg_type == int(AsmMessageType.DLM):
            for res in meta.get("fatdma_reservations", ()):
                rt.frame_map.apply_fatdma_msg7(res, rx_event.global_slot, rt.position)
            return

        dest_id = meta.get("dest_node_id")
        if dest_id is not None and dest_id != rt.node_id:
            return

        # Msg 5 ACK processing (for both MITDMA Msg 3 and RATDMA Msg 4)
        if msg_type == int(AsmMessageType.ACK):
            sid = int(meta.get("session_id", 0))
            if (
                meta.get("is_mitdma_ack")
                and rt.active_mitdma is not None
                and rt.active_mitdma.session_id == sid
            ):
                load = rt.frame_map.channel_load_ratio(rx_event.channel, ctx.global_slot)
                rt.active_mitdma.on_ack_received(
                    int(meta.get("ack_nack_mask", 0)),
                    global_slot=ctx.global_slot,
                    rate_controller=rt.rate_ctrl,
                    channel_load_ratio=load,
                )
                if rt.active_mitdma.is_complete:
                    if rt.active_mitdma.succeeded:
                        self.addressed_messages_acked += 1
                    else:
                        self.addressed_messages_failed += 1
                    rt.active_mitdma = None
            elif sid in rt.pending_msg4_acks:
                del rt.pending_msg4_acks[sid]
                self.addressed_messages_acked += 1
            return

        # Addressed Msg 4 -> queue Msg 5 ACK (Link ID 5, same channel) via RATDMA (§ A3-7.7)
        if msg_type == int(AsmMessageType.ADDRESSED):
            sid = int(meta.get("session_id", 0))
            rt.pending_msg4_ack_txs.append(
                _PendingRatdmaAckTx(
                    dest_node_id=rx_event.tx_node_id,
                    session_id=sid,
                    channel=rx_event.channel,
                    cqi=rx_event.cqi,
                    controller=AsmRatdmaController(rt.node_id, rng=rt.rng),
                )
            )
            return

        # Scheduled Addressed MITDMA Msg 3 -> update receiver session & schedule Msg 5 ACK
        if msg_type == int(AsmMessageType.SCHEDULED_ADDRESSED) and comm_state is not None:
            sid = int(meta.get("session_id", 0))
            key = (rx_event.tx_node_id, sid)
            rx_sess = rt.mitdma_receivers.get(key)
            if rx_sess is None:
                rx_sess = MitdmaReceiverSession(
                    rx_node_id=rt.node_id,
                    source_id=rx_event.tx_node_id,
                    session_id=sid,
                    channel=rx_event.channel,
                )
                rt.mitdma_receivers[key] = rx_sess
            rx_sess.on_block_received(
                block_id=int(meta.get("block_id", comm_state.block_id)),
                comm_state=comm_state,
                global_slot=rx_event.global_slot,
                retransmit_flag=bool(meta.get("retransmit_flag", False)),
                cqi=rx_event.cqi,
            )

    def on_slot_end(self, ctx: SlotContext) -> None:
        """Finalize slot bookkeeping."""
        self._last_global_slot = ctx.global_slot

    def get_slot_occupancy_view(self, node_id: int) -> SlotStateView:
        """Export station's ASM1/ASM2 slot states for cross-layer VDE/coupling queries."""
        rt = self._stations.get(node_id)
        if rt is None:
            return SlotStateView(node_id=node_id)
        return rt.frame_map.to_slot_state_view(node_id, self._last_global_slot)

    def build_summary(self, duration_frames: int) -> AsmSimulationSummary:
        """Aggregate run-level ASM performance and protocol counters."""
        total_slots = duration_frames * SLOTS_PER_FRAME
        quiet_triggers = sum(rt.rate_ctrl.quiet_trigger_count for rt in self._stations.values())
        rate_blocks = sum(
            rt.rate_ctrl.new_rate_limit_blocks + rt.rate_ctrl.retx_rate_limit_blocks
            for rt in self._stations.values()
        )
        pdr = self.rx_decoded / self.rx_attempts if self.rx_attempts > 0 else 1.0
        return AsmSimulationSummary(
            duration_frames=duration_frames,
            total_slots=total_slots,
            num_vessels=len(self._vessels),
            num_shore_stations=sum(1 for rt in self._stations.values() if rt.is_shore),
            total_tx_bursts=self.total_tx_bursts,
            non_mitdma_tx_bursts=self.non_mitdma_tx_bursts,
            mitdma_tx_bursts=self.mitdma_tx_bursts,
            ack_tx_count=self.ack_tx_count,
            msg7_tx_count=self.msg7_tx_count,
            link_id_4_sat_tx_count=self.link_id_4_sat_tx_count,
            total_rx_attempts=self.rx_attempts,
            total_rx_decoded=self.rx_decoded,
            total_rx_collisions=self.rx_collisions,
            total_rx_captured=self.rx_captured,
            pdr=pdr,
            channel_load_asm1=len(self._busy_slots_asm1) / max(1, total_slots),
            channel_load_asm2=len(self._busy_slots_asm2) / max(1, total_slots),
            addressed_messages_acked=self.addressed_messages_acked,
            addressed_messages_failed=self.addressed_messages_failed,
            quiet_time_triggers=quiet_triggers,
            rate_limit_blocks=rate_blocks,
            preempted_count=self.preempted_count,
        )


def run_asm_standalone_simulation(
    vessels: Sequence[VesselNode],
    shore_stations: Sequence[ShoreStation] = (),
    *,
    initial_messages: Sequence[tuple[int, AsmMessageRequest]] = (),
    duration_frames: int = 3,
    config: AsmEngineConfig | None = None,
) -> AsmSimulationSummary:
    """Run a deterministic standalone ASM slot-stepped DES simulation with vectorized PHY."""
    cfg = config if config is not None else AsmEngineConfig()
    engine = AsmProtocolEngine(vessels, shore_stations=shore_stations, config=cfg)
    for nid, req in initial_messages:
        engine.enqueue_message(nid, req)

    phy_rng = np.random.default_rng(cfg.seed + 20011)
    clock = SimClock(start_global_slot=0)

    all_nodes: list[VesselNode | ShoreStation] = list(vessels) + list(shore_stations)
    node_id_to_idx = {n.node_id: idx for idx, n in enumerate(all_nodes)}
    rx_heights = np.array([n.antenna_height_m for n in all_nodes], dtype=np.float64)
    unique_rx_height_groups: list[tuple[float, np.ndarray]] = [
        (float(h), np.where(rx_heights == h)[0]) for h in np.unique(rx_heights)
    ]
    total_slots = duration_frames * SLOTS_PER_FRAME

    # Track ongoing multi-slot transmissions so overlapping bursts generate real co-channel interference
    active_air: list[tuple[TxProposal, int]] = []  # (proposal, end_slot_exclusive)

    for _ in range(total_slots):
        ref = clock.now()
        ctx = SlotContext(
            frame=ref.frame,
            slot=ref.slot,
            global_slot=ref.global_slot,
            time_s=ref.time_s,
            coupled_mode=False,
        )

        # Prune finished bursts
        active_air = [(p, end_g) for (p, end_g) in active_air if end_g > ref.global_slot]

        proposals = engine.on_slot_start(ctx)
        for p in proposals:
            engine.on_tx_granted(p, ctx)
            active_air.append((p, ref.global_slot + p.num_slots))

        # Evaluate PHY reception for proposals that start at this slot (including overlap with ongoing bursts)
        if proposals and all_nodes:
            # Group active bursts by channel
            by_channel: dict[ChannelId, list[TxProposal]] = {}
            for p, _ in active_air:
                by_channel.setdefault(p.channel, []).append(p)

            all_lats = np.array([n.position.lat_deg for n in all_nodes], dtype=np.float64)
            all_lons = np.array([n.position.lon_deg for n in all_nodes], dtype=np.float64)
            tx_busy_node_ids = {p.node_id for p, _ in active_air}
            starting_ids = {id(p) for p in proposals}

            for ch, ch_bursts in by_channel.items():
                if not any(id(p) in starting_ids for p in ch_bursts):
                    continue
                freq_mhz = CHANNEL_SPECS[ch].center_freq_mhz
                n_tx = len(ch_bursts)
                n_rx = len(all_nodes)
                tx_indices = [node_id_to_idx[p.node_id] for p in ch_bursts]
                tx_lats = all_lats[tx_indices]
                tx_lons = all_lons[tx_indices]
                dist_km = haversine_distance_matrix_km(tx_lats, tx_lons, all_lats, all_lons)

                rx_powers_dbm = np.full((n_tx, n_rx), -np.inf, dtype=np.float64)
                for i, p in enumerate(ch_bursts):
                    tx_idx = tx_indices[i]
                    tx_dbm = 10.0 * np.log10(p.power_w * 1000.0)
                    h_tx = all_nodes[tx_idx].antenna_height_m
                    for h_rx, rx_cols in unique_rx_height_groups:
                        pl_db = terrestrial_path_loss_db(
                            dist_km[i, rx_cols],
                            freq_mhz,
                            h_tx_m=h_tx,
                            h_rx_m=h_rx,
                            model=cfg.propagation_model,
                        )
                        rx_powers_dbm[i, rx_cols] = tx_dbm + 4.0 - pl_db  # 2 dBi TX + 2 dBi RX
                    rx_powers_dbm[i, tx_idx] = -np.inf  # Self cannot receive own TX

                link_ids = [p.link_id if p.link_id is not None else 5 for p in ch_bursts]
                res = evaluate_vdes_reception(
                    rx_powers_dbm,
                    noise_density_dbm_hz=cfg.noise_density_dbm_hz,
                    link_ids=link_ids,
                    per_model=cfg.per_model,
                    rng=phy_rng,
                )

                for i, p in enumerate(ch_bursts):
                    # Deliver each burst once (on its start slot)
                    if id(p) not in starting_ids:
                        continue
                    # Satellite uplink Link ID 4 bursts are intended for LEO RX (skip terrestrial RX delivery)
                    if p.link_id == 4:
                        continue
                    for j, rx_node in enumerate(all_nodes):
                        if rx_node.node_id == p.node_id or rx_node.node_id in tx_busy_node_ids:
                            continue
                        if not np.isfinite(rx_powers_dbm[i, j]):
                            continue
                        ev = RxBurstEvent(
                            rx_node_id=rx_node.node_id,
                            tx_node_id=p.node_id,
                            subsystem=SubsystemType.ASM,
                            channel=ch,
                            global_slot=ref.global_slot,
                            rx_power_dbm=float(rx_powers_dbm[i, j]),
                            sinr_db=float(res.sinr_db[i, j]),
                            c_n0_i0_db_hz=float(res.c_n0_i0_db_hz[i, j]),
                            cqi=int(res.cqi[i, j]),
                            per=float(res.per[i, j]),
                            decoded_ok=bool(res.decoded_ok[i, j]),
                            collision=bool(res.collision[i, j]),
                            captured=bool(res.captured[i, j]),
                            link_id=p.link_id,
                            payload_meta=p.payload_meta,
                        )
                        engine.on_rx_burst(ev, ctx)

        engine.on_slot_end(ctx)
        clock.tick()

    return engine.build_summary(duration_frames)
