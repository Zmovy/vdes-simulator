"""VDE-SAT downlink long-message session state machine (#12 -> #30/#31/#32 -> #29).

Normative references:
- ITU-R M.2092-2 § A5-3.8 & Fig. 54 (Dedicated 5-slot DSCH subchannel bound 1:1 to DC0..DC5)
- ITU-R M.2092-2 § A5-3.10.10 & Table 80 (Downlink ACK #29: 3-subframe redundant 8-bit masks + CQI)
- ITU-R M.2092-2 § A5-3.11 (Downlink retry mechanism: max N retries, 3 consecutive missing #29 abort)
- ITU-R M.2092-2 § A5-3.13.2-3 & Figs. 58-59 (Broadcast & addressed downlink transfers)
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from vdes_sim.core.constants import LINK_ID_SPECS
from vdes_sim.protocols.vde_sat.slotmap import (
    VDE_SAT_DEFAULT_MAX_RETRIES,
    VDE_SAT_DL_ACK_REDUNDANT_SUBFRAMES,
)
from vdes_sim.protocols.vde_sat.uplink_session import (
    SatDataFragment,
    SatSessionState,
    build_sat_fragments,
)


@dataclass(frozen=True, slots=True)
class DownlinkAck29Message:
    """Ship-to-satellite Downlink ACK Message #29 transmitted on 5-slot DSCH (Table 80)."""

    satellite_id: int
    ship_node_id: int
    downlink_cqi: int
    ack_nack_mask_0: int  # 3rd-to-last subframe (8-bit, bit i == 1 => fragment i NACK)
    ack_nack_mask_1: int  # 2nd-to-last subframe
    ack_nack_mask_2: int  # Latest subframe directly before this #29
    latest_subframe_idx: int
    dc_index: int  # 0..5, identifying the bound DSCH subchannel

    def mask_for_lag(self, lag: int) -> int:
        """Return mask for subframe lag (0=latest mask_2, 1=prev mask_1, 2=2-ago mask_0)."""
        if lag == 0:
            return self.ack_nack_mask_2
        if lag == 1:
            return self.ack_nack_mask_1
        if lag == 2:
            return self.ack_nack_mask_0
        raise ValueError(f"Invalid redundancy lag {lag}; expected 0, 1, or 2")


