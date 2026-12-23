"""VDE-SAT uplink long-message session state machine (#20 -> #12 -> #30/#31/#32 -> #13).

Normative references:
- ITU-R M.2092-2 § A5-3.2 (Uplink resource management & resource_reallocation == 0 stop rule)
- ITU-R M.2092-2 § A5-3.10.6-9 & Tables 76-79 (Resource Allocation #12, Fragments #30/#31/#32)
- ITU-R M.2092-2 § A5-3.10.11 & Table 82 (Uplink ACK #13: 200-bit shift-register mask, ACM, power)
- ITU-R M.2092-2 § A5-3.12 (Uplink retry mechanism: max N retries, 200-burst unacked fallback)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum

from vdes_sim.core.constants import LINK_ID_SPECS
from vdes_sim.protocols.vde_sat.slotmap import (
    VDE_SAT_DEFAULT_MAX_RETRIES,
    VDE_SAT_UL_ACK_WINDOW_BITS,
    VDE_SAT_UL_DC_LINK_IDS,
    VdeSatMessageType,
    net_vde_sat_fragment_payload_bytes,
)

_MASK_200_FULL: int = (1 << VDE_SAT_UL_ACK_WINDOW_BITS) - 1


class SatSessionState(str, Enum):
    """Lifecycle states for VDE-SAT uplink and downlink long-message sessions."""

    REQUESTED = "requested"
    ACTIVE = "active"
    COMPLETED = "completed"
    ABORTED_MAX_RETRIES = "aborted_max_retries"
    ABORTED_NO_ACK = "aborted_no_ack"
    ABORTED_CANCELLED = "aborted_cancelled"


class SatAcmControl(IntEnum):
    """Uplink ACK #13 Field 7 (4 MSB) ACM control values (ITU-R M.2092-2 Table 82)."""

    MAINTAIN = 0
    HIGHER_LINK_ID = 1
    LOWER_LINK_ID = 2


class SatPowerControl(IntEnum):
    """Uplink ACK #13 Field 7 (4 LSB) Power control values (ITU-R M.2092-2 Table 82)."""

    DEFAULT = 0
    REDUCE_10_DB = 1
    REDUCE_3_DB = 2
    INCREASE_3_DB = 3


def apply_power_control_w(
    link_id: int,
    power_control: SatPowerControl,
    *,
    max_power_w: float = 12.5,
) -> float:
    """Compute effective ship uplink TX power (W) from Link ID nominal power & Table 82 Field 7."""
    base_w = LINK_ID_SPECS[link_id].tx_power_w
    if base_w is None:
        base_w = 12.5
    if power_control == SatPowerControl.DEFAULT:
        return min(max_power_w, base_w)
    if power_control == SatPowerControl.REDUCE_10_DB:
        return base_w * (10.0 ** (-10.0 / 10.0))
    if power_control == SatPowerControl.REDUCE_3_DB:
        return base_w * (10.0 ** (-3.0 / 10.0))
    if power_control == SatPowerControl.INCREASE_3_DB:
        return min(max_power_w, base_w * (10.0 ** (3.0 / 10.0)))
    raise ValueError(f"Unsupported SatPowerControl: {power_control}")


@dataclass(frozen=True, slots=True)
class SatResourceAllocationEntry:
    """Single station resource allocation inside ASC Message #12 (ITU-R M.2092-2 Table 76)."""

    ship_node_id: int  # 0 for broadcast
    dc_index: int  # 0..5 (or 255 for no resource)
    link_id: int  # 21..24 for UL, 25..29 / 32..34 for DL
    session_id: int  # 1..255
    uplink_cqi: int = 0

    @property
    def is_uplink(self) -> bool:
        return self.link_id in VDE_SAT_UL_DC_LINK_IDS


