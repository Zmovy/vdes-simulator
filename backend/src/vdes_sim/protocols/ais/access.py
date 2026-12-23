"""AIS MAC access schemes: SOTDMA, ITDMA, RATDMA, FATDMA, CSTDMA, and MSSA Msg 27.

Normative references:
- ITU-R M.1371-6 § A2-3.3.4.1, Table 13, Table 20 (ITDMA)
- ITU-R M.1371-6 § A2-3.3.4.2, Table 14, § A2-5.2.1, § A2-5.3.1 (RATDMA, 20 slots/frame cap, retries)
- ITU-R M.1371-6 § A2-3.3.4.3, Table 15 (FATDMA)
- ITU-R M.1371-6 § A2-3.3.4.4, § A2-3.3.5, Tables 16, 18, 19 (SOTDMA lifecycle & TMO in [3, 7])
- ITU-R M.1371-6 Annex 3 § A3-2.1–A3-2.3, Table 22 (Satellite long-range Msg 27 via MSSA on CH75/76)
- ITU-R M.1371-6 Annex 6 § A6-4.3.1, § A6-4.3.3.1, Tables 39–41 (Class B "CS" CSTDMA 10 CP)
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Any

import numpy as np

from vdes_sim.core.constants import (
    AIS_RATDMA_MAX_SLOTS_PER_FRAME,
    AIS_TX_POWER_W,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
)
from vdes_sim.core.entities import VesselClass
from vdes_sim.core.types import ChannelId, GeoPoint
from vdes_sim.protocols.ais.slot_selection import (
    AIS_MIN_CANDIDATE_SLOTS,
    AisFrameMap,
    AisSlotOwnership,
    ReuseCandidate,
    select_candidate_slots,
)

# =============================================================================
# Normative Access Scheme Constants (ITU-R M.1371-6)
# =============================================================================

# SOTDMA (Table 16, § A2-3.3.5)
SOTDMA_INIT_LISTEN_SLOTS: int = SLOTS_PER_FRAME  # 1 min = 2250 slots (§ A2-3.3.5.1)
SOTDMA_TMO_MIN: int = 3  # Table 16
SOTDMA_TMO_MAX: int = 7  # Table 16
SOTDMA_SI_FRACTION: float = 0.1  # Table 16: SI = NS ± 0.1 * NI

# RATDMA (Table 14, § A2-5.2.1, § A2-5.3.1)
RATDMA_SI_SLOTS: int = 150  # 4 s = 150 slots
RATDMA_MAX_START_PROB_PCT: float = 25.0  # 100 / 4
RATDMA_MAX_NON_FATDMA_SLOTS: int = 3  # § A2-5.2.1
RATDMA_CAPPED_MSG_TYPES: frozenset[int] = frozenset({6, 8, 12, 14})  # § A2-5.2.1
RATDMA_ADDRESSED_RETRY_WAIT_SLOTS: int = 150  # 4 s (§ A2-5.3.1)
RATDMA_ADDRESSED_DEFAULT_MAX_RETRIES: int = 3  # § A2-5.3.1

# CSTDMA Class B "CS" (Annex 6 § A6-4.3.1, Table 41)
CSTDMA_NUM_CP: int = 10  # Table 41
CSTDMA_MAX_TI_S: float = 10.0  # Table 41: TI = min(RI/3, 10 s)
CSTDMA_CS_WINDOW_START_US: float = 833.0  # § A6-4.3.1.2
CSTDMA_CS_WINDOW_END_US: float = 1979.0  # § A6-4.3.1.2
CSTDMA_TX_START_TA_US: float = 2083.0  # § A6-4.3.1.2, Table 40
CSTDMA_MIN_THRESHOLD_DBM: float = -107.0  # § A6-4.3.1.3
CSTDMA_MAX_THRESHOLD_DBM: float = -77.0  # § A6-4.3.1.3
CSTDMA_THRESHOLD_OFFSET_DB: float = 10.0  # § A6-4.3.1.3
CSTDMA_NOISE_HISTORY_SLOTS: int = SLOTS_PER_FRAME  # Rolling 60 s (§ A6-4.3.1.3)

# Satellite Long-Range Msg 27 MSSA (Annex 3 § A3-2.1–A3-2.3, Table 22)
MSG27_INTERVAL_SLOTS: int = 3 * SLOTS_PER_FRAME  # 3 min = 6750 slots (§ A3-2.3.1)
MSG27_PER_CHANNEL_INTERVAL_SLOTS: int = 6 * SLOTS_PER_FRAME  # 6 min = 13500 slots (§ A3-2.3.4)
MSG27_DATA_BITS: int = 96  # Table 22
MSG27_BUFFER_BITS: int = 96  # Table 22 (87b propagation diff + 4b stuffing + 4b jitter + 1b spare)
MSG27_ACTIVE_BITS: int = 160  # Table 22 Note (17 ms TX)
MSG27_BASE_CONTROL_TIMEOUT_SLOTS: int = 3 * SLOTS_PER_FRAME  # 3 min (§ A3-2.3.3)
MSG27_MSSA_SEARCH_WINDOW_SLOTS: int = 150  # Search window on AIS1/2 for a mutually free slot


class AisAccessScheme(str, Enum):
    """AIS TDMA channel access schemes (ITU-R M.1371-6 Annexes 2, 3 & 6)."""

    SOTDMA = "sotdma"
    ITDMA = "itdma"
    RATDMA = "ratdma"
    FATDMA = "fatdma"
    CSTDMA = "cstdma"
    MSSA = "mssa"


class SotdmaPhase(str, Enum):
    """SOTDMA station operating phases (ITU-R M.1371-6 § A2-3.3.5)."""

    INITIALIZATION = "initialization"
    NETWORK_ENTRY = "network_entry"
    FIRST_FRAME = "first_frame"
    CONTINUOUS = "continuous"
    CHANGING_RI = "changing_ri"


@dataclass(slots=True)
class SotdmaSlotAllocation:
    """Single periodic SOTDMA transmission slot allocation within a 2250-slot frame."""

    channel: ChannelId
    nominal_slot: int
    transmission_slot: int
    timeout_frames: int
    si_half_width: int
    last_tx_frame: int = -1


def _si_slot_list(nominal_slot: int, half_width: int) -> list[int]:
    hw = max(1, half_width)
    return [(nominal_slot + delta) % SLOTS_PER_FRAME for delta in range(-hw, hw + 1)]


class SotdmaController:
    """SOTDMA & ITDMA periodic position-report controller (ITU-R M.1371-6 § A2-3.3.5, Table 16)."""

    def __init__(
        self,
        node_id: int,
        *,
        start_global_slot: int = 0,
        skip_init_listen: bool = False,
        rng: np.random.Generator | None = None,
    ) -> None:
        self.node_id: int = node_id
        self.rng: np.random.Generator = rng if rng is not None else np.random.default_rng()
        self.start_global_slot: int = start_global_slot
        self.init_end_global_slot: int = (
            start_global_slot if skip_init_listen else start_global_slot + SOTDMA_INIT_LISTEN_SLOTS
        )
        self.phase: SotdmaPhase = (
            SotdmaPhase.NETWORK_ENTRY if skip_init_listen else SotdmaPhase.INITIALIZATION
        )
        self._active_ri_s: float | None = None
        self._allocations: list[SotdmaSlotAllocation] = []
        # Pending first-frame ITDMA schedule: list of (global_slot, channel, ns, si_hw, tmo)
        self._first_frame_queue: deque[tuple[int, ChannelId, int, int, int]] = deque()
        # Slow-rate (Rr < 2/min, e.g., 3-min anchored) ITDMA next tx slot (§ A2-4.3)
        self._slow_itdma_next_global: int | None = None
        self._slow_itdma_channel: ChannelId = ChannelId.AIS1
        self.intentional_reuse_count: int = 0

    def _pick_slot_in_si(
        self,
        channel: ChannelId,
        nominal_slot: int,
        si_half_width: int,
        frame_map: AisFrameMap,
        own_position: GeoPoint | None,
        global_slot: int,
    ) -> ReuseCandidate | None:
        si = _si_slot_list(nominal_slot, si_half_width)
        candidates = select_candidate_slots(
            frame_map,
            channel,
            si,
            own_position=own_position,
            global_slot=global_slot,
            num_slots=1,
            min_candidates=AIS_MIN_CANDIDATE_SLOTS,
        )
        if not candidates:
            return None
        chosen_idx = int(self.rng.integers(0, len(candidates)))
        chosen = candidates[chosen_idx]
        if chosen.rule_level >= 1 and chosen.reused_owner_id is not None:
            frame_map.record_intentional_reuse(chosen.reused_owner_id, global_slot)
            self.intentional_reuse_count += 1
        return chosen

    def _clear_allocations(self, frame_map: AisFrameMap) -> None:
        for alloc in self._allocations:
            frame_map.release_internal(alloc.channel, alloc.transmission_slot)
        self._allocations.clear()
        self._first_frame_queue.clear()

    def _build_first_frame_schedule(
        self,
        current_global_slot: int,
        reporting_interval_s: float,
        frame_map: AisFrameMap,
        own_position: GeoPoint | None,
    ) -> None:
        """Execute Network Entry (§ A2-3.3.5.2) and populate First Frame ITDMA schedule."""
        self._clear_allocations(frame_map)
        self._active_ri_s = reporting_interval_s
        rr = 60.0 / reporting_interval_s

        # § A2-4.3 & Table 16 Note 2: Rr < 2/min uses ITDMA instead of SOTDMA
        if rr < 2.0:
            self.phase = SotdmaPhase.CONTINUOUS
            interval_slots = max(1, round(reporting_interval_s / SLOT_DURATION_S))
            offset = int(self.rng.integers(1, min(150, interval_slots) + 1))
            self._slow_itdma_next_global = current_global_slot + offset
            return

        self._slow_itdma_next_global = None
        rr_int = max(2, round(rr))
        ni = SLOTS_PER_FRAME / float(rr_int)
        si_hw = max(1, round(SOTDMA_SI_FRACTION * ni))

        # § A2-3.3.5.2.1: NSS randomly selected in [current_slot, current_slot + NI)
        nss_offset = int(self.rng.integers(0, max(1, round(ni))))
        first_ns_global = current_global_slot + nss_offset

        # Pre-compute the Rr nominal slots across the first frame alternating AIS1 / AIS2 (Table 16)
        planned: list[tuple[int, ChannelId, int, int, int]] = []
        for k in range(rr_int):
            ch = ChannelId.AIS1 if (k % 2 == 0) else ChannelId.AIS2
            ns_global = first_ns_global + round(k * ni)
            ns_slot = ns_global % SLOTS_PER_FRAME
            cand = self._pick_slot_in_si(
                ch, ns_slot, si_hw, frame_map, own_position, current_global_slot
            )
            nts_slot = cand.start_slot if cand is not None else ns_slot
            # Resolve NTS to nearest global_slot >= current_global_slot matching nts_slot near ns_global
            delta = (nts_slot - ns_slot + SLOTS_PER_FRAME // 2) % SLOTS_PER_FRAME - (
                SLOTS_PER_FRAME // 2
            )
            nts_global = max(current_global_slot, ns_global + delta)
            tmo = int(self.rng.integers(SOTDMA_TMO_MIN, SOTDMA_TMO_MAX + 1))
            frame_map.mark_internal(ch, nts_slot, tmo, self.node_id, current_global_slot)
            planned.append((nts_global, ch, ns_slot, si_hw, tmo))

        planned.sort(key=lambda item: item[0])
        self._first_frame_queue = deque(planned)
        self.phase = SotdmaPhase.FIRST_FRAME

    def step_slot(
        self,
        global_slot: int,
        reporting_interval_s: float,
        frame_map: AisFrameMap,
        own_position: GeoPoint | None,
    ) -> dict[str, Any] | None:
        """Advance SOTDMA/ITDMA state machine by 1 slot and return a TX event dict if due."""
        frame, slot = divmod(global_slot, SLOTS_PER_FRAME)

        # 1) Initialization 1-minute listening phase (§ A2-3.3.5.1)
        if self.phase == SotdmaPhase.INITIALIZATION:
            if global_slot < self.init_end_global_slot:
                return None
            self.phase = SotdmaPhase.NETWORK_ENTRY

        # 2) Network entry -> construct first-frame ITDMA schedule (§ A2-3.3.5.2)
        if self.phase == SotdmaPhase.NETWORK_ENTRY:
            self._build_first_frame_schedule(global_slot, reporting_interval_s, frame_map, own_position)

        # 3) First frame phase: ITDMA Message 3 with keep_flag=True (§ A2-3.3.5.3)
        if self.phase == SotdmaPhase.FIRST_FRAME:
            if not self._first_frame_queue:
                self.phase = SotdmaPhase.CONTINUOUS
            elif global_slot >= self._first_frame_queue[0][0]:
                nts_global, ch, ns_slot, si_hw, tmo = self._first_frame_queue.popleft()
                nts_slot = nts_global % SLOTS_PER_FRAME
                self._allocations.append(
                    SotdmaSlotAllocation(
                        channel=ch,
                        nominal_slot=ns_slot,
                        transmission_slot=nts_slot,
                        timeout_frames=tmo,
                        si_half_width=si_hw,
                        last_tx_frame=frame,
                    )
                )
                # Last transmission in first frame sets increment to 0 (§ A2-3.3.5.3.2)
                if self._first_frame_queue:
                    next_global = self._first_frame_queue[0][0]
                    slot_inc = max(1, min(8191, next_global - global_slot))
                else:
                    slot_inc = 0
                    self.phase = SotdmaPhase.CONTINUOUS

                return {
                    "node_id": self.node_id,
                    "access_scheme": AisAccessScheme.ITDMA,
                    "msg_type": 3,
                    "channel": ch,
                    "global_slot": global_slot,
                    "slot": slot,
                    "keep_flag": True,
                    "slot_increment": slot_inc,
                    "slot_timeout": tmo,
                    "slot_offset": 0,
                    "new_slot": None,
                    "new_timeout": None,
                }
            return None

        # 4) Handle persistent RI change (§ A2-3.3.5.5)
        if self._active_ri_s is not None and abs(reporting_interval_s - self._active_ri_s) > 1e-6:
            self.phase = SotdmaPhase.CHANGING_RI
            self._build_first_frame_schedule(global_slot, reporting_interval_s, frame_map, own_position)
            return None

        # 5) Slow periodic reporting (Rr < 2/min, e.g. 3 min anchored) via ITDMA (§ A2-4.3)
        if self._slow_itdma_next_global is not None:
            if global_slot >= self._slow_itdma_next_global:
                ch = self._slow_itdma_channel
                self._slow_itdma_channel = (
                    ChannelId.AIS2 if ch == ChannelId.AIS1 else ChannelId.AIS1
                )
                interval_slots = max(1, round(reporting_interval_s / SLOT_DURATION_S))
                self._slow_itdma_next_global = global_slot + interval_slots
                return {
                    "node_id": self.node_id,
                    "access_scheme": AisAccessScheme.ITDMA,
                    "msg_type": 3,
                    "channel": ch,
                    "global_slot": global_slot,
                    "slot": slot,
                    "keep_flag": False,
                    "slot_increment": min(8191, interval_slots),
                    "slot_timeout": 0,
                    "slot_offset": 0,
                    "new_slot": None,
                    "new_timeout": None,
                }
            return None

        # 6) Continuous operation phase (§ A2-3.3.5.4): SOTDMA Message 1
        for alloc in self._allocations:
            if alloc.transmission_slot == slot and alloc.last_tx_frame < frame:
                alloc.last_tx_frame = frame
                alloc.timeout_frames -= 1  # § A2-3.3.5.4.2
                reported_tmo = max(0, alloc.timeout_frames)

                if reported_tmo == 0:
                    # § A2-3.3.5.4.3: Select new NTS in SI around NS for next frame
                    old_nts = alloc.transmission_slot
                    frame_map.release_internal(alloc.channel, old_nts)
                    cand = self._pick_slot_in_si(
                        alloc.channel,
                        alloc.nominal_slot,
                        alloc.si_half_width,
                        frame_map,
                        own_position,
                        global_slot,
                    )
                    new_nts = cand.start_slot if cand is not None else alloc.nominal_slot
                    new_tmo = int(self.rng.integers(SOTDMA_TMO_MIN, SOTDMA_TMO_MAX + 1))
                    # § A2-3.3.5.4.3: slot_offset = NTSnew - NTScurrent + 2250
                    slot_offset = (new_nts - old_nts) + SLOTS_PER_FRAME
                    frame_map.mark_internal(alloc.channel, new_nts, new_tmo, self.node_id, global_slot)
                    alloc.transmission_slot = new_nts
                    alloc.timeout_frames = new_tmo
                    # Mark last_tx_frame = frame so new_nts isn't fired again in this same frame
                    alloc.last_tx_frame = frame
                    return {
                        "node_id": self.node_id,
                        "access_scheme": AisAccessScheme.SOTDMA,
                        "msg_type": 1,
                        "channel": alloc.channel,
                        "global_slot": global_slot,
                        "slot": slot,
                        "keep_flag": False,
                        "slot_increment": 0,
                        "slot_timeout": 0,
                        "slot_offset": slot_offset,
                        "new_slot": new_nts,
                        "new_timeout": new_tmo,
                    }

                return {
                    "node_id": self.node_id,
                    "access_scheme": AisAccessScheme.SOTDMA,
                    "msg_type": 1,
                    "channel": alloc.channel,
                    "global_slot": global_slot,
                    "slot": slot,
                    "keep_flag": False,
                    "slot_increment": 0,
                    "slot_timeout": reported_tmo,
                    "slot_offset": 0,
                    "new_slot": None,
                    "new_timeout": None,
                }

        return None


@dataclass(slots=True)
class RatdmaMessage:
    """Queued AIS RATDMA binary/safety/management message (ITU-R M.1371-6 § A2-3.3.4.2)."""

    msg_type: int
    num_slots: int
    payload_bits: int
    created_global_slot: int
    dest_node_id: int | None = None
    seq_num: int = 0
    priority: int = 4  # Level 1 highest, Level 4 lowest (§ A2-4.2.3)
    channel: ChannelId | None = None
    max_retries: int = RATDMA_ADDRESSED_DEFAULT_MAX_RETRIES
    retries_done: int = 0
    retransmit: bool = False


@dataclass(slots=True)
class _ActiveRatdmaState:
    message: RatdmaMessage
    channel: ChannelId
    candidate_globals: list[int]
    end_global_slot: int
    rta: int
    rtp2: float


@dataclass(slots=True)
class _PendingAckEntry:
    message: RatdmaMessage
    channel: ChannelId
    retry_due_global_slot: int


class RatdmaController:
    """p-persistent RATDMA controller with 20 slots/frame cap & addressed retries (M.1371-6)."""

    def __init__(
        self,
        node_id: int,
        *,
        rng: np.random.Generator | None = None,
        is_class_b_so: bool = False,
        is_base_station: bool = False,
    ) -> None:
        self.node_id: int = node_id
        self.rng: Any = rng if rng is not None else np.random.default_rng()
        self.is_class_b_so: bool = is_class_b_so
        self.is_base_station: bool = is_base_station

        self._queue: list[RatdmaMessage] = []
        self._active: _ActiveRatdmaState | None = None
        self._pending_acks: dict[tuple[int, int, int], _PendingAckEntry] = {}
        self._next_alt_channel: ChannelId = ChannelId.AIS1

        self._current_frame: int = 0
        self.slots_used_in_frame: int = 0
        self.rejected_cap_count: int = 0
        self.tx_count: int = 0
        self.ack_received_count: int = 0
        self.addressed_failed_count: int = 0

    def _sync_frame(self, global_slot: int) -> None:
        frame = global_slot // SLOTS_PER_FRAME
        if frame != self._current_frame:
            self._current_frame = frame
            self.slots_used_in_frame = 0

    @property
    def active_candidate_count(self) -> int:
        return len(self._active.candidate_globals) if self._active is not None else 0

    @property
    def current_prob_pct(self) -> float:
        return self._active.rtp2 if self._active is not None else 0.0

    def _check_frame_cap(self, msg: RatdmaMessage, global_slot: int) -> bool:
        """Enforce § A2-5.2.1: non-FATDMA <= 3 slots and mobile Msg 6/8/12/14 <= 20 slots/frame."""
        self._sync_frame(global_slot)
        if msg.num_slots < 1 or msg.num_slots > RATDMA_MAX_NON_FATDMA_SLOTS:
            return False
        if not self.is_base_station and msg.msg_type in RATDMA_CAPPED_MSG_TYPES:
            if (self.slots_used_in_frame + msg.num_slots) > AIS_RATDMA_MAX_SLOTS_PER_FRAME:
                self.rejected_cap_count += 1
                return False
        return True

    def _choose_channel(self, msg: RatdmaMessage) -> ChannelId:
        if msg.channel is not None:
            return msg.channel
        ch = self._next_alt_channel
        self._next_alt_channel = ChannelId.AIS2 if ch == ChannelId.AIS1 else ChannelId.AIS1
        return ch

    def _activate_next(
        self,
        frame_map: AisFrameMap,
        own_position: GeoPoint | None,
        current_global_slot: int,
    ) -> bool:
        if self._active is not None or not self._queue:
            return self._active is not None
        # Priority order (Level 1 highest), FIFO within same priority (§ A2-4.2.3)
        self._queue.sort(key=lambda m: (m.priority, m.created_global_slot))
        msg = self._queue.pop(0)
        ch = self._choose_channel(msg)
        si_globals = list(range(current_global_slot, current_global_slot + RATDMA_SI_SLOTS))
        si_mod = [g % SLOTS_PER_FRAME for g in si_globals]
        candidates = select_candidate_slots(
            frame_map,
            ch,
            si_mod,
            own_position=own_position,
            global_slot=current_global_slot,
            num_slots=msg.num_slots,
            min_candidates=AIS_MIN_CANDIDATE_SLOTS,
        )
        mod_to_global = {g % SLOTS_PER_FRAME: g for g in si_globals}
        cand_globals = sorted(mod_to_global[c.start_slot] for c in candidates if c.start_slot in mod_to_global)
        if not cand_globals:
            # Defer if no candidate slots available in this SI
            self._queue.insert(0, msg)
            return False

        rtcsc = len(cand_globals)
        rtps = min(RATDMA_MAX_START_PROB_PCT, 100.0 / float(rtcsc))
        self._active = _ActiveRatdmaState(
            message=msg,
            channel=ch,
            candidate_globals=cand_globals,
            end_global_slot=current_global_slot + RATDMA_SI_SLOTS,
            rta=0,
            rtp2=rtps,
        )
        return True

    def enqueue(
        self,
        msg: RatdmaMessage,
        *,
        frame_map: AisFrameMap,
        own_position: GeoPoint | None,
        current_global_slot: int,
    ) -> bool:
        """Validate and enqueue a RATDMA message; returns False if rejected by § A2-5.2.1."""
        if not self._check_frame_cap(msg, current_global_slot):
            return False
        self._queue.append(msg)
        self._activate_next(frame_map, own_position, current_global_slot)
        return True

    def on_ack_received(self, msg_type_acked: int, dest_node_id: int, seq_num: int) -> None:
        """Cancel pending retries when Msg 7 (for Msg 6) or Msg 13 (for Msg 12) is received."""
        key = (msg_type_acked, dest_node_id, seq_num)
        if key in self._pending_acks:
            del self._pending_acks[key]
            self.ack_received_count += 1

    def step_slot(
        self,
        global_slot: int,
        *,
        frame_map: AisFrameMap,
        own_position: GeoPoint | None,
    ) -> dict[str, Any] | None:
        """Execute one slot of p-persistent RATDMA (Table 14) and addressed retry timers."""
        self._sync_frame(global_slot)

        # 1) Check addressed Msg 6/12 retry timeouts (§ A2-5.3.1: 4 s wait, up to 3 retries)
        expired_keys: list[tuple[int, int, int]] = []
        for key, pending in list(self._pending_acks.items()):
            if global_slot >= pending.retry_due_global_slot:
                expired_keys.append(key)
        for key in expired_keys:
            pending = self._pending_acks.pop(key)
            msg = pending.message
            if msg.retries_done < msg.max_retries:
                retry_msg = RatdmaMessage(
                    msg_type=msg.msg_type,
                    num_slots=msg.num_slots,
                    payload_bits=msg.payload_bits,
                    created_global_slot=global_slot,
                    dest_node_id=msg.dest_node_id,
                    seq_num=msg.seq_num,
                    priority=msg.priority,
                    channel=pending.channel,
                    max_retries=msg.max_retries,
                    retries_done=msg.retries_done + 1,
                    retransmit=True,
                )
                if self._check_frame_cap(retry_msg, global_slot):
                    self._queue.append(retry_msg)
                else:
                    self.addressed_failed_count += 1
            else:
                self.addressed_failed_count += 1

        # 2) Ensure an active RATDMA transaction if queue non-empty
        if self._active is None:
            self._activate_next(frame_map, own_position, global_slot)
        if self._active is None:
            return None

        state = self._active
        # Drop any candidate slots in the past
        while state.candidate_globals and state.candidate_globals[0] < global_slot:
            state.candidate_globals.pop(0)

        if not state.candidate_globals:
            # Re-search SI if all candidates elapsed without TX
            msg = state.message
            self._active = None
            self._queue.insert(0, msg)
            self._activate_next(frame_map, own_position, global_slot)
            return None

        if state.candidate_globals[0] != global_slot:
            return None

        # Candidate slot reached: draw RTP1 ~ Uniform(0, 100) (Table 14)
        state.candidate_globals.pop(0)
        rtp1 = float(self.rng.uniform(0.0, 100.0))
        is_last_candidate = len(state.candidate_globals) == 0

        if rtp1 <= state.rtp2 or is_last_candidate:
            msg = state.message
            ch = state.channel
            self._active = None

            if not self._check_frame_cap(msg, global_slot):
                return None

            if not self.is_base_station and msg.msg_type in RATDMA_CAPPED_MSG_TYPES:
                self.slots_used_in_frame += msg.num_slots
            self.tx_count += 1

            # Register ACK timer for addressed Msg 6 / 12 (excluded for Class B SO, § A2-5.3.1)
            if (
                msg.msg_type in (6, 12)
                and msg.dest_node_id is not None
                and not self.is_class_b_so
                and msg.max_retries > 0
            ):
                ack_key = (msg.msg_type, msg.dest_node_id, msg.seq_num)
                self._pending_acks[ack_key] = _PendingAckEntry(
                    message=msg,
                    channel=ch,
                    retry_due_global_slot=global_slot + RATDMA_ADDRESSED_RETRY_WAIT_SLOTS,
                )

            return {
                "node_id": self.node_id,
                "access_scheme": AisAccessScheme.RATDMA,
                "msg_type": msg.msg_type,
                "channel": ch,
                "global_slot": global_slot,
                "slot": global_slot % SLOTS_PER_FRAME,
                "num_slots": msg.num_slots,
                "payload_bits": msg.payload_bits,
                "dest_node_id": msg.dest_node_id,
                "seq_num": msg.seq_num,
                "retransmit": msg.retransmit,
                "retries_done": msg.retries_done,
            }

        # Did not transmit in this candidate slot -> update Table 14 parameters
        state.rta += 1
        rtcsc = len(state.candidate_globals)
        # Maintain RTCSC + RTA >= 4 if remaining SI has slots
        if (rtcsc + state.rta) < AIS_MIN_CANDIDATE_SLOTS and (global_slot + 1) < state.end_global_slot:
            rem_globals = list(range(global_slot + 1, state.end_global_slot))
            rem_mod = [g % SLOTS_PER_FRAME for g in rem_globals]
            extra_cands = select_candidate_slots(
                frame_map,
                state.channel,
                rem_mod,
                own_position=own_position,
                global_slot=global_slot + 1,
                num_slots=state.message.num_slots,
                min_candidates=AIS_MIN_CANDIDATE_SLOTS,
            )
            mod_to_g = {g % SLOTS_PER_FRAME: g for g in rem_globals}
            existing_set = set(state.candidate_globals)
            for c in extra_cands:
                g = mod_to_g.get(c.start_slot)
                if g is not None and g not in existing_set:
                    state.candidate_globals.append(g)
                    existing_set.add(g)
            state.candidate_globals.sort()
            rtcsc = len(state.candidate_globals)

        # Table 14: RTPI = (100 - RTP2) / RTCSC; RTP2 += RTPI
        rtpi = (100.0 - state.rtp2) / float(max(1, rtcsc))
        state.rtp2 = min(100.0, state.rtp2 + rtpi)
        return None


@dataclass(frozen=True, slots=True)
class FatdmaReservation:
    """Base station FATDMA slot reservation (ITU-R M.1371-6 § A2-3.3.4.3, Table 15)."""

    base_node_id: int
    channel: ChannelId
    start_slot: int
    increment: int = 0
    block_size: int = 1
    timeout_frames: int = 5

    def __post_init__(self) -> None:
        if not (0 <= self.start_slot < SLOTS_PER_FRAME):
            raise ValueError(f"start_slot must be in [0, {SLOTS_PER_FRAME - 1}]")
        if not (0 <= self.increment <= 1125):
            raise ValueError(f"increment must be in [0, 1125], got {self.increment}")
        if not (1 <= self.block_size <= 5):
            raise ValueError(f"block_size must be in [1, 5], got {self.block_size}")

    def expand_slots(self) -> list[int]:
        """Return all slot indices reserved in one 2250-slot frame (Table 15)."""
        slots: list[int] = []
        if self.increment == 0:
            for offset in range(self.block_size):
                slots.append((self.start_slot + offset) % SLOTS_PER_FRAME)
            return slots

        cur = self.start_slot
        while cur < SLOTS_PER_FRAME:
            for offset in range(self.block_size):
                slots.append((cur + offset) % SLOTS_PER_FRAME)
            cur += self.increment
        return slots


class CstdmaController:
    """Class B 'CS' CSTDMA 10-CP carrier-sense controller (ITU-R M.1371-6 Annex 6)."""

    def __init__(
        self,
        node_id: int,
        *,
        start_global_slot: int = 0,
        rng: np.random.Generator | None = None,
    ) -> None:
        self.node_id: int = node_id
        self.rng: np.random.Generator = rng if rng is not None else np.random.default_rng()
        self._noise_history: dict[ChannelId, deque[tuple[int, float]]] = {
            ChannelId.AIS1: deque(),
            ChannelId.AIS2: deque(),
        }
        self._next_channel: ChannelId = ChannelId.AIS1
        self._current_channel: ChannelId = ChannelId.AIS1
        self._candidate_periods: list[int] = []
        self._next_ntt_global: int = start_global_slot
        self._cycle_completed: bool = True
        self.tx_count: int = 0
        self.abandoned_count: int = 0

    @property
    def current_candidate_periods(self) -> tuple[int, ...]:
        return tuple(self._candidate_periods)

    @property
    def current_channel(self) -> ChannelId:
        return self._current_channel

    @property
    def next_ntt_global_slot(self) -> int:
        return self._next_ntt_global

    def record_background_noise(
        self,
        channel: ChannelId,
        noise_dbm: float,
        global_slot: int,
    ) -> None:
        """Record a measured background noise sample into the 60 s rolling window (§ A6-4.3.1.3)."""
        hist = self._noise_history[channel]
        cutoff = global_slot - CSTDMA_NOISE_HISTORY_SLOTS
        while hist and hist[0][0] <= cutoff:
            hist.popleft()
        hist.append((global_slot, noise_dbm))

    def cs_threshold_dbm(self, channel: ChannelId) -> float:
        """Return dynamic CS detection threshold clamped to [-107, -77] dBm (§ A6-4.3.1.3)."""
        hist = self._noise_history[channel]
        if not hist:
            return CSTDMA_MIN_THRESHOLD_DBM
        min_bg = min(val for _, val in hist)
        raw = min_bg + CSTDMA_THRESHOLD_OFFSET_DB
        return max(CSTDMA_MIN_THRESHOLD_DBM, min(CSTDMA_MAX_THRESHOLD_DBM, raw))

    def schedule_next_report(
        self,
        ntt_global_slot: int,
        reporting_interval_s: float,
        frame_map: AisFrameMap,
        *,
        channel: ChannelId | None = None,
    ) -> list[int]:
        """Select 10 random distinct CPs in TI = min(RI/3, 10 s) centered on NTT (Table 41)."""
        ch = channel if channel is not None else self._next_channel
        self._current_channel = ch
        self._next_channel = ChannelId.AIS2 if ch == ChannelId.AIS1 else ChannelId.AIS1

        ti_s = min(reporting_interval_s / 3.0, CSTDMA_MAX_TI_S)
        ti_slots = max(CSTDMA_NUM_CP, round(ti_s / SLOT_DURATION_S))
        half = ti_slots // 2
        start_g = max(0, ntt_global_slot - half)
        end_g = start_g + ti_slots

        # Exclude slots marked UNAVAILABLE by Msg 20 (§ A6-4.3.1.5)
        eligible: list[int] = []
        for g in range(start_g, end_g):
            entry = frame_map.get_entry(ch, g % SLOTS_PER_FRAME)
            if entry is not None and entry.ownership == AisSlotOwnership.FATDMA_BASE:
                continue
            eligible.append(g)

        num_pick = min(CSTDMA_NUM_CP, len(eligible))
        if num_pick > 0:
            picked = self.rng.choice(eligible, size=num_pick, replace=False)
            self._candidate_periods = sorted(int(x) for x in picked)
        else:
            self._candidate_periods = []

        self._cycle_completed = False
        ri_slots = max(1, round(reporting_interval_s / SLOT_DURATION_S))
        self._next_ntt_global = ntt_global_slot + ri_slots
        if not self._candidate_periods:
            self._cycle_completed = True
            self.abandoned_count += 1
        return list(self._candidate_periods)

    def is_cp_slot(self, global_slot: int) -> bool:
        """Return True if global_slot is the next pending candidate period."""
        return not self._cycle_completed and bool(self._candidate_periods) and self._candidate_periods[0] == global_slot

    def evaluate_slot(
        self,
        global_slot: int,
        *,
        sensed_power_dbm: float,
        frame_map: AisFrameMap,
    ) -> dict[str, Any] | None:
        """Perform carrier sense at a CP slot (Table 41); transmit on first FREE CP or abandon."""
        if self._cycle_completed:
            return None

        # Discard any missed CPs in the past
        while self._candidate_periods and self._candidate_periods[0] < global_slot:
            self._candidate_periods.pop(0)

        if not self._candidate_periods:
            self._cycle_completed = True
            self.abandoned_count += 1
            return None

        if self._candidate_periods[0] != global_slot:
            return None

        self._candidate_periods.pop(0)
        ch = self._current_channel

        # Check Msg 20 UNAVAILABLE right before transmitting (§ A6-4.3.1.5)
        entry = frame_map.get_entry(ch, global_slot % SLOTS_PER_FRAME)
        is_unavailable = entry is not None and entry.ownership == AisSlotOwnership.FATDMA_BASE

        threshold = self.cs_threshold_dbm(ch)
        if not is_unavailable and sensed_power_dbm <= threshold:
            self._cycle_completed = True
            self._candidate_periods.clear()
            self.tx_count += 1
            return {
                "node_id": self.node_id,
                "access_scheme": AisAccessScheme.CSTDMA,
                "msg_type": 18,
                "channel": ch,
                "global_slot": global_slot,
                "slot": global_slot % SLOTS_PER_FRAME,
                "power_w": AIS_TX_POWER_W["class_b_cs"],
                "tx_start_offset_us": CSTDMA_TX_START_TA_US,
                "cs_threshold_dbm": threshold,
                "sensed_power_dbm": sensed_power_dbm,
            }

        # Busy or unavailable: if that was the 10th (last) CP, abandon report (Table 41 rule 3)
        if not self._candidate_periods:
            self._cycle_completed = True
            self.abandoned_count += 1
        return None


@dataclass(slots=True)
class _BaseMsg27Control:
    disable_msg27: bool = False
    last_msg4_slot: int = -1
    sw_corner: GeoPoint | None = None
    ne_corner: GeoPoint | None = None


class MssaMsg27Controller:
    """Satellite long-range AIS Msg 27 controller via MSSA on CH75/76 (ITU-R M.1371-6 Annex 3)."""

    def __init__(
        self,
        node_id: int,
        vessel_class: VesselClass,
        *,
        start_global_slot: int = 0,
        initial_channel: ChannelId = ChannelId.CH75,
        rng: np.random.Generator | None = None,
    ) -> None:
        if vessel_class not in (VesselClass.CLASS_A, VesselClass.CLASS_B_SO):
            raise ValueError(
                f"Msg 27 is only supported by Class A and Class B 'SO' (§ A3-2.2), got {vessel_class}"
            )
        if initial_channel not in (ChannelId.CH75, ChannelId.CH76):
            raise ValueError(f"Msg 27 initial_channel must be CH75 or CH76, got {initial_channel}")
        self.node_id: int = node_id
        self.vessel_class: VesselClass = vessel_class
        self.rng: np.random.Generator = rng if rng is not None else np.random.default_rng()
        self._next_channel: ChannelId = initial_channel
        self._next_due_global: int = start_global_slot
        self._scheduled_tx_global: int | None = None
        self._base_controls: dict[int, _BaseMsg27Control] = {}
        self.tx_count: int = 0

    def on_base_msg4(self, base_id: int, disable_msg27: bool, global_slot: int) -> None:
        """Record Msg 4 'transmission control for AIS satellite message' flag (§ A3-2.3.3)."""
        ctrl = self._base_controls.setdefault(base_id, _BaseMsg27Control())
        ctrl.disable_msg27 = disable_msg27
        ctrl.last_msg4_slot = global_slot

    def on_base_msg23_area(
        self,
        base_id: int,
        sw_corner: GeoPoint,
        ne_corner: GeoPoint,
        global_slot: int,
    ) -> None:
        """Record Msg 23 station-type-10 base station coverage rectangle (§ A3-2.3.3, § A2-4.1.3)."""
        _ = global_slot
        ctrl = self._base_controls.setdefault(base_id, _BaseMsg27Control())
        ctrl.sw_corner = sw_corner
        ctrl.ne_corner = ne_corner

    @staticmethod
    def _point_in_box(pos: GeoPoint, sw: GeoPoint, ne: GeoPoint) -> bool:
        lat_ok = sw.lat_deg <= pos.lat_deg <= ne.lat_deg
        if sw.lon_deg <= ne.lon_deg:
            lon_ok = sw.lon_deg <= pos.lon_deg <= ne.lon_deg
        else:
            # Antimeridian wrap
            lon_ok = pos.lon_deg >= sw.lon_deg or pos.lon_deg <= ne.lon_deg
        return lat_ok and lon_ok

    def is_disabled_by_base(self, own_position: GeoPoint | None, global_slot: int) -> bool:
        """Return True iff inside a base control area with active Msg 4 disable (< 3 min old)."""
        if own_position is None:
            return False
        for ctrl in self._base_controls.values():
            if not ctrl.disable_msg27 or ctrl.last_msg4_slot < 0:
                continue
            if ctrl.sw_corner is None or ctrl.ne_corner is None:
                continue
            if (global_slot - ctrl.last_msg4_slot) >= MSG27_BASE_CONTROL_TIMEOUT_SLOTS:
                continue
            if self._point_in_box(own_position, ctrl.sw_corner, ctrl.ne_corner):
                return True
        return False

    def _select_mssa_slot(
        self,
        current_global_slot: int,
        frame_map: AisFrameMap,
        own_position: GeoPoint | None,
    ) -> int:
        """MSSA (§ A3-2.3.2): pick a slot FREE on both AIS1 & AIS2 to avoid missing/blocking AIS."""
        window_globals = list(
            range(current_global_slot, current_global_slot + MSG27_MSSA_SEARCH_WINDOW_SLOTS)
        )
        window_mod = [g % SLOTS_PER_FRAME for g in window_globals]
        candidates = select_candidate_slots(
            frame_map,
            ChannelId.AIS1,
            window_mod,
            own_position=own_position,
            global_slot=current_global_slot,
            num_slots=1,
            min_candidates=AIS_MIN_CANDIDATE_SLOTS,
        )
        # Prefer pure Rule-0 slots (FREE on both AIS1 and AIS2)
        rule0 = [c for c in candidates if c.rule_level == 0]
        pool = rule0 if rule0 else candidates
        mod_to_g = {g % SLOTS_PER_FRAME: g for g in window_globals}
        if pool:
            chosen = pool[int(self.rng.integers(0, len(pool)))]
            return mod_to_g.get(chosen.start_slot, current_global_slot)
        return current_global_slot

    def step_slot(
        self,
        global_slot: int,
        *,
        frame_map: AisFrameMap,
        own_position: GeoPoint | None,
        power_w: float,
    ) -> dict[str, Any] | None:
        """Step Msg 27 MSSA schedule; alternates CH75/CH76 every 3 min unless base-disabled."""
        if self.is_disabled_by_base(own_position, global_slot):
            self._scheduled_tx_global = None
            if global_slot >= self._next_due_global:
                self._next_due_global = global_slot + 1
            return None

        if self._scheduled_tx_global is None and global_slot >= self._next_due_global:
            self._scheduled_tx_global = self._select_mssa_slot(global_slot, frame_map, own_position)

        if self._scheduled_tx_global is not None and global_slot == self._scheduled_tx_global:
            ch = self._next_channel
            self._next_channel = ChannelId.CH76 if ch == ChannelId.CH75 else ChannelId.CH75
            self._scheduled_tx_global = None
            # Advance nominal cadence by exact 3 min (6750 slots) without cumulative MSSA search drift
            self._next_due_global += MSG27_INTERVAL_SLOTS
            if self._next_due_global <= global_slot:
                self._next_due_global = global_slot + MSG27_INTERVAL_SLOTS
            self.tx_count += 1
            return {
                "node_id": self.node_id,
                "access_scheme": AisAccessScheme.MSSA,
                "msg_type": 27,
                "channel": ch,
                "global_slot": global_slot,
                "slot": global_slot % SLOTS_PER_FRAME,
                "power_w": power_w,
                "data_bits": MSG27_DATA_BITS,
                "buffer_bits": MSG27_BUFFER_BITS,
                "active_bits": MSG27_ACTIVE_BITS,
            }

        return None
