"""VDE-TER TDMA hierarchy, default Lower/Upper Leg slotmap, LC use map, and RAC slot selection.

Normative references:
- ITU-R M.2092-2 § A4-4.1, Fig. 23 (Hexslot = 6 slots, 6 TDMA channels, 15 hexslots/TDMA frame, 25 frames/min)
- ITU-R M.2092-2 § A4-4.8, § A4-4.12–4.14, Figs. 25–28 (Slot functions & default Lower/Upper Leg LC maps)
- ITU-R M.2092-2 Table 35, Tables 40–41, Tables 48–51 (Message IDs, slot functions, overhead constants)
- ITU-R M.2092-2 § A4-4.21 & § A4-4.21.1 (5-level AIS/ASM-protection RAC candidate slot selection, SI=235, >=8)
- ITU-R M.2092-2 § A4-4.24 (Logical channel use map: 3-frame idle release & 3-frame internal hold)
- ITU-R M.2092-2 § A4-4.25 (Unused LC slots in current TDMA frame borrowed as RAC candidate slots)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from vdes_sim.core.constants import (
    SLOTS_PER_FRAME,
    VDE_TER_DC_SLOTS_PER_TDMA_FRAME,
    VDE_TER_FRAG_HEADER_BYTES,
    VDE_TER_HEXSLOT_SLOTS,
    VDE_TER_TDMA_FRAME_HEXSLOTS,
    VDE_TER_TDMA_FRAMES_PER_MIN,
)
from vdes_sim.core.types import ChannelId, SlotState, SlotStateView

# Normative VDE-TER link-layer constants (ITU-R M.2092-2 Annex 4)
VDE_TER_CHANNELS: tuple[ChannelId, ChannelId] = (
    ChannelId.VDE_TER_LOWER,
    ChannelId.VDE_TER_UPPER,
)
VDE_TER_SLOTS_PER_TDMA_FRAME: int = (
    VDE_TER_HEXSLOT_SLOTS * VDE_TER_TDMA_FRAME_HEXSLOTS
)  # 6 * 15 = 90 slots (§ A4-4.1.3)
VDE_TER_DEFAULT_RAC_SI_SLOTS: int = 235  # § A4-4.21, § A4-4.21.1
VDE_TER_MIN_RAC_CANDIDATES: int = 8  # § A4-4.21.1
VDE_TER_BBSC_LINK_ID: int = 11  # § A4-4.8.1 (BBSC always uses Link ID 11)
VDE_TER_LC_IDLE_RELEASE_FRAMES: int = 3  # § A4-4.24
VDE_TER_LC_INTERNAL_HOLD_FRAMES: int = 3  # § A4-4.24
VDE_TER_NO_RESOURCE_LC: int = 255  # Table 37 Fields 5 & 6
VDE_TER_MAX_FRAGS_PER_TDMA_FRAME: int = VDE_TER_DC_SLOTS_PER_TDMA_FRAME  # 14 (Tables 49-51)
VDE_TER_MAX_RETRIES: int = 3  # § A4-4.18, § A4-4.21, § A4-4.27
VDE_TER_MAX_MISSED_ACK_FRAMES: int = 3  # § A4-4.18
VDE_TER_CRC_BYTES: int = 4  # § A2-1.2.5, § A4-4.10 (CRC-32)
VDE_TER_MSG_92_HEADER_BYTES: int = 13  # Table 40 (1+2+4+1+4+1)
VDE_TER_MSG_92_OVERHEAD_BYTES: int = VDE_TER_MSG_92_HEADER_BYTES + VDE_TER_CRC_BYTES  # 17 B
VDE_TER_MSG_93_HEADER_BYTES: int = 12  # Table 41 (1+2+4+1+4)
VDE_TER_MSG_93_OVERHEAD_BYTES: int = VDE_TER_MSG_93_HEADER_BYTES + VDE_TER_CRC_BYTES  # 16 B
# Tables 49-51 list 14 B active header fields + 1 B reserved Session ID; SPEC.md § 2.3.3 & § 4
# standardize on VDE_TER_FRAG_HEADER_BYTES (14 B) + 4 B CRC-32 = 18 B to match analytical bounds.
VDE_TER_FRAG_OVERHEAD_BYTES: int = VDE_TER_FRAG_HEADER_BYTES + VDE_TER_CRC_BYTES  # 18 B

_AIS_CHANNELS: tuple[ChannelId, ChannelId] = (ChannelId.AIS1, ChannelId.AIS2)
_ASM_CHANNELS: tuple[ChannelId, ChannelId] = (ChannelId.ASM1, ChannelId.ASM2)
_OTHER_VDE_SAT_CHANNELS: tuple[ChannelId, ...] = (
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


class SlotFunction(IntEnum):
    """VDE-TER logical channel slot functions (ITU-R M.2092-2 Table 48)."""

    BBSC = 0  # Bulletin board signalling channel
    RAC = 1  # Random access channel
    ASC = 2  # Announcement signalling channel
    DC = 3  # Data channel
    DSCH = 4  # Data signalling channel
    RC = 5  # Ranging channel (reserved)


class VdeTerMessageType(IntEnum):
    """VDE-TER Link Layer message identifiers (ITU-R M.2092-2 Table 35)."""

    MAC = 0
    RESOURCE_ALLOCATION = 4
    ACK_NACK = 13
    TBB_START = 20
    TBB_CONT = 21
    TBB_END = 22
    START_FRAGMENT = 74
    CONT_FRAGMENT = 75
    END_FRAGMENT = 76
    PADDING = 81
    RESOURCE_REQUEST = 90
    SHORT_DATA_ACK = 92
    SHORT_DATA_NO_ACK = 93


@dataclass(frozen=True, slots=True)
class TdmaCoords:
    """Decomposed VDE-TER TDMA coordinates for a global slot (ITU-R M.2092-2 § A4-4.1, Fig. 23)."""

    frame: int  # 1-minute UTC frame index (>= 0)
    tdma_frame: int  # TDMA frame index within minute (0..24)
    global_tdma_frame: int  # Monotonic TDMA frame index (frame * 25 + tdma_frame)
    tdma_channel: int  # Interleaved TDMA channel (0..5)
    tdma_slot: int  # Slot index within TDMA frame / hexslot offset (0..14)
    hexslot: int  # Hexslot index within minute (0..374)
    slot_in_min: int  # Slot index within minute (0..2249)
    global_slot: int  # Monotonic global slot index (>= 0)


def slot_to_tdma_coords(global_slot: int) -> TdmaCoords:
    """Convert a monotonic global slot index into VDE-TER TDMA hierarchy coordinates."""
    if global_slot < 0:
        raise ValueError(f"global_slot must be non-negative, got {global_slot}")
    frame, slot_in_min = divmod(global_slot, SLOTS_PER_FRAME)
    tdma_frame, offset_in_tdma = divmod(slot_in_min, VDE_TER_SLOTS_PER_TDMA_FRAME)
    tdma_slot, tdma_channel = divmod(offset_in_tdma, VDE_TER_HEXSLOT_SLOTS)
    hexslot = slot_in_min // VDE_TER_HEXSLOT_SLOTS
    global_tdma_frame = frame * VDE_TER_TDMA_FRAMES_PER_MIN + tdma_frame
    return TdmaCoords(
        frame=frame,
        tdma_frame=tdma_frame,
        global_tdma_frame=global_tdma_frame,
        tdma_channel=tdma_channel,
        tdma_slot=tdma_slot,
        hexslot=hexslot,
        slot_in_min=slot_in_min,
        global_slot=global_slot,
    )


def tdma_coords_to_slot(frame: int, tdma_frame: int, tdma_channel: int, tdma_slot: int) -> int:
    """Convert VDE-TER TDMA hierarchy coordinates back to a monotonic global slot index."""
    if frame < 0:
        raise ValueError(f"frame must be >= 0, got {frame}")
    if not (0 <= tdma_frame < VDE_TER_TDMA_FRAMES_PER_MIN):
        raise ValueError(f"tdma_frame must be in [0, 24], got {tdma_frame}")
    if not (0 <= tdma_channel < VDE_TER_HEXSLOT_SLOTS):
        raise ValueError(f"tdma_channel must be in [0, 5], got {tdma_channel}")
    if not (0 <= tdma_slot < VDE_TER_TDMA_FRAME_HEXSLOTS):
        raise ValueError(f"tdma_slot must be in [0, 14], got {tdma_slot}")
    return (
        frame * SLOTS_PER_FRAME
        + tdma_frame * VDE_TER_SLOTS_PER_TDMA_FRAME
        + tdma_slot * VDE_TER_HEXSLOT_SLOTS
        + tdma_channel
    )


@dataclass(frozen=True, slots=True)
class VdeTerSlotEntry:
    """Mapping entry of a single 1-minute slot to its VDE-TER LC ID and SlotFunction."""

    channel: ChannelId
    slot_in_min: int
    tdma_frame: int
    tdma_channel: int
    tdma_slot: int
    lc_id: int
    function: SlotFunction


@dataclass(frozen=True, slots=True)
class LogicalChannelInfo:
    """Metadata describing a single logical channel in the VDE-TER slotmap."""

    lc_id: int
    channel: ChannelId
    tdma_channel: int
    function: SlotFunction


class VdeTerSlotmap:
    """2250-slot Lower Leg (PC0) and Upper Leg (PC1) default VDE-TER slotmap (Figs. 27–28)."""

    def __init__(self) -> None:
        self._entries: dict[ChannelId, list[VdeTerSlotEntry]] = {
            ChannelId.VDE_TER_LOWER: [],
            ChannelId.VDE_TER_UPPER: [],
        }
        self._lc_info: dict[int, LogicalChannelInfo] = {}
        self._build_default_maps()

    @classmethod
    def default(cls) -> VdeTerSlotmap:
        """Create the normative default 100 kHz Lower & Upper Leg slotmap (Figs. 27–28)."""
        return cls()

    def _build_default_maps(self) -> None:
        # Lower Leg (PC0, 157.2375 MHz) — ITU-R M.2092-2 Fig. 27:
        #   TDMA 0: slots 0..2 -> BBSC (LC 0); slots 3..14 -> RAC (LC 1, 12 slots/frame)
        #   TDMA k (1..5): slots 0..13 -> DC (LC 2*k); slot 14 -> DSCH (LC 2*k + 1)
        # Upper Leg (PC1, 161.8375 MHz) — ITU-R M.2092-2 Fig. 28:
        #   TDMA 0: slots 0..2 -> BBSC (LC 12); slots 3,5,7,9,11,13 -> RAC (LC 13, 6 slots);
        #           slots 4,6,8,10,12,14 -> ASC (LC 14, 6 slots)
        #   TDMA k (1..5): slots 0..13 -> DC (LC 13 + 2*k); slot 14 -> DSCH (LC 14 + 2*k)
        for slot_in_min in range(SLOTS_PER_FRAME):
            c = slot_to_tdma_coords(slot_in_min)

            # Lower Leg (PC0)
            if c.tdma_channel == 0:
                if c.tdma_slot < 3:
                    lc_low, fn_low = 0, SlotFunction.BBSC
                else:
                    lc_low, fn_low = 1, SlotFunction.RAC
            else:
                if c.tdma_slot < VDE_TER_DC_SLOTS_PER_TDMA_FRAME:
                    lc_low, fn_low = 2 * c.tdma_channel, SlotFunction.DC
                else:
                    lc_low, fn_low = 2 * c.tdma_channel + 1, SlotFunction.DSCH

            self._entries[ChannelId.VDE_TER_LOWER].append(
                VdeTerSlotEntry(
                    channel=ChannelId.VDE_TER_LOWER,
                    slot_in_min=slot_in_min,
                    tdma_frame=c.tdma_frame,
                    tdma_channel=c.tdma_channel,
                    tdma_slot=c.tdma_slot,
                    lc_id=lc_low,
                    function=fn_low,
                )
            )
            self._lc_info.setdefault(
                lc_low,
                LogicalChannelInfo(lc_low, ChannelId.VDE_TER_LOWER, c.tdma_channel, fn_low),
            )

            # Upper Leg (PC1)
            if c.tdma_channel == 0:
                if c.tdma_slot < 3:
                    lc_up, fn_up = 12, SlotFunction.BBSC
                elif (c.tdma_slot - 3) % 2 == 0:
                    lc_up, fn_up = 13, SlotFunction.RAC
                else:
                    lc_up, fn_up = 14, SlotFunction.ASC
            else:
                if c.tdma_slot < VDE_TER_DC_SLOTS_PER_TDMA_FRAME:
                    lc_up, fn_up = 13 + 2 * c.tdma_channel, SlotFunction.DC
                else:
                    lc_up, fn_up = 14 + 2 * c.tdma_channel, SlotFunction.DSCH

            self._entries[ChannelId.VDE_TER_UPPER].append(
                VdeTerSlotEntry(
                    channel=ChannelId.VDE_TER_UPPER,
                    slot_in_min=slot_in_min,
                    tdma_frame=c.tdma_frame,
                    tdma_channel=c.tdma_channel,
                    tdma_slot=c.tdma_slot,
                    lc_id=lc_up,
                    function=fn_up,
                )
            )
            self._lc_info.setdefault(
                lc_up,
                LogicalChannelInfo(lc_up, ChannelId.VDE_TER_UPPER, c.tdma_channel, fn_up),
            )

    def get_entry(self, channel: ChannelId, slot_in_min: int) -> VdeTerSlotEntry:
        """Look up slot entry for a physical VDE-TER channel and 1-minute slot index."""
        if channel not in self._entries:
            raise ValueError(f"Unsupported VDE-TER channel: {channel}")
        return self._entries[channel][slot_in_min % SLOTS_PER_FRAME]

    def get_lc_info(self, lc_id: int) -> LogicalChannelInfo:
        """Return physical channel, TDMA channel, and slot function for an LC ID (0..24)."""
        if lc_id not in self._lc_info:
            raise KeyError(f"Unknown VDE-TER logical channel ID: {lc_id}")
        return self._lc_info[lc_id]

    def get_data_lc_pairs(self, *, duplex: bool, direction: str) -> list[tuple[int, int]]:
        """Return valid (lc_tx_dc, lc_rx_dsch) pairs with matching TDMA channel (§ A4-4.17).

        Args:
            duplex: True for Duplex (DC and DSCH on opposite physical legs, Fig. 30);
                False for Simplex (DC and DSCH on same physical leg, Fig. 29).
            direction: One of "ship_to_shore", "shore_to_ship", "ship_to_ship_direct",
                "lower", or "upper".
        """
        if direction == "ship_to_shore":
            if duplex:
                return [(2 * k, 14 + 2 * k) for k in range(1, 6)]
            return [(2 * k, 2 * k + 1) for k in range(1, 6)]
        if direction == "shore_to_ship":
            if duplex:
                return [(13 + 2 * k, 2 * k + 1) for k in range(1, 6)]
            return [(2 * k, 2 * k + 1) for k in range(1, 6)]
        if direction in ("ship_to_ship_direct", "upper"):
            return [(13 + 2 * k, 14 + 2 * k) for k in range(1, 6)]
        if direction == "lower":
            return [(2 * k, 2 * k + 1) for k in range(1, 6)]
        raise ValueError(f"Unknown direction: {direction}")

    def get_all_data_lcs(self, channel: ChannelId | None = None) -> list[int]:
        """Return all DC logical channel IDs (optionally filtered by physical channel)."""
        return sorted(
            info.lc_id
            for info in self._lc_info.values()
            if info.function == SlotFunction.DC and (channel is None or info.channel == channel)
        )

    def dc_slots_for_lc_in_tdma_frame(self, lc_id: int, global_tdma_frame: int) -> list[int]:
        """Return the 14 global slot indices for DC lc_id in global_tdma_frame."""
        info = self.get_lc_info(lc_id)
        if info.function != SlotFunction.DC:
            raise ValueError(f"LC {lc_id} is not a DC logical channel ({info.function})")
        frame, tdma_frame = divmod(global_tdma_frame, VDE_TER_TDMA_FRAMES_PER_MIN)
        return [
            tdma_coords_to_slot(frame, tdma_frame, info.tdma_channel, tdma_slot)
            for tdma_slot in range(VDE_TER_DC_SLOTS_PER_TDMA_FRAME)
        ]

    def dsch_slot_for_lc_in_tdma_frame(self, lc_id: int, global_tdma_frame: int) -> int:
        """Return the single global DSCH slot index (tdma_slot=14) for DSCH lc_id."""
        info = self.get_lc_info(lc_id)
        if info.function != SlotFunction.DSCH:
            raise ValueError(f"LC {lc_id} is not a DSCH logical channel ({info.function})")
        frame, tdma_frame = divmod(global_tdma_frame, VDE_TER_TDMA_FRAMES_PER_MIN)
        return tdma_coords_to_slot(
            frame, tdma_frame, info.tdma_channel, VDE_TER_DC_SLOTS_PER_TDMA_FRAME
        )

    def summary_counts(self, channel: ChannelId) -> dict[SlotFunction, int]:
        """Return total slot count per SlotFunction over one 2250-slot frame on channel."""
        counts: dict[SlotFunction, int] = {fn: 0 for fn in SlotFunction}
        for entry in self._entries[channel]:
            counts[entry.function] += 1
        return counts


@dataclass(slots=True)
class _LcLease:
    """Active lease record for a single data LC in LogicalChannelUseMap (§ A4-4.24)."""

    start_tdma_frame: int
    free_from_tdma_frame: int
    owner_node_id: int | None
    internal: bool


class LogicalChannelUseMap:
    """Per-station Logical Channel Use Map tracking LC reservation & 3-frame idle release (§ A4-4.24).

    Normative rules:
    - External assignment (#4 with delay >= 1): reserved starting at active_frame = rx_frame + delay
      and automatically released to FREE after 3 consecutive TDMA frames without renewed assignment
      (i.e., free starting at active_frame + 3).
    - Internal assignment: reserved for the current TDMA frame and the following 3 TDMA frames
      (i.e., free starting at tdma_frame + 4).
    """

    def __init__(self, slotmap: VdeTerSlotmap) -> None:
        self._slotmap = slotmap
        self._leases: dict[int, _LcLease] = {}

    def mark_external_assigned(
        self,
        lc_id: int,
        rx_tdma_frame: int,
        *,
        delay: int = 1,
        owner_node_id: int | None = None,
    ) -> None:
        """Record an observed external #4 LC assignment taking effect after delay TDMA frames."""
        if delay < 1:
            raise ValueError(f"Resource allocation delay must be >= 1, got {delay}")
        active_frame = rx_tdma_frame + delay
        free_from = active_frame + VDE_TER_LC_IDLE_RELEASE_FRAMES
        existing = self._leases.get(lc_id)
        if existing is not None and rx_tdma_frame < existing.free_from_tdma_frame:
            # Extend an active lease without shortening its start or expiry
            existing.free_from_tdma_frame = max(existing.free_from_tdma_frame, free_from)
            existing.owner_node_id = owner_node_id
            return
        self._leases[lc_id] = _LcLease(
            start_tdma_frame=active_frame,
            free_from_tdma_frame=free_from,
            owner_node_id=owner_node_id,
            internal=False,
        )

    def mark_internal_assigned(
        self, lc_id: int, tdma_frame: int, *, owner_node_id: int | None = None
    ) -> None:
        """Record own station use of lc_id for tdma_frame + 3 following TDMA frames (§ A4-4.24)."""
        free_from = tdma_frame + VDE_TER_LC_INTERNAL_HOLD_FRAMES + 1
        existing = self._leases.get(lc_id)
        if existing is not None and tdma_frame < existing.free_from_tdma_frame:
            existing.start_tdma_frame = min(existing.start_tdma_frame, tdma_frame)
            existing.free_from_tdma_frame = max(existing.free_from_tdma_frame, free_from)
            existing.internal = True
            existing.owner_node_id = owner_node_id
            return
        self._leases[lc_id] = _LcLease(
            start_tdma_frame=tdma_frame,
            free_from_tdma_frame=free_from,
            owner_node_id=owner_node_id,
            internal=True,
        )

    def release_lc(self, lc_id: int) -> None:
        """Explicitly release an LC back to FREE (e.g. upon explicit EDN or shore de-allocation)."""
        self._leases.pop(lc_id, None)

    def is_lc_free(self, lc_id: int, current_tdma_frame: int) -> bool:
        """Return True if lc_id is currently FREE in current_tdma_frame."""
        lease = self._leases.get(lc_id)
        if lease is None:
            return True
        return not (lease.start_tdma_frame <= current_tdma_frame < lease.free_from_tdma_frame)

    def free_data_lcs(self, channel: ChannelId, current_tdma_frame: int) -> list[int]:
        """Return all data LC IDs on channel that are FREE in current_tdma_frame."""
        return [
            lc_id
            for lc_id in self._slotmap.get_all_data_lcs(channel)
            if self.is_lc_free(lc_id, current_tdma_frame)
        ]


@dataclass(frozen=True, slots=True)
class VdeTerRacCandidate:
    """Single eligible VDE-TER RAC candidate slot produced by § A4-4.21.1 / § A4-4.25."""

    global_slot: int
    slot_in_min: int
    rule_level: int  # 1..5 per § A4-4.21.1
    is_borrowed_lc: bool = False
    lc_id: int = 1


@dataclass(frozen=True, slots=True)
class VdeTerRacSelection:
    """Result of 5-level VDE-TER RAC candidate slot selection within an SI."""

    candidates: list[VdeTerRacCandidate]
    sufficient: bool
    highest_rule_used: int
    found_count: int

    @property
    def reschedule_required(self) -> bool:
        return not self.sufficient


def classify_vde_ter_rac_slot_rule(
    tx_channel: ChannelId,
    slot_in_min: int,
    *,
    external_view: SlotStateView | None = None,
    own_vde_busy_slots: set[int] | None = None,
) -> int | None:
    """Classify a candidate RAC slot into § A4-4.21.1 Rules 1–5, or None if UNAVAILABLE.

    Normative rules (ITU-R M.2092-2 § A4-4.21.1 & § A3-4.3.6):
    - Slot MUST be FREE on VDE channels and NOT UNAVAILABLE/INTERNAL_TX on any VDES channel.
    - Rule 1: FREE on all VDES channels (AIS1, AIS2, ASM1, ASM2, VDE).
    - Rule 2: FREE on AIS1, AIS2, and VDE; ALLOCATED on one ASM channel, FREE on the other.
    - Rule 3: FREE on AIS1, AIS2, and VDE; ALLOCATED on both ASM channels.
    - Rule 4: FREE on one AIS channel and AVAILABLE on the other; FREE/ALLOCATED on ASM & FREE on VDE.
    - Rule 5: AVAILABLE on both AIS channels; FREE/ALLOCATED on ASM & FREE on VDE.
    """
    s = slot_in_min % SLOTS_PER_FRAME
    if own_vde_busy_slots is not None and s in own_vde_busy_slots:
        return None

    if external_view is None:
        return 1

    # Check VDE-TER and co-located VDE-SAT channels: must be FREE (not UNAVAILABLE/INTERNAL_TX/ALLOCATED)
    for vde_ch in (*VDE_TER_CHANNELS, *_OTHER_VDE_SAT_CHANNELS):
        if vde_ch == tx_channel or vde_ch in external_view.states_by_channel:
            st = external_view.get_state(vde_ch, s)
            if st != SlotState.FREE:
                return None

    # Check AIS1 and AIS2
    ais_free = 0
    ais_avail = 0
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

    # Check ASM1 and ASM2
    asm_alloc = 0
    for asm_ch in _ASM_CHANNELS:
        st = external_view.get_state(asm_ch, s)
        if st in (SlotState.UNAVAILABLE, SlotState.INTERNAL_TX):
            return None
        if st in (SlotState.ALLOCATED, SlotState.AVAILABLE):
            asm_alloc += 1
        elif st != SlotState.FREE:
            return None

    if ais_free == 2:
        if asm_alloc == 0:
            return 1
        if asm_alloc == 1:
            return 2
        return 3
    if ais_free == 1 and ais_avail == 1:
        return 4
    if ais_avail == 2:
        return 5
    return None


def select_vde_ter_rac_candidates(
    slotmap: VdeTerSlotmap,
    tx_channel: ChannelId,
    current_global_slot: int,
    *,
    si_slots: int = VDE_TER_DEFAULT_RAC_SI_SLOTS,
    external_view: SlotStateView | None = None,
    own_vde_busy_slots: set[int] | None = None,
    lc_use_map: LogicalChannelUseMap | None = None,
    enable_idle_lc_borrowing: bool = False,
    min_candidates: int = VDE_TER_MIN_RAC_CANDIDATES,
) -> VdeTerRacSelection:
    """Gather VDE-TER RAC candidate slots in [current_global_slot, current_global_slot + si_slots).

    Implements § A4-4.21.1 5-level AIS/ASM protection and § A4-4.25 idle LC borrowing:
    - Native SlotFunction.RAC slots within SI are always considered.
    - When enable_idle_lc_borrowing=True and lc_use_map is provided, remaining DC slots of
      LCs marked FREE in the CURRENT TDMA frame ONLY (never next TDMA frame) are also added
      to the candidate pool and subjected to the same § A4-4.21.1 5-level rules.
    """
    if si_slots <= 0:
        raise ValueError(f"si_slots must be > 0, got {si_slots}")

    cur_coords = slot_to_tdma_coords(current_global_slot)
    current_tdma_frame = cur_coords.global_tdma_frame
    current_tdma_frame_end = (current_tdma_frame + 1) * VDE_TER_SLOTS_PER_TDMA_FRAME

    free_lcs_current_frame: set[int] = set()
    if enable_idle_lc_borrowing and lc_use_map is not None:
        free_lcs_current_frame = set(lc_use_map.free_data_lcs(tx_channel, current_tdma_frame))

    buckets: dict[int, list[VdeTerRacCandidate]] = {r: [] for r in range(1, 6)}

    for gs in range(current_global_slot, current_global_slot + si_slots):
        s_min = gs % SLOTS_PER_FRAME
        entry = slotmap.get_entry(tx_channel, s_min)

        is_native_rac = entry.function == SlotFunction.RAC
        is_borrowed_dc = (
            enable_idle_lc_borrowing
            and entry.function == SlotFunction.DC
            and gs < current_tdma_frame_end
            and entry.lc_id in free_lcs_current_frame
        )
        if not (is_native_rac or is_borrowed_dc):
            continue

        rule = classify_vde_ter_rac_slot_rule(
            tx_channel,
            s_min,
            external_view=external_view,
            own_vde_busy_slots=own_vde_busy_slots,
        )
        if rule is None:
            continue

        buckets[rule].append(
            VdeTerRacCandidate(
                global_slot=gs,
                slot_in_min=s_min,
                rule_level=rule,
                is_borrowed_lc=is_borrowed_dc,
                lc_id=entry.lc_id,
            )
        )

    accumulated: list[VdeTerRacCandidate] = []
    highest_rule = 1
    for rule in range(1, 6):
        highest_rule = rule
        accumulated.extend(buckets[rule])
        if len(accumulated) >= min_candidates:
            accumulated.sort(key=lambda c: c.global_slot)
            return VdeTerRacSelection(
                candidates=accumulated,
                sufficient=True,
                highest_rule_used=highest_rule,
                found_count=len(accumulated),
            )

    return VdeTerRacSelection(
        candidates=[],
        sufficient=False,
        highest_rule_used=5,
        found_count=len(accumulated),
    )