@dataclass(frozen=True, slots=True)
class SatDataFragment:
    """VDE-SAT data fragment (#30 Start, #31 Continuation, #32 End; Tables 77-79)."""

    msg_type: VdeSatMessageType
    source_node_id: int
    satellite_id: int
    session_id: int
    dest_node_id: int
    frag_index: int  # 0 for Start, 1..N-2 for Cont, N-1 for End
    remaining_fragments: int  # Valid on Start fragment (#30): total_fragments - 1
    byte_start: int
    byte_end: int
    link_id: int
    is_retransmission: bool = False
    burst_seq: int = 0

    @property
    def num_bytes(self) -> int:
        return self.byte_end - self.byte_start


@dataclass(frozen=True, slots=True)
class UplinkAck13Message:
    """Satellite-to-ship Uplink Acknowledgement Message #13 (ITU-R M.2092-2 Table 82)."""

    satellite_id: int
    ship_node_id: int
    session_id: int
    resource_reallocation: int  # Subsequent subframes allocated; 0 cancels/stops transmission
    uplink_cqi: int
    acm_control: SatAcmControl
    power_control: SatPowerControl
    ack_nack_mask_200: int  # 200-bit shift register: bit 199=oldest, bit 0=most recent, 1=NACK
    latest_burst_seq: int  # Allocated burst index corresponding to LSB (bit 0)

    def to_bytes_25(self) -> bytes:
        """Encode 200-bit ACK/NACK mask into 25 big-endian bytes (Table 82 Field 8)."""
        return (self.ack_nack_mask_200 & _MASK_200_FULL).to_bytes(25, byteorder="big")

    @staticmethod
    def from_bytes_25(data: bytes) -> int:
        """Decode 25 big-endian bytes into 200-bit integer ACK/NACK mask."""
        if len(data) != 25:
            raise ValueError(f"Expected 25 bytes for 200-bit mask, got {len(data)}")
        return int.from_bytes(data, byteorder="big")


def build_sat_fragments(
    *,
    source_node_id: int,
    dest_node_id: int,
    satellite_id: int,
    session_id: int,
    total_bytes: int,
    start_byte_offset: int,
    link_id: int,
) -> list[SatDataFragment]:
    """Slice [start_byte_offset, total_bytes) into #30/#31/#32 fragments per § A5-3.10.7."""
    if total_bytes <= 0 or start_byte_offset < 0 or start_byte_offset > total_bytes:
        raise ValueError(
            f"Invalid fragment bounds: start_byte_offset={start_byte_offset}, total_bytes={total_bytes}"
        )
    if start_byte_offset == total_bytes:
        return []
    chunk_size = net_vde_sat_fragment_payload_bytes(link_id)
    ranges: list[tuple[int, int]] = []
    offset = start_byte_offset
    while offset < total_bytes:
        end = min(total_bytes, offset + chunk_size)
        ranges.append((offset, end))
        offset = end

    total_frags = len(ranges)
    fragments: list[SatDataFragment] = []
    for idx, (b_start, b_end) in enumerate(ranges):
        if idx == 0:
            mtype = VdeSatMessageType.START_FRAGMENT
            rem = total_frags - 1
        elif idx == total_frags - 1:
            mtype = VdeSatMessageType.END_FRAGMENT
            rem = 0
        else:
            mtype = VdeSatMessageType.CONTINUATION_FRAGMENT
            rem = total_frags - 1 - idx
        fragments.append(
            SatDataFragment(
                msg_type=mtype,
                source_node_id=source_node_id,
                satellite_id=satellite_id,
                session_id=session_id,
                dest_node_id=dest_node_id,
                frag_index=idx,
                remaining_fragments=rem,
                byte_start=b_start,
                byte_end=b_end,
                link_id=link_id,
            )
        )
    return fragments