class VdeSatDownlinkTxSession:
    """Satellite-side downlink data session supporting addressed ARQ and broadcast (§ A5-3.11)."""

    def __init__(
        self,
        *,
        session_id: int,
        source_node_id: int,
        dest_node_id: int,  # 0 == broadcast (no #29 ACK required, § A5-3.13.2)
        satellite_id: int,
        payload_bytes: int,
        link_id: int,
        dc_index: int,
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
        self.link_id = link_id
        self.dc_index = dc_index
        self.created_global_slot = created_global_slot
        self.max_retries = max_retries

        self.state: SatSessionState = SatSessionState.ACTIVE
        self.consecutive_missed_acks: int = 0
        self.last_downlink_cqi: int = 60
        self.acm_change_count: int = 0

        self._confirmed_prefix_bytes: int = 0
        self._fragments: list[SatDataFragment] = []
        self._acked_frags: set[int] = set()
        self._retx_queue: list[int] = []
        self._retx_queued_set: set[int] = set()
        self._retries_per_frag: dict[int, int] = {}
        self._next_fresh_idx: int = 0

        # Per-subframe transmitted fragment history for 3-subframe redundant ACK decoding
        self._sf_sent_history: dict[int, list[int]] = {}
        self._sf_processed: set[int] = set()
        self._init_fragments(link_id, start_byte_offset=0)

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
        self._sf_sent_history.clear()
        self._sf_processed.clear()

    @property
    def is_broadcast(self) -> bool:
        return self.dest_node_id == 0

    @property
    def is_finished(self) -> bool:
        return self.state in (
            SatSessionState.COMPLETED,
            SatSessionState.ABORTED_MAX_RETRIES,
            SatSessionState.ABORTED_NO_ACK,
            SatSessionState.ABORTED_CANCELLED,
        )

    def plan_subframe_bursts(self, *, subframe_idx: int, dc_slots: int) -> list[SatDataFragment]:
        """Select downlink fragments to emit during subframe_idx inside dc_slots."""
        if self.state != SatSessionState.ACTIVE:
            return []

        burst_slots = LINK_ID_SPECS[self.link_id].burst_slots
        # Table 80 ACK/NACK mask is 8 bits (max 8 fragments per subframe per DC)
        capacity_bursts = min(8, dc_slots // burst_slots)
        if capacity_bursts <= 0:
            return []

        planned: list[SatDataFragment] = []
        sent_indices: list[int] = []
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

            base = self._fragments[frag_idx]
            sent_indices.append(frag_idx)
            planned.append(
                SatDataFragment(
                    msg_type=base.msg_type,
                    source_node_id=base.source_node_id,
                    satellite_id=base.satellite_id,
                    session_id=base.session_id,
                    dest_node_id=base.dest_node_id,
                    frag_index=base.frag_index,
                    remaining_fragments=base.remaining_fragments,
                    byte_start=base.byte_start,
                    byte_end=base.byte_end,
                    link_id=self.link_id,
                    is_retransmission=is_retx,
                )
            )

        if sent_indices:
            self._sf_sent_history[subframe_idx] = sent_indices

        # Broadcast completes immediately once all fragments have been transmitted (§ A5-3.13.2)
        if self.is_broadcast and self._next_fresh_idx >= len(self._fragments):
            self._confirmed_prefix_bytes = self.payload_bytes
            self.state = SatSessionState.COMPLETED

        return planned

    def on_missing_ack29(self, *, subframe_idx: int) -> None:
        """Handle missing #29 ACK at subframe end (§ A5-3.11: advance; abort after N consecutive)."""
        _ = subframe_idx
        if self.state != SatSessionState.ACTIVE or self.is_broadcast:
            return
        self.consecutive_missed_acks += 1
        if self.consecutive_missed_acks >= self.max_retries:
            self.state = SatSessionState.ABORTED_NO_ACK

    def on_downlink_ack29(
        self,
        ack: DownlinkAck29Message,
        *,
        new_link_id: int | None = None,
    ) -> None:
        """Process ship #29 ACK including retroactive 3-subframe redundant masks (Table 80)."""
        if self.state != SatSessionState.ACTIVE or self.is_broadcast:
            return

        self.consecutive_missed_acks = 0
        self.last_downlink_cqi = ack.downlink_cqi

        # Decode masks oldest -> newest (lag 2 = mask_0, lag 1 = mask_1, lag 0 = mask_2)
        all_latest_acked = True
        for lag in range(VDE_SAT_DL_ACK_REDUNDANT_SUBFRAMES - 1, -1, -1):
            target_sf = ack.latest_subframe_idx - lag
            if target_sf < 0 or target_sf in self._sf_processed:
                continue
            sent_list = self._sf_sent_history.get(target_sf)
            if not sent_list:
                continue
            mask = ack.mask_for_lag(lag)
            self._sf_processed.add(target_sf)
            for bit_pos, frag_idx in enumerate(sent_list):
                is_nack = ((mask >> bit_pos) & 1) == 1
                if not is_nack:
                    self._acked_frags.add(frag_idx)
                    self._retx_queued_set.discard(frag_idx)
                else:
                    if lag == 0:
                        all_latest_acked = False
                    if frag_idx in self._acked_frags:
                        continue
                    retries = self._retries_per_frag.get(frag_idx, 0) + 1
                    self._retries_per_frag[frag_idx] = retries
                    if retries > self.max_retries:
                        self.state = SatSessionState.ABORTED_MAX_RETRIES
                        return
                    if frag_idx not in self._retx_queued_set:
                        self._retx_queue.append(frag_idx)
                        self._retx_queued_set.add(frag_idx)

        if len(self._acked_frags) == len(self._fragments):
            self._confirmed_prefix_bytes = self.payload_bytes
            self.state = SatSessionState.COMPLETED
            return

        # Optional downlink ACM Link ID change when latest subframe has zero NACKs
        if (
            new_link_id is not None
            and new_link_id != self.link_id
            and all_latest_acked
            and not self._retx_queue
        ):
            self.adapt_link_id(new_link_id)

    def adapt_link_id(self, new_link_id: int) -> None:
        """Re-fragment remaining unacknowledged bytes under a new downlink Link ID."""
        if self.state != SatSessionState.ACTIVE or new_link_id == self.link_id:
            return
        confirmed = self._confirmed_prefix_bytes
        for idx, frag in enumerate(self._fragments):
            if idx in self._acked_frags:
                confirmed = max(confirmed, frag.byte_end)
            else:
                break
        self._confirmed_prefix_bytes = confirmed
        self.acm_change_count += 1
        if confirmed >= self.payload_bytes:
            self.state = SatSessionState.COMPLETED
            return
        self._init_fragments(new_link_id, start_byte_offset=confirmed)


class VdeSatDownlinkRxSession:
    """Ship-side VDE-SAT downlink receiver generating 3-subframe redundant #29 ACKs."""

    def __init__(
        self,
        *,
        session_id: int,
        source_node_id: int,
        dest_node_id: int,
        satellite_id: int,
        dc_index: int,
    ) -> None:
        self.session_id = session_id
        self.source_node_id = source_node_id
        self.dest_node_id = dest_node_id
        self.satellite_id = satellite_id
        self.dc_index = dc_index

        self._recent_masks: deque[int] = deque([0, 0, 0], maxlen=VDE_SAT_DL_ACK_REDUNDANT_SUBFRAMES)
        self._last_avg_cqi: int = 60
        self._received_ranges: dict[tuple[int, int], int] = {}

    @property
    def received_payload_bytes(self) -> int:
        if not self._received_ranges:
            return 0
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

    def record_subframe_receptions(
        self,
        *,
        subframe_idx: int,
        received: list[tuple[SatDataFragment | None, bool]],
        avg_cqi: int,
    ) -> None:
        """Compute current subframe's 8-bit ACK/NACK mask and push into 3-subframe history."""
        _ = subframe_idx
        mask = 0
        for bit_pos, (frag, decoded_ok) in enumerate(received[:8]):
            if decoded_ok and frag is not None:
                self._received_ranges[(frag.byte_start, frag.byte_end)] = frag.num_bytes
            else:
                mask |= 1 << bit_pos
        self._recent_masks.append(mask)
        self._last_avg_cqi = avg_cqi

    def build_downlink_ack29(self, *, subframe_idx: int) -> DownlinkAck29Message:
        """Build Message #29 carrying masks for last 3 subframes (Table 80)."""
        m0, m1, m2 = self._recent_masks[0], self._recent_masks[1], self._recent_masks[2]
        return DownlinkAck29Message(
            satellite_id=self.satellite_id,
            ship_node_id=self.dest_node_id,
            downlink_cqi=self._last_avg_cqi,
            ack_nack_mask_0=m0,
            ack_nack_mask_1=m1,
            ack_nack_mask_2=m2,
            latest_subframe_idx=subframe_idx,
            dc_index=self.dc_index,
        )


__all__ = [
    "DownlinkAck29Message",
    "VdeSatDownlinkRxSession",
    "VdeSatDownlinkTxSession",
]
