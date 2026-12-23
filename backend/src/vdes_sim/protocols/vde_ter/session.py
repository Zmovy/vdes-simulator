"""VDE-TER long data session ARQ state machine (#90/#4/#74/#75/#76/#13) & short messages (#92/#93).

Normative references:
- ITU-R M.2092-2 Tables 37-41, 49-51 (Messages #4, #13, #90, #92, #93, #74, #75, #76)
- ITU-R M.2092-2 § A4-4.7 (ACM rate adaption & re-fragmentation from first unacknowledged fragment)
- ITU-R M.2092-2 § A4-4.17 (Data session transmission, <= 14 fragments/TDMA frame, continuation)
- ITU-R M.2092-2 § A4-4.18 (3-frame redundant ACK/NACK masks, max 3 retries/fragment, 3-frame loss abort)
- ITU-R M.2092-2 § A4-4.20-4.23, § A4-4.27 (Short data messages, TDMA frame delay >= 1, retry limit)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from vdes_sim.plugins.base import BaseAcmPolicy
from vdes_sim.protocols.vde_ter.acm import (
    AcmOrEdnCommand,
    ThresholdHysteresisAcm,
    compute_acm_command,
    get_allowed_link_ids_for_bandwidth,
    net_fragment_payload_bytes,
)
from vdes_sim.protocols.vde_ter.slotmap import (
    VDE_TER_MAX_FRAGS_PER_TDMA_FRAME,
    VDE_TER_MAX_MISSED_ACK_FRAMES,
    VDE_TER_MAX_RETRIES,
    VDE_TER_NO_RESOURCE_LC,
    VdeTerMessageType,
)


class SessionState(str, Enum):
    """Lifecycle states of a VDE-TER long data transfer session."""

    IDLE = "idle"
    WAIT_ALLOCATION = "wait_allocation"
    SCHEDULED = "scheduled"
    TRANSMITTING = "transmitting"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ResourceAllocationMessage:
    """VDE-TER Message #4 Resource Allocation (ITU-R M.2092-2 Table 37 & § A4-4.23)."""

    source_id: int
    dest_id: int
    lc_tx: int
    lc_rx: int
    link_id: int
    tdma_frame_delay: int = 1
    session_id: int = 0
    cqi: int = 120

    def __post_init__(self) -> None:
        if self.lc_tx != VDE_TER_NO_RESOURCE_LC and self.tdma_frame_delay < 1:
            raise ValueError(
                f"tdma_frame_delay must be >= 1 for valid LC assignment (Table 37 / § A4-4.23), "
                f"got {self.tdma_frame_delay}"
            )


@dataclass(frozen=True, slots=True)
class AckNackMessage:
    """VDE-TER Message #13 ACK/NACK with 3-frame redundant 16-bit masks (Table 38)."""

    source_id: int
    dest_id: int
    session_id: int
    mask_0: int  # 3rd-to-last TDMA frame (tdma_frame - 2)
    mask_1: int  # 2nd-to-last TDMA frame (tdma_frame - 1)
    mask_2: int  # Latest TDMA frame (tdma_frame)
    cqi: int
    acm_or_edn: AcmOrEdnCommand = AcmOrEdnCommand.MAINTAIN
    power_setting: int = 0
    tdma_frame: int = 0


@dataclass(slots=True)
class VdeTerFragment:
    """Single data fragment (#74 Start / #75 Continuation / #76 End, Tables 49–51)."""

    frag_num: int  # 0..255 wrapping counter
    frame_frag_index: int  # 0..13 position inside current TDMA frame
    total_frags_in_frame: int  # 1..14
    msg_type: VdeTerMessageType
    byte_start: int
    byte_end: int
    continue_resource_usage: bool
    link_id: int
    retry_count: int = 0

    @property
    def num_bytes(self) -> int:
        return self.byte_end - self.byte_start


def _merge_intervals(intervals: list[tuple[int, int]], start: int, end: int) -> list[tuple[int, int]]:
    """Insert [start, end) into sorted disjoint intervals and return merged list."""
    if end <= start:
        return intervals
    merged: list[tuple[int, int]] = []
    inserted = False
    for s, e in intervals:
        if e < start:
            merged.append((s, e))
        elif end < s:
            if not inserted:
                merged.append((start, end))
                inserted = True
            merged.append((s, e))
        else:
            start = min(start, s)
            end = max(end, e)
    if not inserted:
        merged.append((start, end))
    return merged