class VdeSatUplinkTxSession:
    """Ship-side VDE-SAT uplink data session state machine (§ A5-3.2, § A5-3.12, Table 82)."""

    def __init__(
        self,
        *,
        session_id: int,
        source_node_id: int,
        dest_node_id: int,
        satellite_id: int,
        payload_bytes: int,
        created_global_slot: int,
        max_retries: int = VDE_SAT_DEFAULT_MAX_RETRIES,
    ) -> None:
        if payload_bytes <= 0:
            raise ValueError(f"payload_bytes must be > 0, got {payload_bytes}")
        self.session_id = session_id
        self.source_node_id = source_node_id
        self.dest_node_id = dest_node_id
        self.satellite_id = satellite_id
        self.payload_bytes = payload_bytes
        self.created_global_slot = created_global_slot
        self.max_retries = max_retries

        self.state: SatSessionState = SatSessionState.REQUESTED
        self.dc_index: int | None = None
        self.link_id: int = 21
        self.power_control: SatPowerControl = SatPowerControl.DEFAULT
        self.remaining_reallocated_subframes: int = 0
        self.acm_change_count: int = 0

        # Fragmentation epoch state (reset on Link ID change per Table 82 Field 8)
        self._confirmed_prefix_bytes: int = 0
        self._fragments: list[SatDataFragment] = []
        self._acked_frags: set[int] = set()
        self._retx_queue: list[int] = []
        self._retx_queued_set: set[int] = set()
        self._retries_per_frag: dict[int, int] = {}
        self._next_fresh_idx: int = 0

        # 200-burst sliding window tracking (§ A5-3.12)
        self._next_burst_seq: int = 0
        self._last_acked_burst_seq: int = -1
        self._burst_to_frag: dict[int, int] = {}
        self._latest_burst_for_frag: dict[int, int] = {}
        self._processed_nack_bursts: set[int] = set()

    def _init_fragments(self, link_id: int, start_byte_offset: int) -> None:
        self.link_id = link_id
        self._fragments = build_sat_fragments(
            source_node_id=self.source_node_id,
            dest_node_id=self.dest_node_id,
            satellite_id=self.satellite_id,
            session_id=self.session_id,
            total_bytes=self.payload_bytes,
            start_byte_offset=start_byte_offset,
            link_id=link_id,
        )
        self._acked_frags.clear()
        self._retx_queue.clear()
        self._retx_queued_set.clear()
        self._retries_per_frag.clear()
        self._next_fresh_idx = 0
        self._burst_to_frag.clear()
        self._latest_burst_for_frag.clear()
        self._processed_nack_bursts.clear()
        self._next_burst_seq = 0
        self._last_acked_burst_seq = -1

    def on_resource_allocated(
        self,
        alloc: SatResourceAllocationEntry,
        *,
        allocated_subframes: int = 1,
    ) -> None:
        """Apply ASC #12 uplink resource allocation to this session."""
        if not alloc.is_uplink:
            raise ValueError(f"Expected uplink Link ID (21..24), got {alloc.link_id}")
        self.dc_index = alloc.dc_index
        self.remaining_reallocated_subframes = max(1, allocated_subframes)
        if self.state == SatSessionState.REQUESTED:
            self._init_fragments(alloc.link_id, start_byte_offset=0)
            self.state = SatSessionState.ACTIVE
        elif self.state == SatSessionState.ACTIVE and alloc.link_id != self.link_id:
            self._apply_link_id_change(alloc.link_id)

    def grant_subframes(self, num_subframes: int) -> None:
        """Grant additional uplink subframes (e.g., via renewed #12 or #13)."""
        if self.state == SatSessionState.ACTIVE and num_subframes > 0:
            self.remaining_reallocated_subframes = max(
                self.remaining_reallocated_subframes, num_subframes
            )

    @property
    def is_finished(self) -> bool:
        return self.state in (
            SatSessionState.COMPLETED,
            SatSessionState.ABORTED_MAX_RETRIES,
            SatSessionState.ABORTED_NO_ACK,
            SatSessionState.ABORTED_CANCELLED,
        )

    @property
    def pending_fragments_count(self) -> int:
        return len(self._fragments) - len(self._acked_frags)

    def plan_subframe_bursts(self, dc_slots: int) -> list[SatDataFragment]:
        """Produce uplink data fragments for one allocated subframe's DC slots (§ A5-3.12)."""
        if self.state != SatSessionState.ACTIVE or self.remaining_reallocated_subframes <= 0:
            return []

        burst_slots = LINK_ID_SPECS[self.link_id].burst_slots
        capacity_bursts = dc_slots // burst_slots
        if capacity_bursts <= 0:
            return []

        self.remaining_reallocated_subframes -= 1

        # § A5-3.12: If 200 allocated bursts elapsed without receiving #13, retransmit all unacked
        if (
            self._next_burst_seq - max(0, self._last_acked_burst_seq + 1)
            >= VDE_SAT_UL_ACK_WINDOW_BITS
        ):
            for idx in range(self._next_fresh_idx):
                if idx not in self._acked_frags and idx not in self._retx_queued_set:
                    self._retx_queue.append(idx)
                    self._retx_queued_set.add(idx)

        planned: list[SatDataFragment] = []
        while len(planned) < capacity_bursts:
            frag_idx: int | None = None
            is_retx = False
            if self._retx_queue:
                frag_idx = self._retx_queue.pop(0)
                self._retx_queued_set.discard(frag_idx)
                if frag_idx in self._acked_frags:
                    continue
                is_retx = True
            elif self._next_fresh_idx < len(self._fragments):
                frag_idx = self._next_fresh_idx
                self._next_fresh_idx += 1
                is_retx = False
            else:
                break

            base_frag = self._fragments[frag_idx]
            bseq = self._next_burst_seq
            self._next_burst_seq += 1
            self._burst_to_frag[bseq] = frag_idx
            self._latest_burst_for_frag[frag_idx] = bseq

            planned.append(
                SatDataFragment(
                    msg_type=base_frag.msg_type,
                    source_node_id=base_frag.source_node_id,
                    satellite_id=base_frag.satellite_id,
                    session_id=base_frag.session_id,
                    dest_node_id=base_frag.dest_node_id,
                    frag_index=base_frag.frag_index,
                    remaining_fragments=base_frag.remaining_fragments,
                    byte_start=base_frag.byte_start,
                    byte_end=base_frag.byte_end,
                    link_id=self.link_id,
                    is_retransmission=is_retx,
                    burst_seq=bseq,
                )
            )
        return planned

    def _compute_contiguous_acked_bytes(self) -> int:
        """Compute confirmed byte offset from contiguous ACKed prefix of current epoch."""
        confirmed = self._confirmed_prefix_bytes
        for idx, frag in enumerate(self._fragments):
            if idx in self._acked_frags:
                confirmed = max(confirmed, frag.byte_end)
            else:
                break
        return confirmed

    def _apply_link_id_change(self, new_link_id: int) -> None:
        """Reset 200-bit mask and re-fragment unacknowledged data on Link ID change (Table 82)."""
        self._confirmed_prefix_bytes = self._compute_contiguous_acked_bytes()
        self.acm_change_count += 1
        if self._confirmed_prefix_bytes >= self.payload_bytes:
            self.state = SatSessionState.COMPLETED
            return
        self._init_fragments(new_link_id, start_byte_offset=self._confirmed_prefix_bytes)

    def on_uplink_ack13(self, ack: UplinkAck13Message) -> None:
        """Process satellite Uplink ACK #13 (200-bit mask, reallocation, ACM, power control)."""
        if self.state != SatSessionState.ACTIVE:
            return

        self._last_acked_burst_seq = max(self._last_acked_burst_seq, ack.latest_burst_seq)

        # Decode 200-bit sliding window: bit k (0=LSB latest .. 199=MSB oldest) -> latest_burst_seq - k
        # First pass: mark all ACKed fragments (bit == 0) so newer ACK overrides older NACK
        for offset in range(VDE_SAT_UL_ACK_WINDOW_BITS):
            bseq = ack.latest_burst_seq - offset
            if bseq < 0:
                break
            frag_idx = self._burst_to_frag.get(bseq)
            if frag_idx is None:
                continue
            bit_val = (ack.ack_nack_mask_200 >> offset) & 1
            if bit_val == 0:
                self._acked_frags.add(frag_idx)
                self._retx_queued_set.discard(frag_idx)

        # Second pass: enqueue NACKed fragments (bit == 1) whose latest transmission failed
        for offset in range(VDE_SAT_UL_ACK_WINDOW_BITS - 1, -1, -1):
            bseq = ack.latest_burst_seq - offset
            if bseq < 0:
                continue
            frag_idx = self._burst_to_frag.get(bseq)
            if frag_idx is None or frag_idx in self._acked_frags:
                continue
            if bseq != self._latest_burst_for_frag.get(frag_idx):
                continue
            bit_val = (ack.ack_nack_mask_200 >> offset) & 1
            if bit_val == 1 and bseq not in self._processed_nack_bursts:
                self._processed_nack_bursts.add(bseq)
                retries = self._retries_per_frag.get(frag_idx, 0) + 1
                self._retries_per_frag[frag_idx] = retries
                if retries > self.max_retries:
                    self.state = SatSessionState.ABORTED_MAX_RETRIES
                    self.remaining_reallocated_subframes = 0
                    return
                if frag_idx not in self._retx_queued_set:
                    self._retx_queue.append(frag_idx)
                    self._retx_queued_set.add(frag_idx)

        # Apply power control (Table 82 Field 7, 4 LSB)
        self.power_control = ack.power_control

        # Update subsequent subframe reservation (Table 82 Field 5: 0 stops transmission!)
        self.remaining_reallocated_subframes = max(0, ack.resource_reallocation)

        # Completion check
        if len(self._acked_frags) == len(self._fragments):
            self._confirmed_prefix_bytes = self.payload_bytes
            self.state = SatSessionState.COMPLETED
            return

        # Apply ACM Link ID step (Table 82 Field 7, 4 MSB)
        if ack.acm_control != SatAcmControl.MAINTAIN:
            cur_idx = VDE_SAT_UL_DC_LINK_IDS.index(self.link_id)
            if ack.acm_control == SatAcmControl.HIGHER_LINK_ID and cur_idx < len(VDE_SAT_UL_DC_LINK_IDS) - 1:
                self._apply_link_id_change(VDE_SAT_UL_DC_LINK_IDS[cur_idx + 1])
            elif ack.acm_control == SatAcmControl.LOWER_LINK_ID and cur_idx > 0:
                self._apply_link_id_change(VDE_SAT_UL_DC_LINK_IDS[cur_idx - 1])


