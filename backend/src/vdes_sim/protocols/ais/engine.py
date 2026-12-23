"""AIS ProtocolEngine implementation and standalone simulation wrapper (ITU-R M.1371-6).

Integrates:
- Class A (SOTDMA / ITDMA / RATDMA / MSSA Msg 27 / Static Msg 5)
- Class B "SO" (SOTDMA / ITDMA / RATDMA / 4-frame <50%->=65% hysteresis / MSSA Msg 27)
- Class B "CS" (CSTDMA 10 CP with dynamic [-107, -77] dBm CS threshold)
- AIS Base Stations (Msg 4 @ 10 s / 3 1/3 s, Msg 20 FATDMA reservations, Msg 23 Msg 27 control)
- Vectorized PHY reception via Phase 1 `evaluate_ais_reception` and `terrestrial_path_loss_db`
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from vdes_sim.core.clock import SimClock
from vdes_sim.core.constants import (
    AIS_CO_CHANNEL_REJECTION_DB,
    AIS_DEFAULT_DATA_BITS,
    AIS_SENSITIVITY_DBM,
    AIS_TX_POWER_W,
    CHANNEL_SPECS,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
)
from vdes_sim.core.entities import ShoreStation, VesselClass, VesselNode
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
from vdes_sim.phy.geometry import haversine_distance_km, haversine_distance_matrix_km
from vdes_sim.phy.link_budget import compute_terrestrial_rx_power_dbm, terrestrial_path_loss_db
from vdes_sim.phy.medium import evaluate_ais_reception
from vdes_sim.plugins.base import ProtocolEngine
from vdes_sim.protocols.ais.access import (
    MSG27_DATA_BITS,
    MSG27_INTERVAL_SLOTS,
    AisAccessScheme,
    CstdmaController,
    FatdmaReservation,
    MssaMsg27Controller,
    RatdmaController,
    RatdmaMessage,
    SotdmaController,
)
from vdes_sim.protocols.ais.reporting import (
    AIS_BASE_STATION_DEFAULT_RI_S,
    AIS_BASE_STATION_SEMAPHORE_RI_S,
    AIS_STATIC_INFO_INTERVAL_S,
    DynamicReportingController,
)
from vdes_sim.protocols.ais.slot_selection import AisFrameMap

_AIS_TERRESTRIAL_CHANNELS: tuple[ChannelId, ChannelId] = (ChannelId.AIS1, ChannelId.AIS2)


@dataclass(slots=True)
class AisEngineConfig:
    """Configuration options for the standalone or coupled AIS protocol engine."""

    seed: int = 42
    enable_msg27: bool = True
    enable_static_msg5: bool = False
    skip_init_listen: bool = False
    propagation_model: str = "maritime_two_ray"
    per_model: PerModelType = PerModelType.SIGMOID
    background_noise_dbm: float = -117.0  # -107 dBm sensitivity minus 10 dB CS offset
    kinematics_step_slots: int = 38  # ~1 s kinematics update cadence


@dataclass(slots=True)
class _VesselRuntime:
    vessel: VesselNode
    frame_map: AisFrameMap
    reporting: DynamicReportingController
    sotdma: SotdmaController | None
    ratdma: RatdmaController | None
    cstdma: CstdmaController | None
    mssa: MssaMsg27Controller | None
    tx_lock_until_slot: int = -1
    next_static_msg_slot: int = 0
    congested_frames: int = 0


@dataclass(slots=True)
class _ShoreRuntime:
    station: ShoreStation
    frame_map: AisFrameMap
    is_semaphore: bool = False
    next_msg4_slot: int = 0
    next_msg4_channel: ChannelId = ChannelId.AIS1
    fatdma_reservations: list[FatdmaReservation] = field(default_factory=list)
    disable_msg27_area: tuple[GeoPoint, GeoPoint] | None = None
    next_msg20_slot: int = 100
    next_msg23_slot: int = 150


@dataclass(frozen=True, slots=True)
class AisSimulationSummary:
    """Deterministic aggregated metrics from a standalone AIS simulation run."""

    duration_frames: int
    total_slots: int
    num_vessels: int
    num_shore_stations: int
    total_tx_bursts: int
    total_rx_attempts: int
    total_rx_decoded: int
    total_rx_collisions: int
    total_rx_captured: int
    pdr: float
    channel_load_ais1: float
    channel_load_ais2: float
    sotdma_tx_count: int
    itdma_tx_count: int
    ratdma_tx_count: int
    ratdma_rejected_cap_count: int
    cstdma_tx_count: int
    cstdma_abandoned_count: int
    msg27_tx_count: int
    intentional_reuse_count: int
    class_b_so_congested_frames: int
    preempted_count: int


class AisProtocolEngine(ProtocolEngine):
    """ITU-R M.1371-6 AIS Protocol Engine implementing the unified ProtocolEngine ABC."""

    def __init__(
        self,
        vessels: Sequence[VesselNode],
        shore_stations: Sequence[ShoreStation] = (),
        *,
        config: AisEngineConfig | None = None,
    ) -> None:
        self.config: AisEngineConfig = config if config is not None else AisEngineConfig()
        self.rng: np.random.Generator = np.random.default_rng(self.config.seed)

        self._vessels: dict[int, _VesselRuntime] = {}
        self._shores: dict[int, _ShoreRuntime] = {}
        self._node_positions: dict[int, GeoPoint] = {}
        self._node_heights: dict[int, float] = {}

        static_interval_slots = round(AIS_STATIC_INFO_INTERVAL_S / SLOT_DURATION_S)

        for v in vessels:
            child_seed = int(self.rng.integers(0, 2**31 - 1))
            child_rng = np.random.default_rng(child_seed)
            fmap = AisFrameMap()
            reporting = DynamicReportingController(v.vessel_class)
            reporting.update(
                0.0, v.sog_knots, v.nav_status, heading_deg=v.heading_deg, cog_deg=v.cog_deg
            )

            sotdma: SotdmaController | None = None
            ratdma: RatdmaController | None = None
            cstdma: CstdmaController | None = None
            mssa: MssaMsg27Controller | None = None

            if v.vessel_class in (VesselClass.CLASS_A, VesselClass.CLASS_B_SO):
                sotdma = SotdmaController(
                    v.node_id,
                    start_global_slot=0,
                    skip_init_listen=self.config.skip_init_listen,
                    rng=child_rng,
                )
                ratdma = RatdmaController(
                    v.node_id,
                    rng=np.random.default_rng(int(self.rng.integers(0, 2**31 - 1))),
                    is_class_b_so=(v.vessel_class == VesselClass.CLASS_B_SO),
                )
                if self.config.enable_msg27:
                    # Uniform phase across the full 3-min Msg 27 cycle [0, 6750) and random CH75/CH76
                    # (ITU-R M.1371-6 § A3-2.3.4: 3-min interval alternating CH75/CH76 -> 6 min/channel)
                    mssa_start = int(child_rng.integers(0, MSG27_INTERVAL_SLOTS))
                    init_ch = ChannelId.CH75 if float(child_rng.random()) < 0.5 else ChannelId.CH76
                    mssa = MssaMsg27Controller(
                        v.node_id,
                        v.vessel_class,
                        start_global_slot=mssa_start,
                        initial_channel=init_ch,
                        rng=np.random.default_rng(int(self.rng.integers(0, 2**31 - 1))),
                    )
            else:
                # Class B "CS" uses Annex 6 CSTDMA
                init_ntt = int(child_rng.integers(20, min(600, SLOTS_PER_FRAME)))
                cstdma = CstdmaController(v.node_id, start_global_slot=init_ntt, rng=child_rng)
                cstdma.record_background_noise(ChannelId.AIS1, self.config.background_noise_dbm, 0)
                cstdma.record_background_noise(ChannelId.AIS2, self.config.background_noise_dbm, 0)
                cstdma.schedule_next_report(init_ntt, reporting.current_interval_s, fmap)

            self._vessels[v.node_id] = _VesselRuntime(
                vessel=v,
                frame_map=fmap,
                reporting=reporting,
                sotdma=sotdma,
                ratdma=ratdma,
                cstdma=cstdma,
                mssa=mssa,
                next_static_msg_slot=int(child_rng.integers(SLOTS_PER_FRAME, static_interval_slots)),
            )
            self._node_positions[v.node_id] = v.position
            self._node_heights[v.node_id] = v.antenna_height_m

        for st in shore_stations:
            self._shores[st.node_id] = _ShoreRuntime(
                station=st,
                frame_map=AisFrameMap(),
                next_msg4_slot=int(self.rng.integers(0, 50)),
            )
            self._node_positions[st.node_id] = st.position
            self._node_heights[st.node_id] = st.antenna_height_m

        # Telemetry counters
        self.total_tx_bursts: int = 0
        self.sotdma_tx_count: int = 0
        self.itdma_tx_count: int = 0
        self.ratdma_tx_count: int = 0
        self.cstdma_tx_count: int = 0
        self.msg27_tx_count: int = 0
        self.preempted_count: int = 0
        self.rx_attempts: int = 0
        self.rx_decoded: int = 0
        self.rx_collisions: int = 0
        self.rx_captured: int = 0
        self._busy_slots_ais1: set[int] = set()
        self._busy_slots_ais2: set[int] = set()
        self._last_global_slot: int = 0

    @property
    def subsystem(self) -> SubsystemType:
        return SubsystemType.AIS

    def add_fatdma_reservation(self, reservation: FatdmaReservation) -> None:
        """Attach a FATDMA reservation to an AIS shore base station."""
        shore = self._shores.get(reservation.base_node_id)
        if shore is None:
            raise KeyError(f"Shore station {reservation.base_node_id} not registered")
        shore.fatdma_reservations.append(reservation)

    def set_shore_msg27_disable_area(
        self,
        base_node_id: int,
        sw_corner: GeoPoint,
        ne_corner: GeoPoint,
    ) -> None:
        """Configure a shore station to broadcast Msg 4 (disable Msg 27) + Msg 23 area."""
        shore = self._shores.get(base_node_id)
        if shore is None:
            raise KeyError(f"Shore station {base_node_id} not registered")
        shore.disable_msg27_area = (sw_corner, ne_corner)

    def enqueue_ratdma_message(
        self,
        node_id: int,
        msg: RatdmaMessage,
        current_global_slot: int,
    ) -> bool:
        """Enqueue a RATDMA message (Msg 6/8/12/14) on a Class A or Class B 'SO' vessel."""
        rt = self._vessels.get(node_id)
        if rt is None or rt.ratdma is None:
            return False
        return rt.ratdma.enqueue(
            msg,
            frame_map=rt.frame_map,
            own_position=rt.vessel.position,
            current_global_slot=current_global_slot,
        )

    def _default_vessel_tx_power_w(self, vessel: VesselNode) -> float:
        if vessel.tx_power_high_w > 0.0:
            return vessel.tx_power_high_w
        if vessel.vessel_class == VesselClass.CLASS_A:
            return AIS_TX_POWER_W["class_a_high"]
        if vessel.vessel_class == VesselClass.CLASS_B_SO:
            return AIS_TX_POWER_W["class_b_so_high"]
        return AIS_TX_POWER_W["class_b_cs"]

    def _estimate_cstdma_sensed_power_dbm(
        self,
        rx_vessel: VesselNode,
        channel: ChannelId,
        active_proposals: Sequence[TxProposal],
        ctx: SlotContext,
    ) -> float:
        """Compute total received RF power (dBm) at a Class B 'CS' receiver during CS window."""
        noise_mw = 10.0 ** (self.config.background_noise_dbm / 10.0)
        total_mw = noise_mw

        # Allow external interference injection (e.g., coupled tests or unit tests)
        injected = ctx.extra.get("cstdma_sensed_dbm", {}).get((rx_vessel.node_id, channel))
        if injected is not None:
            return float(injected)

        freq_mhz = CHANNEL_SPECS[channel].center_freq_mhz
        for prop in active_proposals:
            if prop.channel != channel or prop.node_id == rx_vessel.node_id:
                continue
            tx_pos = self._node_positions.get(prop.node_id)
            if tx_pos is None:
                continue
            dist_km = haversine_distance_km(tx_pos, rx_vessel.position)
            rx_dbm = compute_terrestrial_rx_power_dbm(
                tx_power_w=prop.power_w,
                distance_km=dist_km,
                freq_mhz=freq_mhz,
                h_tx_m=self._node_heights.get(prop.node_id, 15.0),
                h_rx_m=rx_vessel.antenna_height_m,
                model=self.config.propagation_model,
            )
            total_mw += 10.0 ** (rx_dbm / 10.0)

        return 10.0 * math.log10(max(total_mw, 1e-18))

    def on_slot_start(self, ctx: SlotContext) -> list[TxProposal]:
        """Generate AIS TxProposals for all vessels & shore stations at ctx.global_slot."""
        gslot = ctx.global_slot
        self._last_global_slot = gslot
        proposals: list[TxProposal] = []

        # 1) Periodic kinematics & dynamic reporting interval refresh
        if gslot > 0 and (gslot % self.config.kinematics_step_slots == 0):
            dt_s = self.config.kinematics_step_slots * SLOT_DURATION_S
            for rt in self._vessels.values():
                rt.vessel.step_kinematics(dt_s)
                self._node_positions[rt.vessel.node_id] = rt.vessel.position
                rt.reporting.update(
                    ctx.time_s,
                    rt.vessel.sog_knots,
                    rt.vessel.nav_status,
                    heading_deg=rt.vessel.heading_deg,
                    cog_deg=rt.vessel.cog_deg,
                )

        # 2) Shore base station transmissions (Msg 4, Msg 20 FATDMA, Msg 23 Msg 27 control)
        for srt in self._shores.values():
            st = srt.station
            if gslot >= srt.next_msg4_slot:
                ch = srt.next_msg4_channel
                srt.next_msg4_channel = ChannelId.AIS2 if ch == ChannelId.AIS1 else ChannelId.AIS1
                ri_s = (
                    AIS_BASE_STATION_SEMAPHORE_RI_S
                    if srt.is_semaphore
                    else AIS_BASE_STATION_DEFAULT_RI_S
                )
                srt.next_msg4_slot = gslot + round(ri_s / SLOT_DURATION_S)
                proposals.append(
                    TxProposal(
                        node_id=st.node_id,
                        subsystem=SubsystemType.AIS,
                        channel=ch,
                        start_global_slot=gslot,
                        num_slots=1,
                        power_w=st.tx_power_w,
                        priority=TxPriority.AIS,
                        payload_bits=AIS_DEFAULT_DATA_BITS,
                        payload_meta={
                            "access_scheme": AisAccessScheme.FATDMA.value,
                            "msg_type": 4,
                            "is_base_station": True,
                            "position": st.position,
                            "disable_msg27": srt.disable_msg27_area is not None,
                            "slot_timeout": 5,
                        },
                    )
                )
            elif srt.fatdma_reservations and gslot >= srt.next_msg20_slot:
                srt.next_msg20_slot = gslot + SLOTS_PER_FRAME
                res = srt.fatdma_reservations[0]
                proposals.append(
                    TxProposal(
                        node_id=st.node_id,
                        subsystem=SubsystemType.AIS,
                        channel=res.channel,
                        start_global_slot=gslot,
                        num_slots=1,
                        power_w=st.tx_power_w,
                        priority=TxPriority.AIS,
                        payload_bits=AIS_DEFAULT_DATA_BITS,
                        payload_meta={
                            "access_scheme": AisAccessScheme.FATDMA.value,
                            "msg_type": 20,
                            "is_base_station": True,
                            "position": st.position,
                            "fatdma_reservations": list(srt.fatdma_reservations),
                        },
                    )
                )
            elif srt.disable_msg27_area is not None and gslot >= srt.next_msg23_slot:
                srt.next_msg23_slot = gslot + SLOTS_PER_FRAME
                proposals.append(
                    TxProposal(
                        node_id=st.node_id,
                        subsystem=SubsystemType.AIS,
                        channel=ChannelId.AIS1,
                        start_global_slot=gslot,
                        num_slots=1,
                        power_w=st.tx_power_w,
                        priority=TxPriority.AIS,
                        payload_bits=AIS_DEFAULT_DATA_BITS,
                        payload_meta={
                            "access_scheme": AisAccessScheme.FATDMA.value,
                            "msg_type": 23,
                            "is_base_station": True,
                            "position": st.position,
                            "msg27_area": srt.disable_msg27_area,
                        },
                    )
                )

        # 3) Class A and Class B "SO" vessels (SOTDMA / ITDMA / RATDMA / MSSA Msg 27)
        for rt in self._vessels.values():
            v = rt.vessel
            if v.vessel_class == VesselClass.CLASS_B_CS:
                continue
            if gslot < rt.tx_lock_until_slot:
                continue

            tx_power = self._default_vessel_tx_power_w(v)
            emitted = False

            # Optional 6-minute static Msg 5 (2 slots) via RATDMA (§ A1-4)
            if (
                self.config.enable_static_msg5
                and v.vessel_class == VesselClass.CLASS_A
                and rt.ratdma is not None
                and gslot >= rt.next_static_msg_slot
            ):
                rt.next_static_msg_slot = gslot + round(AIS_STATIC_INFO_INTERVAL_S / SLOT_DURATION_S)
                rt.ratdma.enqueue(
                    RatdmaMessage(
                        msg_type=5, num_slots=2, payload_bits=424, created_global_slot=gslot, priority=3
                    ),
                    frame_map=rt.frame_map,
                    own_position=v.position,
                    current_global_slot=gslot,
                )

            # Highest internal AIS priority: scheduled SOTDMA/ITDMA position report
            if rt.sotdma is not None:
                ev = rt.sotdma.step_slot(
                    global_slot=gslot,
                    reporting_interval_s=rt.reporting.current_interval_s,
                    frame_map=rt.frame_map,
                    own_position=v.position,
                )
                if ev is not None:
                    proposals.append(
                        TxProposal(
                            node_id=v.node_id,
                            subsystem=SubsystemType.AIS,
                            channel=ev["channel"],
                            start_global_slot=gslot,
                            num_slots=1,
                            power_w=tx_power,
                            priority=TxPriority.AIS,
                            payload_bits=AIS_DEFAULT_DATA_BITS,
                            payload_meta={
                                "access_scheme": ev["access_scheme"].value,
                                "msg_type": ev["msg_type"],
                                "is_base_station": False,
                                "position": v.position,
                                "slot_timeout": ev["slot_timeout"],
                                "slot_offset": ev["slot_offset"],
                                "keep_flag": ev["keep_flag"],
                            },
                        )
                    )
                    emitted = True

            # Next: RATDMA binary/safety/static messages if transceiver free this slot
            if not emitted and rt.ratdma is not None:
                rev = rt.ratdma.step_slot(gslot, frame_map=rt.frame_map, own_position=v.position)
                if rev is not None:
                    proposals.append(
                        TxProposal(
                            node_id=v.node_id,
                            subsystem=SubsystemType.AIS,
                            channel=rev["channel"],
                            start_global_slot=gslot,
                            num_slots=rev["num_slots"],
                            power_w=tx_power,
                            priority=TxPriority.AIS,
                            payload_bits=rev["payload_bits"],
                            dest_node_id=rev["dest_node_id"],
                            payload_meta={
                                "access_scheme": AisAccessScheme.RATDMA.value,
                                "msg_type": rev["msg_type"],
                                "is_base_station": False,
                                "position": v.position,
                                "dest_node_id": rev["dest_node_id"],
                                "seq_num": rev["seq_num"],
                                "retransmit": rev["retransmit"],
                            },
                        )
                    )
                    emitted = True

            # Next: MSSA long-range Msg 27 on CH75/76 (transmit-only)
            if not emitted and rt.mssa is not None:
                mev = rt.mssa.step_slot(
                    gslot,
                    frame_map=rt.frame_map,
                    own_position=v.position,
                    power_w=tx_power,
                )
                if mev is not None:
                    proposals.append(
                        TxProposal(
                            node_id=v.node_id,
                            subsystem=SubsystemType.AIS,
                            channel=mev["channel"],
                            start_global_slot=gslot,
                            num_slots=1,
                            power_w=tx_power,
                            priority=TxPriority.AIS,
                            payload_bits=MSG27_DATA_BITS,
                            payload_meta={
                                "access_scheme": AisAccessScheme.MSSA.value,
                                "msg_type": 27,
                                "is_base_station": False,
                                "position": v.position,
                            },
                        )
                    )

        # 4) Class B "CS" CSTDMA carrier sense against active non-CS transmitters in this slot
        #    (§ A6-4.3.1.2: listens during [833, 1979] µs, transmits at TA = 2083 µs if FREE)
        non_cs_proposals = list(proposals)
        for rt in self._vessels.values():
            if rt.cstdma is None:
                continue
            v = rt.vessel
            cstdma = rt.cstdma
            if gslot >= cstdma.next_ntt_global_slot and not cstdma.current_candidate_periods:
                cstdma.schedule_next_report(
                    cstdma.next_ntt_global_slot,
                    rt.reporting.current_interval_s,
                    rt.frame_map,
                )

            if cstdma.is_cp_slot(gslot):
                sensed_dbm = self._estimate_cstdma_sensed_power_dbm(
                    v, cstdma.current_channel, non_cs_proposals, ctx
                )
                cstdma.record_background_noise(cstdma.current_channel, self.config.background_noise_dbm, gslot)
                cev = cstdma.evaluate_slot(gslot, sensed_power_dbm=sensed_dbm, frame_map=rt.frame_map)
                if cev is not None:
                    proposals.append(
                        TxProposal(
                            node_id=v.node_id,
                            subsystem=SubsystemType.AIS,
                            channel=cev["channel"],
                            start_global_slot=gslot,
                            num_slots=1,
                            power_w=cev["power_w"],
                            priority=TxPriority.AIS,
                            payload_bits=AIS_DEFAULT_DATA_BITS,
                            payload_meta={
                                "access_scheme": AisAccessScheme.CSTDMA.value,
                                "msg_type": 18,
                                "is_base_station": False,
                                "position": v.position,
                                "cs_threshold_dbm": cev["cs_threshold_dbm"],
                            },
                        )
                    )

        return proposals

    def on_tx_granted(self, proposal: TxProposal, ctx: SlotContext) -> None:
        """Record granted AIS transmission and lock vessel transmitter for multi-slot bursts."""
        self.total_tx_bursts += 1
        scheme = proposal.payload_meta.get("access_scheme")
        if scheme == AisAccessScheme.SOTDMA.value:
            self.sotdma_tx_count += 1
        elif scheme == AisAccessScheme.ITDMA.value:
            self.itdma_tx_count += 1
        elif scheme == AisAccessScheme.RATDMA.value:
            self.ratdma_tx_count += 1
        elif scheme == AisAccessScheme.CSTDMA.value:
            self.cstdma_tx_count += 1
        elif scheme == AisAccessScheme.MSSA.value:
            self.msg27_tx_count += 1

        if proposal.channel == ChannelId.AIS1:
            for offset in range(proposal.num_slots):
                self._busy_slots_ais1.add(ctx.global_slot + offset)
        elif proposal.channel == ChannelId.AIS2:
            for offset in range(proposal.num_slots):
                self._busy_slots_ais2.add(ctx.global_slot + offset)

        rt = self._vessels.get(proposal.node_id)
        if rt is not None and proposal.num_slots > 1:
            rt.tx_lock_until_slot = ctx.global_slot + proposal.num_slots

    def on_tx_preempted(
        self, proposal: TxProposal, reason: PreemptReason, ctx: SlotContext
    ) -> None:
        """Record preemption (AIS is P1 highest priority, only possible if self-locked)."""
        _ = (proposal, reason, ctx)
        self.preempted_count += 1

    def on_rx_burst(self, rx_event: RxBurstEvent, ctx: SlotContext) -> None:
        """Deliver received AIS burst to receiving vessel/shore frame map & protocol handlers."""
        self.rx_attempts += 1
        if rx_event.collision:
            self.rx_collisions += 1
        if rx_event.captured:
            self.rx_captured += 1
        if not rx_event.decoded_ok:
            return

        self.rx_decoded += 1
        if rx_event.channel not in _AIS_TERRESTRIAL_CHANNELS:
            return

        rt = self._vessels.get(rx_event.rx_node_id)
        if rt is None:
            return

        meta = rx_event.payload_meta
        msg_type = meta.get("msg_type")
        tx_pos: GeoPoint | None = meta.get("position")
        is_bs = bool(meta.get("is_base_station", False))
        slot = rx_event.global_slot % SLOTS_PER_FRAME
        tmo = int(meta.get("slot_timeout", 1))

        # Update receiver's frame map with external station occupancy
        rt.frame_map.mark_external(
            rx_event.channel,
            slot,
            owner_id=rx_event.tx_node_id,
            owner_position=tx_pos,
            timeout_frames=max(1, tmo),
            global_slot=rx_event.global_slot,
            is_base_station=is_bs,
        )

        # Base station Msg 4 / Msg 20 / Msg 23 processing
        if msg_type == 4 and tx_pos is not None:
            rt.frame_map.register_base_station_msg4(rx_event.tx_node_id, tx_pos, rx_event.global_slot)
            if rt.mssa is not None:
                rt.mssa.on_base_msg4(
                    rx_event.tx_node_id, bool(meta.get("disable_msg27", False)), rx_event.global_slot
                )
        elif msg_type == 20:
            for res in meta.get("fatdma_reservations", ()):
                rt.frame_map.apply_fatdma_msg20(
                    res.channel,
                    base_id=rx_event.tx_node_id,
                    start_slot=res.start_slot,
                    increment=res.increment,
                    block_size=res.block_size,
                    timeout_frames=res.timeout_frames,
                    global_slot=rx_event.global_slot,
                    is_class_b_cs=(rt.vessel.vessel_class == VesselClass.CLASS_B_CS),
                )
        elif msg_type == 23 and rt.mssa is not None:
            area = meta.get("msg27_area")
            if area is not None:
                rt.mssa.on_base_msg23_area(
                    rx_event.tx_node_id, area[0], area[1], rx_event.global_slot
                )
        elif msg_type in (7, 13) and rt.ratdma is not None:
            acked_type = 6 if msg_type == 7 else 12
            rt.ratdma.on_ack_received(
                acked_type, rx_event.tx_node_id, int(meta.get("seq_num", 0))
            )
        elif (
            msg_type in (6, 12)
            and rt.ratdma is not None
            and meta.get("dest_node_id") == rx_event.rx_node_id
        ):
            # Queue VDL ACK (Msg 7 for Msg 6, Msg 13 for Msg 12) on same channel (§ A2-5.3.1)
            ack_type = 7 if msg_type == 6 else 13
            rt.ratdma.enqueue(
                RatdmaMessage(
                    msg_type=ack_type,
                    num_slots=1,
                    payload_bits=72,
                    created_global_slot=ctx.global_slot,
                    dest_node_id=rx_event.tx_node_id,
                    seq_num=int(meta.get("seq_num", 0)),
                    priority=1,
                    channel=rx_event.channel,
                    max_retries=0,
                ),
                frame_map=rt.frame_map,
                own_position=rt.vessel.position,
                current_global_slot=ctx.global_slot,
            )

    def on_slot_end(self, ctx: SlotContext) -> None:
        """Execute frame-boundary maintenance: timeouts & Class B 'SO' 4-frame hysteresis."""
        if (ctx.slot + 1) == SLOTS_PER_FRAME:
            for rt in self._vessels.values():
                if rt.vessel.vessel_class == VesselClass.CLASS_B_SO:
                    r1 = rt.frame_map.free_slot_ratio(
                        ChannelId.AIS1, ctx.global_slot, rt.vessel.position
                    )
                    r2 = rt.frame_map.free_slot_ratio(
                        ChannelId.AIS2, ctx.global_slot, rt.vessel.position
                    )
                    congested = rt.reporting.record_frame_free_ratio(0.5 * (r1 + r2))
                    if congested:
                        rt.congested_frames += 1
                    rt.reporting.update(
                        ctx.time_s,
                        rt.vessel.sog_knots,
                        rt.vessel.nav_status,
                        heading_deg=rt.vessel.heading_deg,
                        cog_deg=rt.vessel.cog_deg,
                    )
                rt.frame_map.advance_frame(ctx.global_slot)

    def get_slot_occupancy_view(self, node_id: int) -> SlotStateView:
        """Return cross-layer AIS1/AIS2 SlotStateView for node_id."""
        rt = self._vessels.get(node_id)
        if rt is None:
            return SlotStateView(node_id=node_id)
        return rt.frame_map.to_slot_state_view(node_id, self._last_global_slot, rt.vessel.position)

    def build_summary(self, duration_frames: int) -> AisSimulationSummary:
        """Aggregate run-level AIS performance and protocol counters."""
        total_slots = duration_frames * SLOTS_PER_FRAME
        ratdma_rej = sum(rt.ratdma.rejected_cap_count for rt in self._vessels.values() if rt.ratdma)
        cstdma_ab = sum(rt.cstdma.abandoned_count for rt in self._vessels.values() if rt.cstdma)
        reuses = sum(rt.sotdma.intentional_reuse_count for rt in self._vessels.values() if rt.sotdma)
        congested = sum(rt.congested_frames for rt in self._vessels.values())
        pdr = self.rx_decoded / self.rx_attempts if self.rx_attempts > 0 else 1.0
        return AisSimulationSummary(
            duration_frames=duration_frames,
            total_slots=total_slots,
            num_vessels=len(self._vessels),
            num_shore_stations=len(self._shores),
            total_tx_bursts=self.total_tx_bursts,
            total_rx_attempts=self.rx_attempts,
            total_rx_decoded=self.rx_decoded,
            total_rx_collisions=self.rx_collisions,
            total_rx_captured=self.rx_captured,
            pdr=pdr,
            channel_load_ais1=len(self._busy_slots_ais1) / max(1, total_slots),
            channel_load_ais2=len(self._busy_slots_ais2) / max(1, total_slots),
            sotdma_tx_count=self.sotdma_tx_count,
            itdma_tx_count=self.itdma_tx_count,
            ratdma_tx_count=self.ratdma_tx_count,
            ratdma_rejected_cap_count=ratdma_rej,
            cstdma_tx_count=self.cstdma_tx_count,
            cstdma_abandoned_count=cstdma_ab,
            msg27_tx_count=self.msg27_tx_count,
            intentional_reuse_count=reuses,
            class_b_so_congested_frames=congested,
            preempted_count=self.preempted_count,
        )


def run_ais_standalone_simulation(
    vessels: Sequence[VesselNode],
    shore_stations: Sequence[ShoreStation] = (),
    *,
    duration_frames: int = 5,
    config: AisEngineConfig | None = None,
) -> AisSimulationSummary:
    """Run a deterministic standalone AIS slot-stepped DES simulation with vectorized PHY."""
    cfg = config if config is not None else AisEngineConfig()
    engine = AisProtocolEngine(vessels, shore_stations=shore_stations, config=cfg)
    phy_rng = np.random.default_rng(cfg.seed + 10007)
    clock = SimClock(start_global_slot=0)

    all_nodes: list[VesselNode | ShoreStation] = list(vessels) + list(shore_stations)
    node_id_to_idx = {n.node_id: idx for idx, n in enumerate(all_nodes)}
    rx_heights = np.array([n.antenna_height_m for n in all_nodes], dtype=np.float64)
    # Group receiver indices by unique antenna height for fully vectorized path-loss evaluation
    unique_rx_height_groups: list[tuple[float, np.ndarray]] = [
        (float(h), np.where(rx_heights == h)[0]) for h in np.unique(rx_heights)
    ]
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
            # Grant all proposals (standalone AIS mode: each node emits at most 1 AIS proposal)
            by_channel: dict[ChannelId, list[TxProposal]] = {}
            transmitting_nodes: set[int] = set()
            for prop in proposals:
                engine.on_tx_granted(prop, ctx)
                transmitting_nodes.add(prop.node_id)
                by_channel.setdefault(prop.channel, []).append(prop)

            # Vectorized terrestrial PHY evaluation on AIS1 & AIS2 (CH75/76 are satellite uplink TX-only)
            rx_lats = np.array([n.position.lat_deg for n in all_nodes], dtype=np.float64)
            rx_lons = np.array([n.position.lon_deg for n in all_nodes], dtype=np.float64)

            for ch in _AIS_TERRESTRIAL_CHANNELS:
                ch_props = by_channel.get(ch)
                if not ch_props:
                    continue
                freq_mhz = CHANNEL_SPECS[ch].center_freq_mhz
                n_tx = len(ch_props)
                n_rx = len(all_nodes)

                tx_lats = np.array(
                    [all_nodes[node_id_to_idx[p.node_id]].position.lat_deg for p in ch_props],
                    dtype=np.float64,
                )
                tx_lons = np.array(
                    [all_nodes[node_id_to_idx[p.node_id]].position.lon_deg for p in ch_props],
                    dtype=np.float64,
                )
                tx_powers_dbm = np.array(
                    [10.0 * math.log10(p.power_w) + 30.0 for p in ch_props],
                    dtype=np.float64,
                )[:, np.newaxis]

                dist_km = haversine_distance_matrix_km(tx_lats, tx_lons, rx_lats, rx_lons)
                # Vectorized path loss grouped by receiver antenna height
                rx_powers_dbm = np.full((n_tx, n_rx), -np.inf, dtype=np.float64)
                for i, prop in enumerate(ch_props):
                    tx_idx = node_id_to_idx[prop.node_id]
                    h_tx = all_nodes[tx_idx].antenna_height_m
                    for h_rx, rx_idx_group in unique_rx_height_groups:
                        pl = terrestrial_path_loss_db(
                            dist_km[i, rx_idx_group],
                            freq_mhz,
                            h_tx_m=h_tx,
                            h_rx_m=h_rx,
                            model=cfg.propagation_model,
                        )
                        # +2 dBi Tx + 2 dBi Rx = +4 dBi (M.2092-2 § A2-1.2.10)
                        rx_powers_dbm[i, rx_idx_group] = tx_powers_dbm[i, 0] + 4.0 - pl
                    # Suppress self-reception and half-duplex transmitting receivers
                    for rx_node_id in transmitting_nodes:
                        rx_powers_dbm[i, node_id_to_idx[rx_node_id]] = -np.inf

                phy_res = evaluate_ais_reception(
                    rx_powers_dbm,
                    sensitivity_dbm=AIS_SENSITIVITY_DBM,
                    capture_ratio_db=AIS_CO_CHANNEL_REJECTION_DB,
                    per_model=cfg.per_model,
                    rng=phy_rng,
                )

                for i, prop in enumerate(ch_props):
                    for j, rx_node in enumerate(all_nodes):
                        rx_pwr = float(rx_powers_dbm[i, j])
                        if not math.isfinite(rx_pwr):
                            continue
                        if rx_pwr < AIS_SENSITIVITY_DBM - 15.0:
                            # Out of radio hearing range — don't pollute in-range PDR stats
                            continue
                        ev = RxBurstEvent(
                            rx_node_id=rx_node.node_id,
                            tx_node_id=prop.node_id,
                            subsystem=SubsystemType.AIS,
                            channel=ch,
                            global_slot=ref.global_slot,
                            rx_power_dbm=rx_pwr,
                            sinr_db=float(phy_res.ci_db[i, j]) if math.isfinite(phy_res.ci_db[i, j]) else 40.0,
                            c_n0_i0_db_hz=0.0,
                            cqi=0,
                            per=float(phy_res.per[i, j]),
                            decoded_ok=bool(phy_res.decoded_ok[i, j]),
                            collision=bool(phy_res.collision[i, j]),
                            captured=bool(phy_res.captured[i, j]),
                            payload_meta=prop.payload_meta,
                        )
                        engine.on_rx_burst(ev, ctx)

        engine.on_slot_end(ctx)
        clock.tick()

    return engine.build_summary(duration_frames)
