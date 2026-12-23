"""VDE-SAT Channel Pairs A-F, 3-subframe SBB Slotmap, Guard Slot deduction, and DSCH mapping.

Normative references:
- ITU-R M.2092-2 Table 64 & Tables 67-69 (Channel Pairs A-F; Pair E UL 157.2125 MHz authoritative)
- ITU-R M.2092-2 § A5-2.8 & Fig. 49 (Half-duplex vs Full-duplex satellite operation)
- ITU-R M.2092-2 § A5-3.5 (Logical channel slot functions: BBSC, ASC, DSCH, RAC, DC, Empty)
- ITU-R M.2092-2 § A5-3.6 & Fig. 51 (Automatic Guard Slot insertion & RAC deduction)
- ITU-R M.2092-2 § A5-3.7 & Figs. 52-53 (Default 810 + 720 + 720 = 2250 SBB slotmap)
- ITU-R M.2092-2 § A5-3.8 & Fig. 54 (6 x 5-slot DSCH subchannels mapped 1:1 to DC0..DC5)
- ITU-R M.2092-2 Tables 9-11, 65, 77-79, 86-91 (Link IDs, message types, header overheads)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, IntEnum

from vdes_sim.core.constants import (
    LINK_ID_SPECS,
    SLOTS_PER_FRAME,
    VDE_SAT_FRAG_HEADER_BYTES,
)
from vdes_sim.core.types import ChannelId

# Normative VDE-SAT protocol constants (ITU-R M.2092-2 Annex 5)
VDE_SAT_BBSC_LINK_ID: int = 32  # § A5-3.5.1, Table 11 (15-slot BPSK/CDMA SF=8)
VDE_SAT_ASC_LINK_ID: int = 32  # § A5-3.5.2, Table 11 (15-slot BPSK/CDMA SF=8)
VDE_SAT_DSCH_LINK_ID: int = 20  # § A5-3.5.3, Table 9 (5-slot QPSK/CDMA SF=16)
VDE_SAT_DEFAULT_RAC_LINK_ID: int = 20  # § A5-3.5.4, Table 9
VDE_SAT_ADDITIONAL_RAC_LINK_IDS: tuple[int, ...] = (21, 22, 23, 24)  # Table 72 Field 12
VDE_SAT_UL_DC_LINK_IDS: tuple[int, ...] = (21, 22, 23, 24)  # Table 9 (50 kHz UL)
VDE_SAT_DL_LONG_LINK_IDS_BY_BW: dict[int, tuple[int, ...]] = {
    50: (25, 26, 27),  # Table 10 (50 kHz 90-slot)
    100: (28,),  # Table 10 (100 kHz 90-slot)
    150: (29,),  # Table 10 (150 kHz 90-slot)
}
VDE_SAT_DL_SHORT_LINK_IDS_50KHZ: tuple[int, ...] = (32, 33, 34)  # Table 11 (50 kHz 15-slot)

VDE_SAT_CRC32_BYTES: int = 4  # § A2-1.2.5 (32-bit CRC for Link IDs 21-29, 32-34)
VDE_SAT_CRC16_BYTES: int = 2  # Table 9 (16-bit CRC for Link ID 20)
VDE_SAT_VAR_SHORT_HEADER_BYTES: int = 11  # Tables 90-91 (Type 1 + Size 2 + Src 4 + Dst 4)
VDE_SAT_LINK20_SHORT_DATA_BYTES: int = 1  # Tables 86-87 (#33 / #23)
VDE_SAT_LINK20_NO_DEST_DATA_BYTES: int = 5  # Table 88 (#24..28)

VDE_SAT_DC_COUNT_PER_SUBFRAME: int = 6  # Figs. 52-54 (DC0..DC5)
VDE_SAT_DSCH_SUBCHANNEL_SLOTS: int = 5  # § A5-3.8, Fig. 54 (6 x 5 = 30 slots)
VDE_SAT_DEFAULT_RAC_SI_UNITS: int = 12  # Table 72 Field 7 (12 x 15 = 180 slots)
VDE_SAT_RAC_SI_STEP_SLOTS: int = 15  # Table 72 Field 7 (multiples of 15 slots)
VDE_SAT_RAC_WINDOW_SLOTS: int = 15 * SLOTS_PER_FRAME  # Table 72 Field 8 (15-min window = 33750)
VDE_SAT_DEFAULT_MAX_RETRIES: int = 3  # Table 72 Field 10, § A5-3.11, § A5-3.12, § A5-3.14
VDE_SAT_NO_RESOURCE_LC: int = 255  # Table 76 (LC == 255 indicates no resource)
VDE_SAT_UL_ACK_WINDOW_BITS: int = 200  # Table 82 Field 8 (25 bytes = 200 bursts)
VDE_SAT_DL_ACK_REDUNDANT_SUBFRAMES: int = 3  # Table 80 Fields 5-7 (masks 0, 1, 2)
VDE_SAT_DEFAULT_BBSC_BURSTS: int = 6  # 90 / 15 = 6 Link ID 32 bursts (SBB #1..#6)
VDE_SAT_DEFAULT_ASC_BURSTS: int = 6  # 90 / 15 = 6 Link ID 32 bursts per subframe

# Default SBB slot sizes (Table 67 Field 5: 90, 90, 30, 90, 90, 90, 90, 30, 30, 180)
VDE_SAT_DEFAULT_SBB_SLOT_SIZES: tuple[int, ...] = (90, 90, 30, 90, 90, 90, 90, 30, 30, 180)


class ChannelPairId(str, Enum):
    """VDE-SAT default SBB frequency channel pairs A-F (ITU-R M.2092-2 Table 64)."""

    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"
    F = "F"


class SatSlotFunction(IntEnum):
    """VDE-SAT logical channel slot functions (ITU-R M.2092-2 Table 67 Field 6 + § A5-3.6 GS)."""

    BBSC = 0
    ASC = 1
    DSCH = 2
    RAC = 3
    DC = 4
    EMPTY = 5
    GUARD = 6  # Inserted automatically before UL->DL change-overs on half-duplex satellites


class VdeSatMessageType(IntEnum):
    """VDE-SAT link-layer message type IDs (ITU-R M.2092-2 Table 65)."""

    SBB_1 = 1
    SBB_2 = 2
    SBB_3 = 3
    SBB_4 = 4
    SBB_5 = 5
    SBB_6 = 6
    MAC = 10
    PAGING = 11
    RESOURCE_ALLOC = 12
    UL_ACK = 13
    DL_SHORT_ACK = 14
    DL_SHORT_NO_ACK = 16
    RESOURCE_REQUEST = 20
    PAGING_RESPONSE = 21
    UL_SHORT_NO_ACK = 23
    UL_SHORT_5B_0 = 24
    UL_SHORT_5B_1 = 25
    UL_SHORT_5B_2 = 26
    UL_SHORT_5B_3 = 27
    UL_SHORT_5B_4 = 28
    DL_ACK = 29
    START_FRAGMENT = 30
    CONTINUATION_FRAGMENT = 31
    END_FRAGMENT = 32
    UL_SHORT_ACK = 33
    UL_SHORT_ACK_RESP = 34
    PADDING = 35
    DL_SHORT_ACK_RESP = 36
    VAR_UL_SHORT_ACK = 37  # M.2092-2 Table 90 (variable length with ACK)
    VAR_UL_SHORT_NO_ACK = 38  # M.2092-2 Table 91 (variable length without ACK)


@dataclass(frozen=True, slots=True)
class ChannelPairSpec:
    """RF and SBB configuration for one VDE-SAT frequency channel pair (Table 64 & Tables 67-69)."""

    pair_id: ChannelPairId
    ul_channel_id: ChannelId
    dl_channel_id: ChannelId
    ul_rr_channel: str
    dl_rr_channel: str
    ul_freq_mhz: float
    dl_freq_mhz: float
    ul_bw_khz: float
    dl_bw_khz: float
    shared_with_vde_ter: bool
    has_bbsc_asc: bool
    lc_base_index: int  # Tables 67-69: A=0..11, B=12..23, C=24..35, D=36..47, E=48..59, F=60..71
    standard_ref: str


# ITU-R M.2092-2 Table 64 (authoritative frequencies; Pair E UL 1224 = 157.2125 MHz)
VDE_SAT_CHANNEL_PAIRS: dict[ChannelPairId, ChannelPairSpec] = {
    ChannelPairId.A: ChannelPairSpec(
        ChannelPairId.A,
        ChannelId.VDE_SAT_PAIR_A_UL,
        ChannelId.VDE_SAT_PAIR_A_DL,
        "1226",
        "2226",
        157.3125,
        161.9125,
        50.0,
        50.0,
        False,
        True,
        0,
        "M.2092-2 Table 64 & Table 67",
    ),
    ChannelPairId.B: ChannelPairSpec(
        ChannelPairId.B,
        ChannelId.VDE_SAT_PAIR_B_UL,
        ChannelId.VDE_SAT_PAIR_B_DL,
        "2226",
        "1226",
        161.9125,
        157.3125,
        50.0,
        50.0,
        False,
        True,
        12,
        "M.2092-2 Table 64 & Table 67",
    ),
    ChannelPairId.C: ChannelPairSpec(
        ChannelPairId.C,
        ChannelId.VDE_SAT_PAIR_C_UL,
        ChannelId.VDE_SAT_PAIR_C_DL,
        "1225",
        "2284",
        157.2625,
        161.8375,
        50.0,
        100.0,
        True,
        False,
        24,
        "M.2092-2 Table 64 & Table 68",
    ),
    ChannelPairId.D: ChannelPairSpec(
        ChannelPairId.D,
        ChannelId.VDE_SAT_PAIR_D_UL,
        ChannelId.VDE_SAT_PAIR_D_DL,
        "2225",
        "1284",
        161.8625,
        157.2375,
        50.0,
        100.0,
        True,
        False,
        36,
        "M.2092-2 Table 64 & Table 68",
    ),
    ChannelPairId.E: ChannelPairSpec(
        ChannelPairId.E,
        ChannelId.VDE_SAT_PAIR_E_UL,
        ChannelId.VDE_SAT_PAIR_E_DL,
        "1224",
        "2225 (150k)",
        157.2125,  # Table 64 authoritative (correcting Table 69 print erratum 157.2625 MHz)
        161.8625,
        50.0,
        150.0,
        True,
        False,
        48,
        "M.2092-2 Table 64 & Table 69",
    ),
    ChannelPairId.F: ChannelPairSpec(
        ChannelPairId.F,
        ChannelId.VDE_SAT_PAIR_F_UL,
        ChannelId.VDE_SAT_PAIR_F_DL,
        "2224",
        "1225 (150k)",
        161.8125,
        157.2625,
        50.0,
        150.0,
        True,
        False,
        60,
        "M.2092-2 Table 64 & Table 69",
    ),
}

# Default SBB slot functions (Tables 67-69)
VDE_SAT_DEFAULT_PAIR_AB_FUNCTIONS: tuple[SatSlotFunction, ...] = (
    SatSlotFunction.BBSC,
    SatSlotFunction.ASC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DSCH,
    SatSlotFunction.RAC,
)
VDE_SAT_DEFAULT_PAIR_CF_FUNCTIONS: tuple[SatSlotFunction, ...] = (
    SatSlotFunction.EMPTY,
    SatSlotFunction.EMPTY,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DC,
    SatSlotFunction.DSCH,
    SatSlotFunction.RAC,
)


def net_vde_sat_fragment_payload_bytes(link_id: int) -> int:
    """Return max net payload bytes in a VDE-SAT data fragment (#30/#31/#32, Tables 77-79)."""
    if link_id not in (21, 22, 23, 24, 25, 26, 27, 28, 29, 32, 33, 34):
        raise ValueError(f"Unsupported VDE-SAT DC Link ID {link_id}")
    spec = LINK_ID_SPECS[link_id]
    crc_bytes = spec.crc_bits // 8
    return spec.fec_output_bytes - crc_bytes - VDE_SAT_FRAG_HEADER_BYTES


def net_vde_sat_var_short_payload_bytes(link_id: int) -> int:
    """Return max net payload bytes for variable-length RAC short msg (#37/#38, Tables 90-91)."""
    if link_id not in VDE_SAT_ADDITIONAL_RAC_LINK_IDS:
        raise ValueError(
            f"Link ID {link_id} not valid for variable-length RAC short messages (expected 21..24)"
        )
    spec = LINK_ID_SPECS[link_id]
    return spec.fec_output_bytes - VDE_SAT_CRC32_BYTES - VDE_SAT_VAR_SHORT_HEADER_BYTES


def get_allowed_dl_link_ids(pair_id: ChannelPairId, dc_slots: int) -> tuple[int, ...]:
    """Return ascending (robust -> high-rate) downlink Link IDs valid for pair & DC slot size."""
    pair = VDE_SAT_CHANNEL_PAIRS[pair_id]
    bw = int(round(pair.dl_bw_khz))
    if dc_slots >= 90:
        return VDE_SAT_DL_LONG_LINK_IDS_BY_BW[bw]
    # 30-slot DC0/DC5 carry two 15-slot bursts (Table 11, 50 kHz waveforms)
    if bw == 50:
        return VDE_SAT_DL_SHORT_LINK_IDS_50KHZ
    # Shared 100/150 kHz pairs use 50 kHz 15-slot waveforms only on 30-slot DCs if allocated
    return VDE_SAT_DL_SHORT_LINK_IDS_50KHZ


def _effective_direction(fn: SatSlotFunction, *, empty_is_sat_dl: bool) -> str:
    """Map slot function to UL / DL / DYNAMIC / NONE for § A5-3.6 guard slot transition rules."""
    if fn in (SatSlotFunction.BBSC, SatSlotFunction.ASC):
        return "DL"
    if fn in (SatSlotFunction.RAC, SatSlotFunction.DSCH):
        return "UL"
    if fn == SatSlotFunction.DC:
        return "DYNAMIC"
    if fn == SatSlotFunction.EMPTY and empty_is_sat_dl:
        # On Pairs C-F, the leading EMPTY slots align with satellite DL BBSC/ASC on Pairs A-B
        return "DL"
    return "NONE"


def _needs_guard_slot(prev_dir: str, next_dir: str) -> bool:
    """Evaluate ITU-R M.2092-2 § A5-3.6 Guard Slot insertion conditions 1, 2, 3."""
    if prev_dir == "UL" and next_dir == "DL":  # Condition 1: UL -> DL
        return True
    if prev_dir == "UL" and next_dir == "DYNAMIC":  # Condition 2: UL -> Dynamic(UL/DL)
        return True
    if prev_dir == "DYNAMIC" and next_dir == "DL":  # Condition 3: Dynamic(UL/DL) -> DL
        return True
    return False


@dataclass(frozen=True, slots=True)
class LogicalChannelBlock:
    """Contiguous logical channel slot block within a 2250-slot VDE-SAT frame."""

    subframe_idx: int
    lc_id: int
    dc_index: int | None
    function: SatSlotFunction
    start_slot: int
    num_slots: int

    @property
    def end_slot(self) -> int:
        return self.start_slot + self.num_slots


@dataclass(frozen=True, slots=True)
class DschSubchannel:
    """5-slot DSCH subchannel bound 1:1 to a specific downlink DC (M.2092-2 § A5-3.8, Fig. 54)."""

    subframe_idx: int
    dc_index: int
    start_slot: int
    num_slots: int = VDE_SAT_DSCH_SUBCHANNEL_SLOTS

    @property
    def end_slot(self) -> int:
        return self.start_slot + self.num_slots


class VdeSatSlotmap:
    """2250-slot VDE-SAT SBB slotmap with half-duplex Guard Slot auto-deduction (Figs. 51-54)."""

    def __init__(
        self,
        pair_id: ChannelPairId = ChannelPairId.A,
        *,
        half_duplex: bool = True,
        slot_sizes: Sequence[int] | None = None,
        slot_functions: Sequence[SatSlotFunction] | None = None,
    ) -> None:
        self.pair_id = pair_id
        self.pair_spec = VDE_SAT_CHANNEL_PAIRS[pair_id]
        self.half_duplex = half_duplex

        if slot_sizes is None and slot_functions is None:
            sizes = VDE_SAT_DEFAULT_SBB_SLOT_SIZES
            funcs = (
                VDE_SAT_DEFAULT_PAIR_AB_FUNCTIONS
                if self.pair_spec.has_bbsc_asc
                else VDE_SAT_DEFAULT_PAIR_CF_FUNCTIONS
            )
            empty_is_sat_dl = not self.pair_spec.has_bbsc_asc
        else:
            if slot_sizes is None or slot_functions is None:
                raise ValueError("slot_sizes and slot_functions must both be provided")
            if len(slot_sizes) != len(slot_functions) or len(slot_sizes) == 0:
                raise ValueError("slot_sizes and slot_functions must have identical non-zero length")
            sizes = tuple(int(s) for s in slot_sizes)
            funcs = tuple(slot_functions)
            empty_is_sat_dl = False

        self._blocks: tuple[LogicalChannelBlock, ...] = self._build_blocks(
            sizes, funcs, empty_is_sat_dl=empty_is_sat_dl
        )
        self._slot_to_block: list[LogicalChannelBlock] = [self._blocks[0]] * SLOTS_PER_FRAME
        self._slot_functions: list[SatSlotFunction] = [SatSlotFunction.EMPTY] * SLOTS_PER_FRAME
        for blk in self._blocks:
            for s in range(blk.start_slot, blk.end_slot):
                self._slot_to_block[s] = blk
                self._slot_functions[s] = blk.function

        # Index subframe bounds and key logical channel blocks for O(1) lookup
        self._subframe_bounds: list[tuple[int, int]] = []
        self._dc_blocks: dict[tuple[int, int], LogicalChannelBlock] = {}
        self._dsch_blocks: dict[int, LogicalChannelBlock] = {}
        self._rac_blocks: dict[int, LogicalChannelBlock] = {}
        self._asc_blocks: dict[int, LogicalChannelBlock] = {}
        self._bbsc_block: LogicalChannelBlock | None = None
        self._guard_slots: list[int] = []

        max_sf = max(b.subframe_idx for b in self._blocks)
        for sf in range(max_sf + 1):
            sf_blocks = [b for b in self._blocks if b.subframe_idx == sf]
            self._subframe_bounds.append((sf_blocks[0].start_slot, sf_blocks[-1].end_slot))

        for blk in self._blocks:
            if blk.function == SatSlotFunction.BBSC and self._bbsc_block is None:
                self._bbsc_block = blk
            elif blk.function == SatSlotFunction.ASC:
                self._asc_blocks[blk.subframe_idx] = blk
            elif blk.function == SatSlotFunction.DC and blk.dc_index is not None:
                self._dc_blocks[(blk.subframe_idx, blk.dc_index)] = blk
            elif blk.function == SatSlotFunction.DSCH:
                self._dsch_blocks[blk.subframe_idx] = blk
            elif blk.function == SatSlotFunction.RAC:
                self._rac_blocks[blk.subframe_idx] = blk
            elif blk.function == SatSlotFunction.GUARD:
                self._guard_slots.extend(range(blk.start_slot, blk.end_slot))

        self._guard_slots_tuple = tuple(self._guard_slots)
        self._rac_slots_in_frame: tuple[int, ...] = tuple(
            s for s in range(SLOTS_PER_FRAME) if self._slot_functions[s] == SatSlotFunction.RAC
        )

    @classmethod
    def from_custom_sbb(
        cls,
        *,
        pair_id: ChannelPairId,
        half_duplex: bool,
        slot_sizes: Sequence[int],
        slot_functions: Sequence[SatSlotFunction],
    ) -> VdeSatSlotmap:
        """Build a VDE-SAT slotmap from custom SBB LC slot sizes & functions (Tables 67-69)."""
        return cls(
            pair_id=pair_id,
            half_duplex=half_duplex,
            slot_sizes=slot_sizes,
            slot_functions=slot_functions,
        )

    def _build_blocks(
        self,
        sizes: tuple[int, ...],
        funcs: tuple[SatSlotFunction, ...],
        *,
        empty_is_sat_dl: bool,
    ) -> tuple[LogicalChannelBlock, ...]:
        """Expand SBB definition across 2250 slots and apply § A5-3.6 Guard Slot rules."""
        # Expand raw (subframe_idx, lc_id, dc_index, function, num_slots) entries until 2250 slots.
        # Per Table 67 Field 5: "The slot sizes except SBB (first entry) are repeated until frame is full."
        raw: list[list[object]] = []
        total = 0
        sf_idx = 0
        first_is_sbb = funcs[0] == SatSlotFunction.BBSC or (
            empty_is_sat_dl and funcs[0] == SatSlotFunction.EMPTY
        )

        while total < SLOTS_PER_FRAME:
            start_i = 0 if sf_idx == 0 else (1 if first_is_sbb else 0)
            dc_counter = 0
            for i in range(start_i, len(sizes)):
                sz = sizes[i]
                if sz <= 0:
                    continue
                if total + sz > SLOTS_PER_FRAME:
                    sz = SLOTS_PER_FRAME - total
                fn = funcs[i]
                dc_idx: int | None = None
                if fn == SatSlotFunction.DC:
                    dc_idx = dc_counter
                    dc_counter += 1
                raw.append([sf_idx, self.pair_spec.lc_base_index + i, dc_idx, fn, sz])
                total += sz
                if total >= SLOTS_PER_FRAME:
                    break
            sf_idx += 1

        if total != SLOTS_PER_FRAME:
            raise ValueError(f"SBB slot sizes must fill {SLOTS_PER_FRAME} slots, got {total}")

        if not self.half_duplex:
            return self._finalize_blocks(raw)

        # ITU-R M.2092-2 § A5-3.6: Insert 1 Guard Slot before every UL->DL, UL->Dynamic, or
        # Dynamic->DL boundary (including frame wraparound from last block to first block),
        # deducting 1 slot from the immediately preceding RAC or else the next RAC block.
        n_raw = len(raw)
        guard_after_indices: list[int] = []
        for idx in range(n_raw):
            nxt_idx = (idx + 1) % n_raw
            prev_fn = raw[idx][3]
            next_fn = raw[nxt_idx][3]
            assert isinstance(prev_fn, SatSlotFunction) and isinstance(next_fn, SatSlotFunction)
            prev_dir = _effective_direction(prev_fn, empty_is_sat_dl=empty_is_sat_dl)
            next_dir = _effective_direction(next_fn, empty_is_sat_dl=empty_is_sat_dl)
            if _needs_guard_slot(prev_dir, next_dir):
                guard_after_indices.append(idx)

        # Deduct 1 slot per guard slot from preceding RAC (if prev block is RAC) or next RAC
        for idx in guard_after_indices:
            if raw[idx][3] == SatSlotFunction.RAC and int(raw[idx][4]) > 1:  # type: ignore[arg-type]
                raw[idx][4] = int(raw[idx][4]) - 1  # type: ignore[arg-type]
            else:
                # Find next RAC block circularly
                deducted = False
                for step in range(1, n_raw + 1):
                    cand = (idx + step) % n_raw
                    if raw[cand][3] == SatSlotFunction.RAC and int(raw[cand][4]) > 1:  # type: ignore[arg-type]
                        raw[cand][4] = int(raw[cand][4]) - 1  # type: ignore[arg-type]
                        deducted = True
                        break
                if not deducted:
                    raise ValueError("Cannot deduct Guard Slot: no RAC logical channel with >1 slot")

        # Insert 1-slot GUARD blocks right after each changeover boundary
        expanded: list[list[object]] = []
        guard_set = set(guard_after_indices)
        for idx, entry in enumerate(raw):
            expanded.append(entry)
            if idx in guard_set:
                expanded.append([entry[0], -1, None, SatSlotFunction.GUARD, 1])

        return self._finalize_blocks(expanded)

    @staticmethod
    def _finalize_blocks(raw_entries: list[list[object]]) -> tuple[LogicalChannelBlock, ...]:
        blocks: list[LogicalChannelBlock] = []
        cursor = 0
        for entry in raw_entries:
            sf_idx = int(entry[0])  # type: ignore[arg-type]
            lc_id = int(entry[1])  # type: ignore[arg-type]
            dc_idx = entry[2] if entry[2] is None else int(entry[2])  # type: ignore[arg-type]
            fn = entry[3]
            assert isinstance(fn, SatSlotFunction)
            sz = int(entry[4])  # type: ignore[arg-type]
            blocks.append(
                LogicalChannelBlock(
                    subframe_idx=sf_idx,
                    lc_id=lc_id,
                    dc_index=dc_idx,
                    function=fn,
                    start_slot=cursor,
                    num_slots=sz,
                )
            )
            cursor += sz
        if cursor != SLOTS_PER_FRAME:
            raise AssertionError(f"Finalized VDE-SAT slotmap has {cursor} slots != {SLOTS_PER_FRAME}")
        return tuple(blocks)

    @property
    def total_slots(self) -> int:
        return SLOTS_PER_FRAME

    @property
    def num_subframes(self) -> int:
        return len(self._subframe_bounds)

    @property
    def blocks(self) -> tuple[LogicalChannelBlock, ...]:
        return self._blocks

    @property
    def total_rac_slots_per_frame(self) -> int:
        return len(self._rac_slots_in_frame)

    def subframe_bounds(self, subframe_idx: int) -> tuple[int, int]:
        """Return (start_slot, end_slot_exclusive) for subframe_idx (default: 0..810, 810..1530, 1530..2250)."""
        return self._subframe_bounds[subframe_idx]

    def slot_to_subframe_index(self, slot_in_frame: int) -> int:
        """Return subframe index (0, 1, 2) owning slot_in_frame in [0, 2249]."""
        return self._slot_to_block[slot_in_frame % SLOTS_PER_FRAME].subframe_idx

    def global_slot_to_global_subframe(self, global_slot: int) -> tuple[int, int, int]:
        """Return (global_subframe_idx, frame, subframe_in_frame) for global_slot."""
        frame = global_slot // SLOTS_PER_FRAME
        slot_in_frame = global_slot % SLOTS_PER_FRAME
        sf = self.slot_to_subframe_index(slot_in_frame)
        return frame * self.num_subframes + sf, frame, sf

    def slot_function(self, slot_in_frame: int) -> SatSlotFunction:
        return self._slot_functions[slot_in_frame % SLOTS_PER_FRAME]

    def slot_block(self, slot_in_frame: int) -> LogicalChannelBlock:
        return self._slot_to_block[slot_in_frame % SLOTS_PER_FRAME]

    def get_bbsc_block(self) -> LogicalChannelBlock | None:
        return self._bbsc_block

    def get_asc_block(self, subframe_idx: int) -> LogicalChannelBlock | None:
        return self._asc_blocks.get(subframe_idx)

    def get_dc_block(self, subframe_idx: int, dc_index: int) -> LogicalChannelBlock:
        return self._dc_blocks[(subframe_idx, dc_index)]

    def get_dsch_block(self, subframe_idx: int) -> LogicalChannelBlock:
        return self._dsch_blocks[subframe_idx]

    def get_dsch_subchannel(self, subframe_idx: int, dc_index: int) -> DschSubchannel:
        """Return exact 5-slot DSCH subchannel bound 1:1 to dc_index (M.2092-2 § A5-3.8, Fig. 54)."""
        if not (0 <= dc_index < VDE_SAT_DC_COUNT_PER_SUBFRAME):
            raise ValueError(f"dc_index must be in 0..5, got {dc_index}")
        dsch_blk = self._dsch_blocks[subframe_idx]
        start = dsch_blk.start_slot + dc_index * VDE_SAT_DSCH_SUBCHANNEL_SLOTS
        if start + VDE_SAT_DSCH_SUBCHANNEL_SLOTS > dsch_blk.end_slot:
            raise ValueError(
                f"DSCH block ({dsch_blk.num_slots} slots) too small for DC index {dc_index}"
            )
        return DschSubchannel(
            subframe_idx=subframe_idx,
            dc_index=dc_index,
            start_slot=start,
            num_slots=VDE_SAT_DSCH_SUBCHANNEL_SLOTS,
        )

    def get_rac_block(self, subframe_idx: int) -> LogicalChannelBlock:
        return self._rac_blocks[subframe_idx]

    def get_guard_slots(self) -> tuple[int, ...]:
        return self._guard_slots_tuple

    def dc_allocation_order(self, direction: str) -> tuple[int, ...]:
        """Return DC allocation priority order minimizing UL/DL switches (§ A5-3.6, § A5-3.8).

        Downlink uses lower DCs first (DC0 -> DC5); uplink uses upper DCs first (DC5 -> DC0).
        """
        if direction == "downlink":
            return (0, 1, 2, 3, 4, 5)
        if direction == "uplink":
            return (5, 4, 3, 2, 1, 0)
        raise ValueError(f"Unknown direction '{direction}'; expected 'downlink' or 'uplink'")

    def is_contiguous_rac_burst(self, start_global_slot: int, burst_slots: int) -> bool:
        """Check whether [start_global_slot, start_global_slot + burst_slots) stays inside one RAC block."""
        if burst_slots <= 0:
            return False
        start_in_frame = start_global_slot % SLOTS_PER_FRAME
        if start_in_frame + burst_slots > SLOTS_PER_FRAME:
            return False
        blk = self._slot_to_block[start_in_frame]
        if blk.function != SatSlotFunction.RAC:
            return False
        return (start_in_frame + burst_slots) <= blk.end_slot

    def collect_rac_burst_starts(
        self,
        from_global_slot: int,
        selection_interval_slots: int,
        burst_slots: int,
    ) -> list[int]:
        """Collect valid contiguous RAC burst start global slots spanning up to selection_interval_slots.

        Implements ITU-R M.2092-2 Table 72 Field 7:
        - Offsets are measured across RAC slots starting from the next RAC slot at/after from_global_slot.
        - Bursts must lie entirely inside a single RAC block (never spilling into Guard Slots).
        - If selection_interval_slots exceeds remaining RAC slots in the current subframe, offsets
          naturally map into subsequent VDE-SAT subframes' RAC intervals.
        """
        if selection_interval_slots <= 0 or burst_slots <= 0:
            return []

        candidates: list[int] = []
        rac_slots_seen = 0
        # Advance frame by frame, inspecting RAC blocks starting >= from_global_slot
        frame = from_global_slot // SLOTS_PER_FRAME
        while rac_slots_seen <= selection_interval_slots:
            frame_base = frame * SLOTS_PER_FRAME
            for sf in range(self.num_subframes):
                rac_blk = self._rac_blocks.get(sf)
                if rac_blk is None:
                    continue
                blk_start_g = frame_base + rac_blk.start_slot
                blk_end_g = frame_base + rac_blk.end_slot
                if blk_end_g <= from_global_slot:
                    continue
                eff_start_g = max(blk_start_g, from_global_slot)
                # Align to burst_slots grid relative to RAC block start (e.g., 0, 5, 10, ... for Link ID 20)
                offset_in_blk = eff_start_g - blk_start_g
                rem = offset_in_blk % burst_slots
                aligned_g = eff_start_g if rem == 0 else eff_start_g + (burst_slots - rem)

                # Count RAC slots covered in this block up to selection_interval_slots
                for s in range(aligned_g, blk_end_g - burst_slots + 1, burst_slots):
                    rel_rac_pos = rac_slots_seen + (s - eff_start_g)
                    if rel_rac_pos > selection_interval_slots:
                        return candidates
                    candidates.append(s)

                rac_slots_seen += blk_end_g - eff_start_g
                if rac_slots_seen > selection_interval_slots:
                    return candidates
            frame += 1
        return candidates


__all__ = [
    "VDE_SAT_ADDITIONAL_RAC_LINK_IDS",
    "VDE_SAT_ASC_LINK_ID",
    "VDE_SAT_BBSC_LINK_ID",
    "VDE_SAT_CHANNEL_PAIRS",
    "VDE_SAT_CRC16_BYTES",
    "VDE_SAT_CRC32_BYTES",
    "VDE_SAT_DC_COUNT_PER_SUBFRAME",
    "VDE_SAT_DEFAULT_ASC_BURSTS",
    "VDE_SAT_DEFAULT_BBSC_BURSTS",
    "VDE_SAT_DEFAULT_MAX_RETRIES",
    "VDE_SAT_DEFAULT_RAC_LINK_ID",
    "VDE_SAT_DEFAULT_RAC_SI_UNITS",
    "VDE_SAT_DL_ACK_REDUNDANT_SUBFRAMES",
    "VDE_SAT_DL_LONG_LINK_IDS_BY_BW",
    "VDE_SAT_DL_SHORT_LINK_IDS_50KHZ",
    "VDE_SAT_DSCH_LINK_ID",
    "VDE_SAT_DSCH_SUBCHANNEL_SLOTS",
    "VDE_SAT_LINK20_NO_DEST_DATA_BYTES",
    "VDE_SAT_LINK20_SHORT_DATA_BYTES",
    "VDE_SAT_NO_RESOURCE_LC",
    "VDE_SAT_RAC_SI_STEP_SLOTS",
    "VDE_SAT_RAC_WINDOW_SLOTS",
    "VDE_SAT_UL_ACK_WINDOW_BITS",
    "VDE_SAT_UL_DC_LINK_IDS",
    "VDE_SAT_VAR_SHORT_HEADER_BYTES",
    "ChannelPairId",
    "ChannelPairSpec",
    "DschSubchannel",
    "LogicalChannelBlock",
    "SatSlotFunction",
    "VdeSatMessageType",
    "VdeSatSlotmap",
    "get_allowed_dl_link_ids",
    "net_vde_sat_fragment_payload_bytes",
    "net_vde_sat_var_short_payload_bytes",
]