class VdeSatUplinkRxSession:
    """Satellite-side VDE-SAT uplink receiver maintaining exact 200-bit ACK/NACK shift register."""

    def __init__(
        self,
        *,
        session_id: int,
        source_node_id: int,
        dest_node_id: int,
        satellite_id: int,
        link_id: int,
        max_retries: int = VDE_SAT_DEFAULT_MAX_RETRIES,
    ) -> None:
        self.session_id = session_id
        self.source_node_id = source_node_id
        self.dest_node_id = dest_node_id
        self.satellite_id = satellite_id
        self.link_id = link_id
        self.max_retries = max_retries

        # Table 82 Field 8: "Bits representing bursts before allocation started shall be set to one."
        self._mask_200: int = _MASK_200_FULL
        self._latest_burst_seq: int = -1
        self._subframe_cqi_samples: list[int] = []
        self._last_avg_cqi: int = 60

        # Track unique received byte ranges for exact reassembly & completion detection
        self._received_ranges: dict[tuple[int, int], int] = {}
        self._expected_total_frags: int | None = None
        self._received_frag_indices_in_epoch: set[int] = set()
        self._end_byte_seen: int | None = None

    @property
    def mask_200(self) -> int:
        return self._mask_200

    @property
    def received_payload_bytes(self) -> int:
        if not self._received_ranges:
            return 0
        # Merge overlapping byte intervals (in case ACM changed fragment boundaries mid-session)
        intervals = sorted(self._received_ranges.keys())
        total = 0
        cur_s, cur_e = intervals[0]
        for s, e in intervals[1:]:
            if s <= cur_e:
                cur_e = max(cur_e, e)
            else:
                total += cur_e - cur_s
                cur_s, cur_e = s, e
        total += cur_e - cur_s
        return total

    @property
    def is_complete(self) -> bool:
        if self._expected_total_frags is not None:
            return len(self._received_frag_indices_in_epoch) >= self._expected_total_frags
        return False

    def record_burst_reception(
        self,
        frag: SatDataFragment | None,
        *,
        decoded_ok: bool,
        cqi: int,
    ) -> None:
        """Shift one allocated burst result into the 200-bit shift register (Table 82 Field 8)."""
        self._latest_burst_seq += 1
        bit = 0 if (decoded_ok and frag is not None) else 1
        self._mask_200 = ((self._mask_200 << 1) | bit) & _MASK_200_FULL

        if decoded_ok and frag is not None:
            self._subframe_cqi_samples.append(cqi)
            self._received_ranges[(frag.byte_start, frag.byte_end)] = frag.num_bytes
            self._received_frag_indices_in_epoch.add(frag.frag_index)
            if frag.msg_type == VdeSatMessageType.START_FRAGMENT:
                self._expected_total_frags = frag.remaining_fragments + 1
            if frag.msg_type == VdeSatMessageType.END_FRAGMENT:
                self._end_byte_seen = frag.byte_end

    def reset_for_link_id_change(self, new_link_id: int) -> None:
        """Reset 200-bit mask & epoch fragment counters on uplink Link ID change (Table 82)."""
        self.link_id = new_link_id
        self._mask_200 = _MASK_200_FULL
        self._latest_burst_seq = -1
        self._expected_total_frags = None
        self._received_frag_indices_in_epoch.clear()

    def build_uplink_ack13(
        self,
        *,
        resource_reallocation: int,
        acm_control: SatAcmControl = SatAcmControl.MAINTAIN,
        power_control: SatPowerControl = SatPowerControl.DEFAULT,
    ) -> UplinkAck13Message:
        """Build Uplink ACK #13 at subframe completion."""
        if self._subframe_cqi_samples:
            self._last_avg_cqi = int(
                round(sum(self._subframe_cqi_samples) / len(self._subframe_cqi_samples))
            )
            self._subframe_cqi_samples.clear()

        ack = UplinkAck13Message(
            satellite_id=self.satellite_id,
            ship_node_id=self.source_node_id,
            session_id=self.session_id,
            resource_reallocation=resource_reallocation,
            uplink_cqi=self._last_avg_cqi,
            acm_control=acm_control,
            power_control=power_control,
            ack_nack_mask_200=self._mask_200,
            latest_burst_seq=self._latest_burst_seq,
        )

        # If Link ID changes, reset mask after building #13 per Table 82 Field 8
        if acm_control != SatAcmControl.MAINTAIN:
            cur_idx = VDE_SAT_UL_DC_LINK_IDS.index(self.link_id)
            if acm_control == SatAcmControl.HIGHER_LINK_ID and cur_idx < len(VDE_SAT_UL_DC_LINK_IDS) - 1:
                self.reset_for_link_id_change(VDE_SAT_UL_DC_LINK_IDS[cur_idx + 1])
            elif acm_control == SatAcmControl.LOWER_LINK_ID and cur_idx > 0:
                self.reset_for_link_id_change(VDE_SAT_UL_DC_LINK_IDS[cur_idx - 1])

        return ack


__all__ = [
    "SatAcmControl",
    "SatDataFragment",
    "SatPowerControl",
    "SatResourceAllocationEntry",
    "SatSessionState",
    "UplinkAck13Message",
    "VdeSatUplinkRxSession",
    "VdeSatUplinkTxSession",
    "apply_power_control_w",
    "build_sat_fragments",
]
