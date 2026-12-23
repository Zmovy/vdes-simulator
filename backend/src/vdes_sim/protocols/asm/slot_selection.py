"""ASM frame map, message payload tables, FATDMA Msg 7 & 5-level AIS-protection slot selection.

Normative references:
- ITU-R M.2092-2 Table 7, Table 15, Table 18, Table 24 (ASM Link IDs 1–7, channels, guard times)
- ITU-R M.2092-2 § A3-4.3.6 (Slot state definitions: Unavailable, Allocated, Free)
- ITU-R M.2092-2 § A3-4.5.3, Fig. 16 (5-level AIS-protection candidate slot selection, SI=235, >=8)
- ITU-R M.2092-2 § A3-5.3 (Per-channel 2250-slot rolling channel loading measurement)
- ITU-R M.2092-2 Tables 25–33 (ASM Message IDs 0–7, application data bit limits, Msg 7 FATDMA)
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum

from vdes_sim.core.constants import (
    ASM_SELECTION_INTERVAL_SLOTS,
    LINK_ID_SPECS,
    SLOTS_PER_FRAME,
)
from vdes_sim.core.types import ChannelId, GeoPoint, SlotState, SlotStateView
from vdes_sim.phy.geometry import haversine_distance_nm

# Normative ASM slot selection & message constants (ITU-R M.2092-2 Annex 3)
ASM_CHANNELS: tuple[ChannelId, ChannelId] = (ChannelId.ASM1, ChannelId.ASM2)
ASM_MIN_CANDIDATE_SLOTS: int = 8  # § A3-4.5.3, Table 19
ASM_MAX_SINGLE_PACKET_SLOTS: int = 3  # § A3-4.4.3.3, § A3-6.1
ASM_ACK_LINK_ID: int = 5  # § A3-7.8 (Message 5 always uses Link ID 5)
ASM_DLM_LINK_ID: int = 5  # § A3-7.10 (Message 7 always uses Link ID 5)
ASM_FATDMA_RANGE_NM: float = 120.0  # § A3-7.10 footnote 8
ASM_FATDMA_MAX_BLOCK_SLOTS: int = 15  # Table 33
ASM_FATDMA_ALLOWED_INCREMENTS: tuple[int, ...] = (
    0,
    30,
    45,
    50,
    75,
    90,
    125,
    150,
    225,
    250,
    375,
    450,
    750,
    1125,
)  # Table 33

_AIS_CHANNELS: tuple[ChannelId, ChannelId] = (ChannelId.AIS1, ChannelId.AIS2)
_VDE_CHANNELS: tuple[ChannelId, ...] = (
    ChannelId.VDE_TER_LOWER,
    ChannelId.VDE_TER_UPPER,
    ChannelId.VDE_SAT_PAIR_A_UL,
    ChannelId.VDE_SAT_PAIR_A_DL,
    ChannelId.VDE_SAT_PAIR_B_UL,
    ChannelId.VDE_SAT_PAIR_B_DL,
    ChannelId.VDE_SAT_PAIR_C_UL,
    ChannelId.VDE_SAT_PAIR_C_DL,
    ChannelId.VDE_SAT_PAIR_D_UL,
    ChannelId.VDE_SAT_PAIR_D_DL,
    ChannelId.VDE_SAT_PAIR_E_UL,
    ChannelId.VDE_SAT_PAIR_E_DL,
    ChannelId.VDE_SAT_PAIR_F_UL,
    ChannelId.VDE_SAT_PAIR_F_DL,
)


class AsmMessageType(IntEnum):
    """ASM Message Identifiers (ITU-R M.2092-2 Table 25)."""

    AIS_ASM_BROADCAST = 0
    SCHEDULED_BROADCAST = 1
    BROADCAST = 2
    SCHEDULED_ADDRESSED = 3
    ADDRESSED = 4
    ACK = 5
    MULTICAST = 6
    DLM = 7


# Maximum application data bits per ASM message type and Link ID (ITU-R M.2092-2 Tables 26–32)
ASM_APPLICATION_DATA_BITS: dict[AsmMessageType, dict[int, int]] = {
    AsmMessageType.AIS_ASM_BROADCAST: {1: 296, 2: 808, 3: 1320, 5: 200, 6: 584, 7: 968},  # Table 26
    AsmMessageType.SCHEDULED_BROADCAST: {1: 256, 2: 768, 3: 1280, 5: 160, 6: 544, 7: 928},  # Table 27
    AsmMessageType.BROADCAST: {1: 296, 2: 808, 3: 1320, 4: 864, 5: 200, 6: 584, 7: 968},  # Table 28
    AsmMessageType.SCHEDULED_ADDRESSED: {1: 224, 2: 736, 3: 1248, 5: 128, 6: 512, 7: 896},  # Table 29
    AsmMessageType.ADDRESSED: {1: 264, 2: 776, 3: 1288, 4: 832, 5: 168, 6: 552, 7: 936},  # Table 30
    AsmMessageType.MULTICAST: {1: 224, 2: 736, 3: 1248, 5: 128, 6: 512, 7: 896},  # Table 32
}


def opposite_asm_channel(channel: ChannelId) -> ChannelId:
    """Return the companion ASM channel (ASM1 <-> ASM2)."""
    if channel == ChannelId.ASM1:
        return ChannelId.ASM2
    if channel == ChannelId.ASM2:
        return ChannelId.ASM1
    raise ValueError(f"Expected ASM1 or ASM2, got {channel}")


def select_single_packet_link_id(
    payload_bits: int,
    msg_type: AsmMessageType,
    *,
    use_fec: bool = True,
    satellite: bool = False,
) -> int | None:
    """Select the smallest-slot ASM Link ID (1–7) that fits payload_bits in a single packet.

    Returns None when payload_bits exceeds 3-slot single-packet capacity (requiring MITDMA).
    """
    if payload_bits <= 0:
        raise ValueError(f"payload_bits must be positive, got {payload_bits}")
    cap_map = ASM_APPLICATION_DATA_BITS.get(msg_type)
    if cap_map is None:
        raise ValueError(f"Message type {msg_type} does not carry variable application data")

    if satellite:
        sat_cap = cap_map.get(4)
        if sat_cap is not None and payload_bits <= sat_cap:
            return 4
        return None

    order = (5, 6, 7) if use_fec else (1, 2, 3)
    for lid in order:
        if payload_bits <= cap_map[lid]:
            return lid
    return None


@dataclass(frozen=True, slots=True)
class AsmFatdmaReservation:
    """ASM Data Link Management (Message 7) reservation block (ITU-R M.2092-2 Table 33)."""

    base_node_id: int
    channel: ChannelId | None  # ASM1, ASM2, or None meaning both ASM1 and ASM2
    offset: int
    num_slots: int
    timeout_minutes: int
    increment: int = 0

    def __post_init__(self) -> None:
        if not (1 <= self.num_slots <= ASM_FATDMA_MAX_BLOCK_SLOTS):
            raise ValueError(f"Msg 7 num_slots must be in [1, 15], got {self.num_slots}")
        if self.increment not in ASM_FATDMA_ALLOWED_INCREMENTS:
            raise ValueError(f"Msg 7 increment {self.increment} not in Table 33 allowed set")
        if self.timeout_minutes < 1 or self.timeout_minutes > 15:
            raise ValueError(f"Msg 7 timeout_minutes must be in [1, 15], got {self.timeout_minutes}")


@dataclass(slots=True)
class _AsmSlotEntry:
    """Internal per-slot reservation entry in an ASM frame map."""

    state: SlotState
    owner_id: int
    expiry_global_slot: int


@dataclass(frozen=True, slots=True)
class AsmCandidateSlot:
    """Eligible candidate start slot (or multi-slot block) selected via § A3-4.5.3."""

    start_slot: int
    rule_level: int  # 1..5 per M.2092-2 § A3-4.5.3 & Fig. 16


@dataclass(frozen=True, slots=True)
class AsmCandidateSelection:
    """Outcome of Fig. 16 5-level ASM candidate slot selection within an SI."""

    candidates: list[AsmCandidateSlot]
    sufficient: bool
    highest_rule_used: int
    found_count: int

    @property
    def reschedule_required(self) -> bool:
        return not self.sufficient


class AsmFrameMap:
    """Per-station 2250-slot dual-channel (ASM1 & ASM2) frame map & 1-min load tracker."""

    def __init__(self) -> None:
        self._slots: dict[ChannelId, list[_AsmSlotEntry | None]] = {
            ChannelId.ASM1: [None] * SLOTS_PER_FRAME,
            ChannelId.ASM2: [None] * SLOTS_PER_FRAME,
        }
        # Known shore base stations heard via AIS Msg 4 (Table 33 footnote 8)
        self._shore_positions: dict[int, tuple[GeoPoint, int]] = {}
        # Rolling 2250-slot detected activity per channel (§ A3-5.3)
        self._detected_order: dict[ChannelId, deque[int]] = {
            ChannelId.ASM1: deque(),
            ChannelId.ASM2: deque(),
        }
        self._detected_set: dict[ChannelId, set[int]] = {
            ChannelId.ASM1: set(),
            ChannelId.ASM2: set(),
        }

    def register_shore_position(
        self, base_node_id: int, position: GeoPoint, global_slot: int
    ) -> None:
        """Record shore station coordinates from AIS Msg 4 for 120 NM Msg 7 validation."""
        self._shore_positions[base_node_id] = (position, global_slot)

    def record_detected_activity(
        self, channel: ChannelId, global_slot: int, *, num_slots: int = 1
    ) -> None:
        """Record detected ASM transmission slots for per-channel 1-min load (§ A3-5.3)."""
        if channel not in ASM_CHANNELS:
            return
        q = self._detected_order[channel]
        seen = self._detected_set[channel]
        for offset in range(num_slots):
            gs = global_slot + offset
            if gs not in seen:
                seen.add(gs)
                q.append(gs)
        self._prune_detected(channel, global_slot + num_slots - 1)

    def _prune_detected(self, channel: ChannelId, current_global_slot: int) -> None:
        cutoff = current_global_slot - SLOTS_PER_FRAME + 1
        q = self._detected_order[channel]
        seen = self._detected_set[channel]
        while q and q[0] < cutoff:
            old = q.popleft()
            seen.discard(old)

    def channel_load_ratio(self, channel: ChannelId, current_global_slot: int) -> float:
        """Return fraction of past 2250 slots with detected ASM activity on channel (§ A3-5.3)."""
        if channel not in ASM_CHANNELS:
            return 0.0
        self._prune_detected(channel, current_global_slot)
        return len(self._detected_set[channel]) / float(SLOTS_PER_FRAME)

    def mark_internal(
        self,
        channel: ChannelId,
        start_slot: int,
        owner_id: int,
        global_slot: int,
        *,
        num_slots: int = 1,
        duration_slots: int = SLOTS_PER_FRAME,
    ) -> None:
        """Mark own internal TX slot(s) (UNAVAILABLE on all ASM/VDE channels per § A3-4.3.6)."""
        expiry = global_slot + max(num_slots, duration_slots)
        for offset in range(num_slots):
            s = (start_slot + offset) % SLOTS_PER_FRAME
            self._slots[channel][s] = _AsmSlotEntry(SlotState.INTERNAL_TX, owner_id, expiry)

    def release_internal(self, channel: ChannelId, start_slot: int, *, num_slots: int = 1) -> None:
        """Release own internal TX slot(s) back to FREE."""
        for offset in range(num_slots):
            s = (start_slot + offset) % SLOTS_PER_FRAME
            entry = self._slots[channel][s]
            if entry is not None and entry.state == SlotState.INTERNAL_TX:
                self._slots[channel][s] = None

    def mark_external_allocated(
        self,
        channel: ChannelId,
        start_slot: int,
        owner_id: int,
        global_slot: int,
        *,
        num_slots: int = 1,
        duration_slots: int = SLOTS_PER_FRAME,
    ) -> None:
        """Mark slot(s) externally allocated by another ASM station (§ A3-4.3.6)."""
        expiry = global_slot + max(num_slots, duration_slots)
        for offset in range(num_slots):
            s = (start_slot + offset) % SLOTS_PER_FRAME
            existing = self._slots[channel][s]
            if existing is not None and existing.state in (
                SlotState.INTERNAL_TX,
                SlotState.UNAVAILABLE,
            ):
                if global_slot < existing.expiry_global_slot:
                    continue
            self._slots[channel][s] = _AsmSlotEntry(SlotState.ALLOCATED, owner_id, expiry)

    def mark_unavailable(
        self,
        channel: ChannelId,
        start_slot: int,
        global_slot: int,
        *,
        owner_id: int = -1,
        num_slots: int = 1,
        duration_slots: int = SLOTS_PER_FRAME,
    ) -> None:
        """Mark slot(s) UNAVAILABLE (e.g., MITDMA pre-allocation § A3-4.5.7.2 or FATDMA Msg 7)."""
        expiry = global_slot + max(num_slots, duration_slots)
        for offset in range(num_slots):
            s = (start_slot + offset) % SLOTS_PER_FRAME
            existing = self._slots[channel][s]
            if (
                existing is not None
                and existing.state == SlotState.INTERNAL_TX
                and global_slot < existing.expiry_global_slot
            ):
                continue
            self._slots[channel][s] = _AsmSlotEntry(SlotState.UNAVAILABLE, owner_id, expiry)

    def apply_fatdma_msg7(
        self,
        reservation: AsmFatdmaReservation,
        rx_global_slot: int,
        own_position: GeoPoint | None,
    ) -> bool:
        """Apply ASM Message 7 FATDMA reservation if shore station is within 120 NM (Table 33)."""
        shore_rec = self._shore_positions.get(reservation.base_node_id)
        if shore_rec is None or own_position is None:
            return False
        dist_nm = haversine_distance_nm(own_position, shore_rec[0])
        if dist_nm > ASM_FATDMA_RANGE_NM:
            return False

        channels = ASM_CHANNELS if reservation.channel is None else (reservation.channel,)
        duration_slots = reservation.timeout_minutes * SLOTS_PER_FRAME
        first_slot = (rx_global_slot + reservation.offset) % SLOTS_PER_FRAME

        starts: list[int] = []
        if reservation.increment == 0:
            starts.append(first_slot)
        else:
            cur = first_slot
            visited: set[int] = set()
            while cur not in visited:
                visited.add(cur)
                starts.append(cur)
                cur = (cur + reservation.increment) % SLOTS_PER_FRAME

        for ch in channels:
            for st in starts:
                self.mark_unavailable(
                    ch,
                    st,
                    rx_global_slot,
                    owner_id=reservation.base_node_id,
                    num_slots=reservation.num_slots,
                    duration_slots=duration_slots,
                )
        return True

    def get_slot_state(self, channel: ChannelId, slot: int, global_slot: int) -> SlotState:
        """Return effective SlotState for (channel, slot) at global_slot (auto-expiring stale entries)."""
        s = slot % SLOTS_PER_FRAME
        entry = self._slots[channel][s]
        if entry is None:
            return SlotState.FREE
        if global_slot >= entry.expiry_global_slot:
            self._slots[channel][s] = None
            return SlotState.FREE
        return entry.state

    def to_slot_state_view(self, node_id: int, global_slot: int) -> SlotStateView:
        """Export ASM1 & ASM2 slot states as SlotStateView for cross-layer VDE/coupling queries."""
        states: dict[ChannelId, dict[int, SlotState]] = {}
        for ch in ASM_CHANNELS:
            ch_map: dict[int, SlotState] = {}
            for s in range(SLOTS_PER_FRAME):
                st = self.get_slot_state(ch, s, global_slot)
                if st != SlotState.FREE:
                    ch_map[s] = st
            states[ch] = ch_map
        return SlotStateView(node_id=node_id, states_by_channel=states)


def classify_asm_slot_rule(
    frame_map: AsmFrameMap,
    tx_channel: ChannelId,
    slot: int,
    global_slot: int,
    external_view: SlotStateView | None = None,
) -> int | None:
    """Classify a single slot into § A3-4.5.3 Rules 1–5, or None if ineligible/unavailable.

    Normative rules (M.2092-2 § A3-4.3.6 & § A3-4.5.3):
    - Slot MUST be FREE on tx_channel and NOT UNAVAILABLE/INTERNAL_TX on any VDES channel.
    - Rule 1: FREE on all VDES channels (AIS1, AIS2, other ASM, all co-located VDE).
    - Rule 2: FREE on AIS1, AIS2, and other ASM; FREE or ALLOCATED on VDE channel(s).
    - Rule 3: FREE on AIS1 and AIS2; FREE or ALLOCATED on other ASM and VDE channel(s).
    - Rule 4: One AIS channel FREE, other AIS channel AVAILABLE; other ASM & VDE FREE/ALLOCATED.
    - Rule 5: Both AIS1 and AIS2 AVAILABLE; other ASM & VDE FREE/ALLOCATED.
    """
    s = slot % SLOTS_PER_FRAME
    other_asm = opposite_asm_channel(tx_channel)

    tx_state = frame_map.get_slot_state(tx_channel, s, global_slot)
    if tx_state != SlotState.FREE:
        return None
    if external_view is not None:
        ext_tx_state = external_view.get_state(tx_channel, s)
        if ext_tx_state != SlotState.FREE:
            return None

    other_asm_state = frame_map.get_slot_state(other_asm, s, global_slot)
    if external_view is not None:
        ext_other = external_view.get_state(other_asm, s)
        if ext_other in (SlotState.UNAVAILABLE, SlotState.INTERNAL_TX):
            other_asm_state = ext_other
        elif other_asm_state == SlotState.FREE:
            other_asm_state = ext_other

    if other_asm_state in (SlotState.UNAVAILABLE, SlotState.INTERNAL_TX):
        return None

    # Check AIS1 and AIS2 states (from co-located AIS SlotStateView if provided)
    ais_free = 0
    ais_avail = 0
    if external_view is None:
        ais_free = 2
    else:
        for ais_ch in _AIS_CHANNELS:
            st = external_view.get_state(ais_ch, s)
            if st in (SlotState.UNAVAILABLE, SlotState.INTERNAL_TX):
                return None
            if st == SlotState.FREE:
                ais_free += 1
            elif st in (SlotState.AVAILABLE, SlotState.ALLOCATED):
                ais_avail += 1
            else:
                return None

    # Check co-located VDE-TER / VDE-SAT channels
    all_vde_free = True
    if external_view is not None:
        for vde_ch in _VDE_CHANNELS:
            if vde_ch not in external_view.states_by_channel:
                continue
            st = external_view.get_state(vde_ch, s)
            if st in (SlotState.UNAVAILABLE, SlotState.INTERNAL_TX):
                return None
            if st != SlotState.FREE:
                all_vde_free = False

    other_asm_free = other_asm_state == SlotState.FREE

    if ais_free == 2:
        if other_asm_free and all_vde_free:
            return 1
        if other_asm_free:
            return 2
        return 3
    if ais_free == 1 and ais_avail == 1:
        return 4
    if ais_avail == 2:
        return 5
    return None


def select_asm_candidate_slots(
    frame_map: AsmFrameMap,
    tx_channel: ChannelId,
    si_slots: Sequence[int],
    *,
    global_slot: int = 0,
    external_view: SlotStateView | None = None,
    num_slots: int = 1,
    min_candidates: int = ASM_MIN_CANDIDATE_SLOTS,
) -> AsmCandidateSelection:
    """Select ASM candidate slots within SI strictly following M.2092-2 § A3-4.5.3 & Fig. 16.

    Evaluates Rules 1 through 5 sequentially; stops adding lower-priority rules as soon as
    the candidate set contains at least min_candidates (default 8). If fewer than
    min_candidates exist even after Rule 5, returns sufficient=False (reschedule required).
    """
    if not (1 <= num_slots <= ASM_MAX_SINGLE_PACKET_SLOTS):
        raise ValueError(f"ASM packet num_slots must be in [1, 3], got {num_slots}")

    buckets: dict[int, list[tuple[int, AsmCandidateSlot]]] = {r: [] for r in range(1, 6)}
    seen_starts: set[int] = set()

    for order_idx, raw_slot in enumerate(si_slots):
        start_s = raw_slot % SLOTS_PER_FRAME
        if start_s in seen_starts:
            continue
        seen_starts.add(start_s)

        block_rule = 1
        eligible = True
        for offset in range(num_slots):
            r = classify_asm_slot_rule(
                frame_map,
                tx_channel,
                (start_s + offset) % SLOTS_PER_FRAME,
                global_slot,
                external_view=external_view,
            )
            if r is None:
                eligible = False
                break
            if r > block_rule:
                block_rule = r

        if eligible:
            buckets[block_rule].append((order_idx, AsmCandidateSlot(start_s, block_rule)))

    accumulated: list[tuple[int, AsmCandidateSlot]] = []
    highest_rule = 1
    for rule in range(1, 6):
        highest_rule = rule
        accumulated.extend(buckets[rule])
        if len(accumulated) >= min_candidates:
            accumulated.sort(key=lambda item: item[0])
            return AsmCandidateSelection(
                candidates=[c for _, c in accumulated],
                sufficient=True,
                highest_rule_used=highest_rule,
                found_count=len(accumulated),
            )

    # Fewer than min_candidates after all 5 rules -> reschedule transmission (Fig. 16)
    return AsmCandidateSelection(
        candidates=[],
        sufficient=False,
        highest_rule_used=5,
        found_count=len(accumulated),
    )


def validate_asm_link_id(link_id: int) -> None:
    """Validate that link_id is a normative ASM Link ID in 1..7 (Table 7)."""
    if link_id not in range(1, 8) or link_id not in LINK_ID_SPECS:
        raise ValueError(f"Invalid ASM Link ID {link_id}; expected 1..7 (M.2092-2 Table 7)")