def _total_covered_bytes(intervals: list[tuple[int, int]]) -> int:
    return sum(e - s for s, e in intervals)


def _first_uncovered_byte(intervals: list[tuple[int, int]], total_bytes: int) -> int:
    cursor = 0
    for s, e in intervals:
        if s > cursor:
            return cursor
        cursor = max(cursor, e)
    return min(cursor, total_bytes)


class VdeTerTxSession:
    """Transmitter-side VDE-TER long data session state machine (§ A4-4.7, § A4-4.17–4.18)."""

    def __init__(
        self,
        *,
        session_id: int,
        source_id: int,
        dest_id: int,
        total_payload_bytes: int,
        initial_link_id: int,
        bandwidth_khz: int = 100,
        created_global_slot: int = 0,
        original_dest_id: int | None = None,
        is_relay_hop: bool = False,
    ) -> None:
        if total_payload_bytes <= 0:
            raise ValueError(f"total_payload_bytes must be > 0, got {total_payload_bytes}")
        self.session_id: int = session_id
        self.source_id: int = source_id
        self.dest_id: int = dest_id
        self.original_dest_id: int = original_dest_id if original_dest_id is not None else dest_id
        self.is_relay_hop: bool = is_relay_hop
        self.total_payload_bytes: int = total_payload_bytes
        self.bandwidth_khz: int = bandwidth_khz
        self.allowed_link_ids: tuple[int, int, int] = get_allowed_link_ids_for_bandwidth(bandwidth_khz)
        if initial_link_id not in self.allowed_link_ids:
            raise ValueError(
                f"initial_link_id {initial_link_id} not valid for {bandwidth_khz} kHz tier {self.allowed_link_ids}"
            )
        self.current_link_id: int = initial_link_id
        self.created_global_slot: int = created_global_slot

        self.state: SessionState = SessionState.IDLE
        self.failure_reason: str | None = None

        # Assigned LC pair & TDMA timing
        self.lc_tx: int | None = None
        self.lc_rx: int | None = None
        self.next_tx_tdma_frame: int | None = None
        self.last_tx_tdma_frame: int | None = None

        # Request #90 retry tracking
        self.req90_retries: int = 0
        self.req90_last_tx_slot: int | None = None

        # Fragmentation, byte progress, and 3-frame ARQ history
        self._next_frag_num: int = 0
        self.next_new_byte_offset: int = 0
        self._acked_intervals: list[tuple[int, int]] = []
        self.pending_retransmits: list[VdeTerFragment] = []
        self._unprocessed_frames: dict[int, list[VdeTerFragment]] = {}
        self._frame_batches_sent: dict[int, list[VdeTerFragment]] = {}
        self.consecutive_missed_acks: int = 0
        self.acm_changes: int = 0
        self.fragments_transmitted: int = 0
        self.fragments_retransmitted: int = 0

    @property
    def acked_bytes(self) -> int:
        return _total_covered_bytes(self._acked_intervals)

    @property
    def is_finished(self) -> bool:
        return self.state in (SessionState.COMPLETED, SessionState.FAILED)

    def on_resource_request_sent(self, global_slot: int) -> None:
        """Record transmission of #90 Resource Request on RAC/ASC."""
        self.req90_last_tx_slot = global_slot
        if self.state == SessionState.IDLE:
            self.state = SessionState.WAIT_ALLOCATION

    def on_resource_allocated(
        self, alloc: ResourceAllocationMessage, current_tdma_frame: int
    ) -> None:
        """Apply #4 Resource Allocation (delay >= 1 TDMA frame, § A4-4.23)."""
        if alloc.lc_tx == VDE_TER_NO_RESOURCE_LC:
            self.state = SessionState.FAILED
            self.failure_reason = "no_resource"
            return
        self.lc_tx = alloc.lc_tx
        self.lc_rx = alloc.lc_rx
        if alloc.link_id in self.allowed_link_ids:
            self.current_link_id = alloc.link_id
        self.next_tx_tdma_frame = current_tdma_frame + alloc.tdma_frame_delay
        if self.state in (SessionState.IDLE, SessionState.WAIT_ALLOCATION):
            self.state = SessionState.SCHEDULED

    def has_data_to_send(self) -> bool:
        """Return True if there are pending retransmits or unsent payload bytes."""
        return bool(self.pending_retransmits) or (
            self.next_new_byte_offset < self.total_payload_bytes
        )

    def prepare_frame_fragments(
        self,
        tdma_frame: int,
        *,
        max_frags: int = VDE_TER_MAX_FRAGS_PER_TDMA_FRAME,
    ) -> list[VdeTerFragment]:
        """Build up to max_frags (<= 14) fragments (#74/#75/#76) for a TDMA frame (§ A4-4.17).

        Supports § A4-4.19.1 AIS conflict avoidance by letting the caller lower max_frags
        by the number of own-ship AIS TX slots overlapping this LC in tdma_frame.
        """
        if self.is_finished:
            return []
        if tdma_frame in self._frame_batches_sent:
            return self._frame_batches_sent[tdma_frame]

        limit = max(1, min(VDE_TER_MAX_FRAGS_PER_TDMA_FRAME, max_frags))
        raw_items: list[tuple[int, int, int, int, int]] = []
        # Tuple: (frag_num, byte_start, byte_end, link_id, retry_count)

        # 1) Pending selective retransmits take priority
        while self.pending_retransmits and len(raw_items) < limit:
            rf = self.pending_retransmits.pop(0)
            raw_items.append((rf.frag_num, rf.byte_start, rf.byte_end, self.current_link_id, rf.retry_count))

        # 2) Fresh payload fragments carved at current Link ID payload size
        chunk_bytes = net_fragment_payload_bytes(self.current_link_id)
        while self.next_new_byte_offset < self.total_payload_bytes and len(raw_items) < limit:
            b_start = self.next_new_byte_offset
            b_end = min(self.total_payload_bytes, b_start + chunk_bytes)
            fnum = self._next_frag_num
            self._next_frag_num = (self._next_frag_num + 1) % 256
            self.next_new_byte_offset = b_end
            raw_items.append((fnum, b_start, b_end, self.current_link_id, 0))

        if not raw_items:
            return []

        n = len(raw_items)
        more_after = self.has_data_to_send() or bool(self._unprocessed_frames)
        batch: list[VdeTerFragment] = []
        for idx, (fnum, b_start, b_end, lid, rcnt) in enumerate(raw_items):
            # Normative fragment type ordering (§ A4-4.17):
            # 1 frag -> [#74]; 2 frags -> [#74, #76]; >=3 frags -> [#74, #75..., #76]
            if idx == 0:
                mtype = VdeTerMessageType.START_FRAGMENT
            elif idx == n - 1:
                mtype = VdeTerMessageType.END_FRAGMENT
            else:
                mtype = VdeTerMessageType.CONT_FRAGMENT

            cont_flag = more_after if (idx == n - 1) else True
            frag = VdeTerFragment(
                frag_num=fnum,
                frame_frag_index=idx,
                total_frags_in_frame=n,
                msg_type=mtype,
                byte_start=b_start,
                byte_end=b_end,
                continue_resource_usage=cont_flag,
                link_id=lid,
                retry_count=rcnt,
            )
            batch.append(frag)
            self.fragments_transmitted += 1
            if rcnt > 0:
                self.fragments_retransmitted += 1

        self.state = SessionState.TRANSMITTING
        self.last_tx_tdma_frame = tdma_frame
        self._unprocessed_frames[tdma_frame] = batch
        self._frame_batches_sent[tdma_frame] = batch
        return batch

    def on_ack_nack(
        self,
        ack: AckNackMessage,
        current_tdma_frame: int,
        *,
        continuation_alloc: ResourceAllocationMessage | None = None,
    ) -> None:
        """Process received #13 ACK/NACK with 3-frame redundant masks & ACM/EDN (§ A4-4.18)."""
        if self.is_finished:
            return

        self.consecutive_missed_acks = 0
        any_nack_seen = False

        # Process up to 3 TDMA frames in chronological order (Table 38: mask_0=F-2, mask_1=F-1, mask_2=F)
        frame_masks = (
            (current_tdma_frame - 2, ack.mask_0),
            (current_tdma_frame - 1, ack.mask_1),
            (current_tdma_frame, ack.mask_2),
        )
        for frame_idx, mask in frame_masks:
            batch = self._unprocessed_frames.pop(frame_idx, None)
            if batch is None:
                continue
            for bit_idx, frag in enumerate(batch):
                if (mask >> bit_idx) & 1:
                    any_nack_seen = True
                    frag.retry_count += 1
                    if frag.retry_count > VDE_TER_MAX_RETRIES:
                        self.state = SessionState.FAILED
                        self.failure_reason = "aborted_max_retries"
                        return
                    self.pending_retransmits.append(frag)
                else:
                    self._acked_intervals = _merge_intervals(
                        self._acked_intervals, frag.byte_start, frag.byte_end
                    )

        # Handle ACM / EDN command (Table 38 Field 10)
        if ack.acm_or_edn == AcmOrEdnCommand.END_DELIVERY_NOTIFICATION:
            if self.acked_bytes >= self.total_payload_bytes and not self.pending_retransmits:
                self.state = SessionState.COMPLETED
            else:
                self.state = SessionState.FAILED
                self.failure_reason = "aborted_edn"
            return

        # Link ID change only permitted when ACK/NACK mask == 0 (all received cleanly, Table 38)
        if ack.mask_2 == 0 and not any_nack_seen:
            cur_idx = self.allowed_link_ids.index(self.current_link_id)
            new_link_id = self.current_link_id
            if (
                ack.acm_or_edn == AcmOrEdnCommand.INCREMENT_LINK_ID
                and cur_idx < len(self.allowed_link_ids) - 1
            ):
                new_link_id = self.allowed_link_ids[cur_idx + 1]
            elif ack.acm_or_edn == AcmOrEdnCommand.DECREASE_LINK_ID and cur_idx > 0:
                new_link_id = self.allowed_link_ids[cur_idx - 1]

            if new_link_id != self.current_link_id:
                self.current_link_id = new_link_id
                self.acm_changes += 1
                # § A4-4.7: Re-fragment remaining data starting at first unacknowledged byte
                if not self.pending_retransmits and not self._unprocessed_frames:
                    self.next_new_byte_offset = _first_uncovered_byte(
                        self._acked_intervals, self.total_payload_bytes
                    )

        # Check full session completion
        if (
            self.acked_bytes >= self.total_payload_bytes
            and not self.pending_retransmits
            and not self._unprocessed_frames
        ):
            self.state = SessionState.COMPLETED
            return

        # Apply continuation allocation (#4 piggybacked on DSCH or ASC) if present
        if continuation_alloc is not None and continuation_alloc.lc_tx != VDE_TER_NO_RESOURCE_LC:
            self.lc_tx = continuation_alloc.lc_tx
            self.lc_rx = continuation_alloc.lc_rx
            self.next_tx_tdma_frame = current_tdma_frame + continuation_alloc.tdma_frame_delay
        elif self.has_data_to_send():
            self.next_tx_tdma_frame = current_tdma_frame + 1

    def on_ack_missed(self, tdma_frame: int) -> None:
        """Handle missing #13 ACK/NACK at end of tdma_frame (§ A4-4.18).

        Transmitter continues as if acknowledged for frames 1 & 2 (relying on redundant masks
        in subsequent #13), and immediately aborts upon 3 consecutive frames without ACK.
        """
        if self.is_finished:
            return
        self.consecutive_missed_acks += 1
        if self.consecutive_missed_acks >= VDE_TER_MAX_MISSED_ACK_FRAMES:
            self.state = SessionState.FAILED
            self.failure_reason = "aborted_no_ack"
            return
        if self.has_data_to_send():
            self.next_tx_tdma_frame = tdma_frame + 1


class VdeTerRxSession:
    """Receiver-side VDE-TER long data session tracker building 3-frame redundant #13 ACKs."""

    def __init__(
        self,
        *,
        session_id: int,
        source_id: int,
        dest_id: int,
        link_id: int,
        bandwidth_khz: int = 100,
        acm_policy: BaseAcmPolicy | None = None,
        lc_tx: int | None = None,
        lc_rx: int | None = None,
        total_expected_bytes: int | None = None,
    ) -> None:
        self.session_id: int = session_id
        self.source_id: int = source_id
        self.dest_id: int = dest_id
        self.bandwidth_khz: int = bandwidth_khz
        self.allowed_link_ids: tuple[int, int, int] = get_allowed_link_ids_for_bandwidth(bandwidth_khz)
        self.current_link_id: int = link_id
        self.acm_policy: BaseAcmPolicy = (
            acm_policy if acm_policy is not None else ThresholdHysteresisAcm()
        )
        self.lc_tx: int | None = lc_tx
        self.lc_rx: int | None = lc_rx
        self.total_expected_bytes: int | None = total_expected_bytes

        self._received_intervals: list[tuple[int, int]] = []
        self._frame_expected_frags: dict[int, int] = {}
        self._frame_received_bits: dict[int, set[int]] = {}
        self._frame_cqis: dict[int, list[int]] = {}
        self._frame_masks: dict[int, int] = {}
        self._frame_continue_flag: dict[int, bool] = {}
        self._frag_nack_counts: dict[int, int] = {}
        self.completed: bool = False
        self.aborted: bool = False
        self.last_active_tdma_frame: int = -1

    @property
    def unique_received_bytes(self) -> int:
        return _total_covered_bytes(self._received_intervals)

    def on_fragment_received(self, frag: VdeTerFragment, tdma_frame: int, *, cqi: int) -> None:
        """Record a decoded fragment (#74/#75/#76) within tdma_frame."""
        self.last_active_tdma_frame = max(self.last_active_tdma_frame, tdma_frame)
        self._frame_expected_frags[tdma_frame] = frag.total_frags_in_frame
        self._frame_received_bits.setdefault(tdma_frame, set()).add(frag.frame_frag_index)
        self._frame_cqis.setdefault(tdma_frame, []).append(cqi)
        self._received_intervals = _merge_intervals(
            self._received_intervals, frag.byte_start, frag.byte_end
        )
        if frag.msg_type == VdeTerMessageType.END_FRAGMENT or (
            frag.msg_type == VdeTerMessageType.START_FRAGMENT and frag.total_frags_in_frame == 1
        ):
            self._frame_continue_flag[tdma_frame] = frag.continue_resource_usage

    def wants_continuation(self, tdma_frame: int) -> bool:
        """Return True if the transmitter requested continuation or fragments were missed."""
        mask = self._frame_masks.get(tdma_frame, 0)
        if mask != 0:
            return True
        return self._frame_continue_flag.get(tdma_frame, False)

    def build_ack_nack(
        self,
        tdma_frame: int,
        *,
        force_edn: bool = False,
        expected_frags_fallback: int = VDE_TER_MAX_FRAGS_PER_TDMA_FRAME,
    ) -> AckNackMessage:
        """Construct #13 ACK/NACK at DSCH slot of tdma_frame with 3-frame redundant masks."""
        expected = self._frame_expected_frags.get(tdma_frame, expected_frags_fallback)
        received = self._frame_received_bits.get(tdma_frame, set())

        mask_2 = 0
        for idx in range(expected):
            if idx not in received:
                mask_2 |= 1 << idx
                self._frag_nack_counts[idx] = self._frag_nack_counts.get(idx, 0) + 1

        self._frame_masks[tdma_frame] = mask_2
        mask_1 = self._frame_masks.get(tdma_frame - 1, 0)
        mask_0 = self._frame_masks.get(tdma_frame - 2, 0)

        cqis = self._frame_cqis.get(tdma_frame, [])
        avg_cqi = int(round(sum(cqis) / len(cqis))) if cqis else 120

        all_acked = mask_2 == 0 and len(received) > 0
        if force_edn:
            cmd = AcmOrEdnCommand.END_DELIVERY_NOTIFICATION
        else:
            next_lid = self.acm_policy.select_link_id(
                self.current_link_id,
                avg_cqi,
                self.allowed_link_ids,
                all_acked=all_acked,
            )
            cmd = compute_acm_command(self.current_link_id, next_lid, self.allowed_link_ids)
            if cmd in (AcmOrEdnCommand.INCREMENT_LINK_ID, AcmOrEdnCommand.DECREASE_LINK_ID):
                self.current_link_id = next_lid

        if all_acked and not self._frame_continue_flag.get(tdma_frame, False):
            if self.total_expected_bytes is None or self.unique_received_bytes >= self.total_expected_bytes:
                self.completed = True

        return AckNackMessage(
            source_id=self.dest_id,
            dest_id=self.source_id,
            session_id=self.session_id,
            mask_0=mask_0,
            mask_1=mask_1,
            mask_2=mask_2,
            cqi=avg_cqi,
            acm_or_edn=cmd,
            tdma_frame=tdma_frame,
        )
