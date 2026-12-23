"""ASM MITDMA chained slot allocation & selective retransmission (ITU-R M.2092-2 § A3-6.4–6.5).

Normative references:
- ITU-R M.2092-2 § A3-3.1.3, § A3-5.1: All blocks in an MITDMA chain MUST stay on the same channel;
  terrestrial Msg 5 ACK MUST be sent on the same channel as the initial addressed message.
- ITU-R M.2092-2 § A3-4.5.7.1–2, Table 20: 38-bit MITDMA communication state (TBC 0..15,
  Block ID 0..14, Slot Increment 1/2/3 in [20, 255], Number of Slots 1..3); Block 0 is always
  1-slot RATDMA; up to 15 chained transmissions.
- ITU-R M.2092-2 § A3-6.4.1, Fig. 21: Addressed MITDMA announces the 1-slot Msg 5 (Link ID 5)
  ACK return slot in the last three transmissions (Tx n-2, Tx n-1, Tx n).
- ITU-R M.2092-2 § A3-6.5.2, Table 23, Table 31, Fig. 22: 16-bit ACK/NACK mask (bit b = 1 means
  Block b failed, bit 15 = 0); selective retransmission MUST always include Block 0 first, keep
  Session ID & Block IDs, set Retransmit flag = 1, max 3 retries, and abort if retx > 22 slots/min.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np

from vdes_sim.core.constants import SLOTS_PER_FRAME
from vdes_sim.core.types import ChannelId, SlotStateView
from vdes_sim.protocols.asm.ratdma import AsmRatdmaController
from vdes_sim.protocols.asm.rate_control import ASM_MAX_RETRANSMISSIONS, AsmRateController
from vdes_sim.protocols.asm.slot_selection import (
    ASM_ACK_LINK_ID,
    ASM_APPLICATION_DATA_BITS,
    ASM_MIN_CANDIDATE_SLOTS,
    AsmFrameMap,
    AsmMessageType,
    classify_asm_slot_rule,
    select_asm_candidate_slots,
)

# Normative MITDMA constants (ITU-R M.2092-2 § A3-4.5.7.2, Table 20, § A3-6.4)
ASM_MITDMA_MAX_CHAIN_BLOCKS: int = 15  # Block ID 0..14
ASM_MITDMA_MAX_LOOKAHEAD: int = 3  # Slot Increments 1, 2, 3
ASM_MITDMA_MIN_SLOT_INCREMENT: int = 20  # Table 20
ASM_MITDMA_MAX_SLOT_INCREMENT: int = 255  # Table 20
ASM_MITDMA_ACK_ANNOUNCE_BLOCKS: int = 3  # § A3-6.4.1 (last 3 transmissions)


@dataclass(frozen=True, slots=True)
class MitdmaCommState:
    """38-bit MITDMA communication state (ITU-R M.2092-2 Table 20)."""

    transmit_block_counter: int  # 1..15 (1 = last block in chain; 0 = recurring)
    block_id: int  # 0..14
    slot_increment_1: int = 0
    num_slots_1: int = 0
    slot_increment_2: int = 0
    num_slots_2: int = 0
    slot_increment_3: int = 0
    num_slots_3: int = 0

    def resolve_reservations(self, current_global_slot: int) -> list[tuple[int, int]]:
        """Resolve chained relative slot increments into [(global_slot, num_slots), ...]."""
        reservations: list[tuple[int, int]] = []
        if self.slot_increment_1 <= 0 or self.num_slots_1 <= 0:
            return reservations
        g1 = current_global_slot + self.slot_increment_1
        reservations.append((g1, self.num_slots_1))
        if self.slot_increment_2 <= 0 or self.num_slots_2 <= 0:
            return reservations
        g2 = g1 + self.slot_increment_2
        reservations.append((g2, self.num_slots_2))
        if self.slot_increment_3 <= 0 or self.num_slots_3 <= 0:
            return reservations
        g3 = g2 + self.slot_increment_3
        reservations.append((g3, self.num_slots_3))
        return reservations


@dataclass(frozen=True, slots=True)
class MitdmaBlock:
    """Single transmission block within an MITDMA chain."""

    block_id: int  # 0..14
    link_id: int  # Block 0: Link ID 5 (FEC) or 1 (no FEC); Blocks 1..14: 5/6/7 or 1/2/3
    num_slots: int  # 1 for Block 0; 1..3 for subsequent blocks
    payload_bits: int


def segment_payload_into_mitdma_blocks(
    payload_bits: int,
    *,
    addressed: bool = True,
    use_fec: bool = True,
) -> list[MitdmaBlock]:
    """Segment application payload into an MITDMA chain of up to 15 blocks (§ A3-6.4, Tables 27/29).

    Block 0 is ALWAYS a 1-slot transmission (§ A3-4.5.7.2). Subsequent blocks pack greedily
    into 3-slot packets (with the final tail block sized to 1, 2, or 3 slots). Raises ValueError
    if payload_bits exceeds the 15-block maximum chain capacity (PI NACK per § A3-6.4).
    """
    if payload_bits <= 0:
        raise ValueError(f"payload_bits must be positive, got {payload_bits}")

    msg_type = (
        AsmMessageType.SCHEDULED_ADDRESSED if addressed else AsmMessageType.SCHEDULED_BROADCAST
    )
    caps = ASM_APPLICATION_DATA_BITS[msg_type]
    lid_1, lid_2, lid_3 = (5, 6, 7) if use_fec else (1, 2, 3)
    cap_1, cap_2, cap_3 = caps[lid_1], caps[lid_2], caps[lid_3]

    max_total_bits = cap_1 + (ASM_MITDMA_MAX_CHAIN_BLOCKS - 1) * cap_3
    if payload_bits > max_total_bits:
        raise ValueError(
            f"Payload ({payload_bits} bits) exceeds 15-block MITDMA maximum ({max_total_bits} bits)"
        )

    blocks: list[MitdmaBlock] = []
    # Block 0: always 1-slot RATDMA (§ A3-4.5.7.2)
    b0_bits = min(payload_bits, cap_1)
    blocks.append(MitdmaBlock(block_id=0, link_id=lid_1, num_slots=1, payload_bits=b0_bits))
    remaining = payload_bits - b0_bits

    next_id = 1
    while remaining > 0:
        if remaining <= cap_1:
            lid, ns, take = lid_1, 1, remaining
        elif remaining <= cap_2:
            lid, ns, take = lid_2, 2, remaining
        else:
            lid, ns, take = lid_3, 3, min(remaining, cap_3)
        blocks.append(MitdmaBlock(block_id=next_id, link_id=lid, num_slots=ns, payload_bits=take))
        remaining -= take
        next_id += 1

    return blocks


def encode_ack_nack_mask(
    expected_block_ids: Iterable[int],
    received_block_ids: Iterable[int],
) -> int:
    """Encode 16-bit Msg 5 ACK/NACK mask (ITU-R M.2092-2 Table 31).

    Bit b (0..14) = 1 indicates Block b failed; 0 indicates received OK; bit 15 = 0.
    """
    rx_set = set(received_block_ids)
    mask = 0
    for bid in expected_block_ids:
        if not (0 <= bid < ASM_MITDMA_MAX_CHAIN_BLOCKS):
            raise ValueError(f"Block ID must be in [0, 14], got {bid}")
        if bid not in rx_set:
            mask |= 1 << bid
    return mask & 0x7FFF  # Bit 15 (MSB) always 0


def decode_ack_nack_mask(mask: int) -> list[int]:
    """Decode 16-bit Msg 5 ACK/NACK mask into sorted list of failed Block IDs (0..14)."""
    return [bid for bid in range(ASM_MITDMA_MAX_CHAIN_BLOCKS) if (mask >> bid) & 1]


@dataclass(frozen=True, slots=True)
class MitdmaTxEvent:
    """Transmission event emitted by MitdmaChainSession for a single MITDMA block."""

    source_id: int
    dest_id: int | None
    session_id: int
    channel: ChannelId
    global_slot: int
    block_id: int
    link_id: int
    num_slots: int
    payload_bits: int
    comm_state: MitdmaCommState
    retransmit_flag: bool
    is_ratdma_first_block: bool


@dataclass(frozen=True, slots=True)
class MitdmaAckEvent:
    """Msg 5 ACK transmission event emitted by MitdmaReceiverSession (Link ID 5, same channel)."""

    rx_node_id: int
    dest_source_id: int
    session_id: int
    channel: ChannelId
    global_slot: int
    link_id: int
    ack_nack_mask: int
    cqi: int = 0


class MitdmaChainSession:
    """Transmitter-side MITDMA chain & selective retransmission state machine (§ A3-6.4–6.5)."""

    def __init__(
        self,
        *,
        source_id: int,
        dest_id: int | None,
        session_id: int,
        channel: ChannelId,
        blocks: list[MitdmaBlock],
        addressed: bool = True,
        max_retransmissions: int = ASM_MAX_RETRANSMISSIONS,
        rng: Any | None = None,
    ) -> None:
        if not blocks or len(blocks) > ASM_MITDMA_MAX_CHAIN_BLOCKS:
            raise ValueError(
                f"MITDMA chain must contain 1..{ASM_MITDMA_MAX_CHAIN_BLOCKS} blocks, got {len(blocks)}"
            )
        if blocks[0].block_id != 0 or blocks[0].num_slots != 1:
            raise ValueError("MITDMA Block 0 must have block_id=0 and num_slots=1 (§ A3-4.5.7.2)")

        self.source_id: int = source_id
        self.dest_id: int | None = dest_id
        self.session_id: int = session_id
        self.channel: ChannelId = channel
        self.addressed: bool = addressed
        self.max_retransmissions: int = max_retransmissions
        self.rng: Any = rng if rng is not None else np.random.default_rng(source_id + session_id)

        self._orig_blocks_by_id: dict[int, MitdmaBlock] = {b.block_id: b for b in blocks}
        self._active_blocks: list[MitdmaBlock] = list(blocks)
        self._ratdma: AsmRatdmaController = AsmRatdmaController(source_id, rng=self.rng)

        self._retransmit_flag: bool = False
        self.retransmissions_done: int = 0
        self.is_complete: bool = False
        self.succeeded: bool = False
        self.aborted_due_to_retx_limit: bool = False

        self._pending_start_ratdma: bool = True
        self._waiting_block0_ratdma: bool = False
        self._next_idx: int = 0
        self._scheduled_slots: dict[int, int] = {}
        self._ack_global_slot: int | None = None
        self._awaiting_ack: bool = False
        self._chain_tx_slots_used: int = 0

    @property
    def awaiting_ack(self) -> bool:
        return self._awaiting_ack

    @property
    def ack_global_slot(self) -> int | None:
        return self._ack_global_slot

    def _pick_future_slot(
        self,
        reference_global_slot: int,
        num_slots: int,
        frame_map: AsmFrameMap,
        external_view: SlotStateView | None,
        current_global_slot: int,
    ) -> int:
        """Select a future slot within [ref + 20, ref + 255] via § A3-4.5.3 candidate rules."""
        win_start = reference_global_slot + ASM_MITDMA_MIN_SLOT_INCREMENT
        win_end = reference_global_slot + ASM_MITDMA_MAX_SLOT_INCREMENT
        win_globals = list(range(win_start, win_end + 1))
        win_mod = [g % SLOTS_PER_FRAME for g in win_globals]
        mod_to_global = {g % SLOTS_PER_FRAME: g for g in win_globals}

        sel = select_asm_candidate_slots(
            frame_map,
            self.channel,
            win_mod,
            global_slot=current_global_slot,
            external_view=external_view,
            num_slots=num_slots,
            min_candidates=ASM_MIN_CANDIDATE_SLOTS,
        )
        if sel.sufficient and sel.candidates:
            idx = int(self.rng.integers(0, len(sel.candidates)))
            return mod_to_global[sel.candidates[idx].start_slot]

        # Fallback: pick any eligible slot within [ref + 20, ref + 255] so active chain continues
        eligible: list[int] = []
        for g in win_globals:
            ok = True
            for off in range(num_slots):
                if (
                    classify_asm_slot_rule(
                        frame_map,
                        self.channel,
                        (g + off) % SLOTS_PER_FRAME,
                        current_global_slot,
                        external_view=external_view,
                    )
                    is None
                ):
                    ok = False
                    break
            if ok:
                eligible.append(g)
        if eligible:
            idx = int(self.rng.integers(0, len(eligible)))
            return eligible[idx]
        return win_start

    def _plan_lookahead_and_build_comm_state(
        self,
        idx: int,
        current_global_slot: int,
        frame_map: AsmFrameMap,
        external_view: SlotStateView | None,
    ) -> MitdmaCommState:
        """Reserve up to 3 lookahead items (subsequent blocks + ACK slot in last 3 blocks)."""
        total_len = len(self._active_blocks)
        blk = self._active_blocks[idx]
        tbc = total_len - idx  # 1 on final block, total_len on Block 0 (Table 20)

        # Build up to 3 lookahead reservation items: (global_slot, num_slots)
        items: list[tuple[int, int]] = []
        ref_slot = current_global_slot

        # 1) Subsequent data blocks up to 3 ahead
        for future_idx in range(idx + 1, min(total_len, idx + 1 + ASM_MITDMA_MAX_LOOKAHEAD)):
            f_blk = self._active_blocks[future_idx]
            if future_idx not in self._scheduled_slots:
                chosen = self._pick_future_slot(
                    ref_slot, f_blk.num_slots, frame_map, external_view, current_global_slot
                )
                self._scheduled_slots[future_idx] = chosen
                frame_map.mark_internal(
                    self.channel,
                    chosen % SLOTS_PER_FRAME,
                    self.source_id,
                    current_global_slot,
                    num_slots=f_blk.num_slots,
                )
            f_slot = self._scheduled_slots[future_idx]
            items.append((f_slot, f_blk.num_slots))
            ref_slot = f_slot

        # 2) Addressed MITDMA: last 3 blocks (tbc in {3, 2, 1}) announce the 1-slot ACK slot (§ A3-6.4.1)
        if self.addressed and tbc <= ASM_MITDMA_ACK_ANNOUNCE_BLOCKS and len(items) < 3:
            if self._ack_global_slot is None:
                self._ack_global_slot = self._pick_future_slot(
                    ref_slot, 1, frame_map, external_view, current_global_slot
                )
                frame_map.mark_unavailable(
                    self.channel,
                    self._ack_global_slot % SLOTS_PER_FRAME,
                    current_global_slot,
                    owner_id=self.dest_id if self.dest_id is not None else -1,
                    num_slots=1,
                )
            items.append((self._ack_global_slot, 1))

        inc1 = items[0][0] - current_global_slot if len(items) >= 1 else 0
        ns1 = items[0][1] if len(items) >= 1 else 0
        inc2 = items[1][0] - items[0][0] if len(items) >= 2 else 0
        ns2 = items[1][1] if len(items) >= 2 else 0
        inc3 = items[2][0] - items[1][0] if len(items) >= 3 else 0
        ns3 = items[2][1] if len(items) >= 3 else 0

        return MitdmaCommState(
            transmit_block_counter=tbc,
            block_id=blk.block_id,
            slot_increment_1=inc1,
            num_slots_1=ns1,
            slot_increment_2=inc2,
            num_slots_2=ns2,
            slot_increment_3=inc3,
            num_slots_3=ns3,
        )

    def _start_selective_retransmission(
        self,
        failed_block_ids: list[int],
        global_slot: int,
        rate_controller: AsmRateController,
        channel_load_ratio: float,
    ) -> None:
        """Prepare selective retransmission chain with Block 0 forced first (§ A3-6.5.2, Table 23)."""
        if self.retransmissions_done >= self.max_retransmissions:
            self._awaiting_ack = False
            self.is_complete = True
            self.succeeded = False
            return

        # Mandatory: Block 0 is ALWAYS retransmitted first regardless of prior success (§ A3-6.5.2)
        ordered_ids = [0] + sorted(b for b in set(failed_block_ids) if b != 0 and b in self._orig_blocks_by_id)
        retx_blocks = [self._orig_blocks_by_id[b] for b in ordered_ids]
        retx_total_slots = sum(b.num_slots for b in retx_blocks)

        # § A3-6.5.2: abort selective retransmission if > 22 slots or pushes 1-min retx > 22 slots
        if not rate_controller.can_transmit_retransmit(self.channel, retx_total_slots, global_slot):
            self.aborted_due_to_retx_limit = True
            self._awaiting_ack = False
            self.is_complete = True
            self.succeeded = False
            return

        # Trigger Mandatory Quiet Time for completed chain before starting next SI (§ A3-5.3.1)
        if self._chain_tx_slots_used > 0:
            rate_controller.start_quiet_time(
                tx_slots=self._chain_tx_slots_used,
                channel_load_ratio=channel_load_ratio,
                completion_global_slot=global_slot,
            )

        self.retransmissions_done += 1
        self._retransmit_flag = True
        self._active_blocks = retx_blocks
        self._next_idx = 0
        self._scheduled_slots = {}
        self._ack_global_slot = None
        self._awaiting_ack = False
        self._pending_start_ratdma = True
        self._waiting_block0_ratdma = False
        self._chain_tx_slots_used = 0

    def on_ack_received(
        self,
        ack_nack_mask: int,
        *,
        global_slot: int,
        rate_controller: AsmRateController,
        channel_load_ratio: float = 0.0,
    ) -> None:
        """Process received Msg 5 ACK/NACK mask (Table 31 & § A3-6.5.2)."""
        if not self._awaiting_ack or self.is_complete:
            return

        failed = decode_ack_nack_mask(ack_nack_mask)
        if not failed:
            if self._chain_tx_slots_used > 0:
                rate_controller.start_quiet_time(
                    tx_slots=self._chain_tx_slots_used,
                    channel_load_ratio=channel_load_ratio,
                    completion_global_slot=global_slot,
                )
            self._awaiting_ack = False
            self.is_complete = True
            self.succeeded = True
            return

        self._start_selective_retransmission(
            failed, global_slot, rate_controller, channel_load_ratio
        )

    def step_slot(
        self,
        global_slot: int,
        *,
        frame_map: AsmFrameMap,
        rate_controller: AsmRateController,
        external_view: SlotStateView | None = None,
    ) -> MitdmaTxEvent | None:
        """Advance transmitter MITDMA chain state machine by 1 slot."""
        if self.is_complete:
            return None

        # 1) Awaiting Msg 5 ACK at scheduled ACK slot
        if self._awaiting_ack:
            if self._ack_global_slot is not None and global_slot > (self._ack_global_slot + 1):
                # ACK lost / missing: treat all active blocks in last attempt as unacknowledged
                active_ids = [b.block_id for b in self._active_blocks]
                load = frame_map.channel_load_ratio(self.channel, global_slot)
                self._start_selective_retransmission(active_ids, global_slot, rate_controller, load)
            return None

        # 2) Start Block 0 via 1-slot RATDMA once Mandatory Quiet Time & rate cap permit
        if self._pending_start_ratdma:
            if rate_controller.is_in_quiet_time(global_slot):
                return None
            total_chain_slots = sum(b.num_slots for b in self._active_blocks)
            if not self._retransmit_flag:
                if not rate_controller.can_transmit_new(self.channel, total_chain_slots, global_slot):
                    return None
            started = self._ratdma.begin(
                self.channel,
                num_slots=1,
                current_global_slot=global_slot,
                frame_map=frame_map,
                external_view=external_view,
            )
            if not started:
                return None
            self._pending_start_ratdma = False
            self._waiting_block0_ratdma = True

        # 3) Step RATDMA for Block 0
        if self._waiting_block0_ratdma:
            dec = self._ratdma.step_slot(global_slot, frame_map, external_view=external_view)
            if dec is None:
                return None
            if dec.reschedule_required:
                self._waiting_block0_ratdma = False
                self._pending_start_ratdma = True
                return None
            if not dec.transmitted:
                return None
            self._waiting_block0_ratdma = False
            self._next_idx = 0
            self._scheduled_slots = {0: global_slot}
            self._chain_tx_slots_used = 0

        # 4) Emit scheduled MITDMA block if due at global_slot
        due_slot = self._scheduled_slots.get(self._next_idx)
        if due_slot is None or global_slot < due_slot:
            return None

        idx = self._next_idx
        blk = self._active_blocks[idx]
        comm_state = self._plan_lookahead_and_build_comm_state(
            idx, global_slot, frame_map, external_view
        )

        if self._retransmit_flag:
            rate_controller.record_retx_tx(self.channel, blk.num_slots, global_slot)
        else:
            rate_controller.record_new_tx(self.channel, blk.num_slots, global_slot)

        self._chain_tx_slots_used += blk.num_slots
        self._next_idx += 1

        event = MitdmaTxEvent(
            source_id=self.source_id,
            dest_id=self.dest_id,
            session_id=self.session_id,
            channel=self.channel,
            global_slot=global_slot,
            block_id=blk.block_id,
            link_id=blk.link_id,
            num_slots=blk.num_slots,
            payload_bits=blk.payload_bits,
            comm_state=comm_state,
            retransmit_flag=self._retransmit_flag,
            is_ratdma_first_block=(idx == 0),
        )

        # Chain tail handling
        if self._next_idx >= len(self._active_blocks):
            if self.addressed:
                self._awaiting_ack = True
            else:
                load = frame_map.channel_load_ratio(self.channel, global_slot)
                rate_controller.start_quiet_time(
                    tx_slots=self._chain_tx_slots_used,
                    channel_load_ratio=load,
                    completion_global_slot=global_slot + blk.num_slots - 1,
                )
                self.is_complete = True
                self.succeeded = True

        return event


class MitdmaReceiverSession:
    """Receiver-side MITDMA reassembly & Msg 5 (Link ID 5) ACK generator (§ A3-6.4–6.5, Table 31)."""

    def __init__(
        self,
        *,
        rx_node_id: int,
        source_id: int,
        session_id: int,
        channel: ChannelId,
        total_blocks: int | None = None,
    ) -> None:
        self.rx_node_id: int = rx_node_id
        self.source_id: int = source_id
        self.session_id: int = session_id
        self.channel: ChannelId = channel
        self.total_blocks: int | None = total_blocks

        self.received_block_ids: set[int] = set()
        self._pending_ack_slot: int | None = None
        self._last_cqi: int = 0
        self._in_retransmission: bool = False
        self._retx_received_ids: set[int] = set()

    @property
    def is_complete(self) -> bool:
        if self.total_blocks is None:
            return False
        return len(self.received_block_ids) >= self.total_blocks

    def on_block_received(
        self,
        *,
        block_id: int,
        comm_state: MitdmaCommState,
        global_slot: int,
        retransmit_flag: bool = False,
        cqi: int = 0,
    ) -> None:
        """Record a decoded MITDMA block and extract ACK slot from last 3 blocks (§ A3-6.4.1)."""
        self._last_cqi = cqi
        if retransmit_flag and not self._in_retransmission:
            self._in_retransmission = True
            self._retx_received_ids = set()
        if retransmit_flag:
            self._retx_received_ids.add(block_id)

        self.received_block_ids.add(block_id)

        # Infer total chain length from initial transmission's Block ID + TBC - 1
        if not retransmit_flag and comm_state.transmit_block_counter >= 1:
            inferred = block_id + comm_state.transmit_block_counter
            if self.total_blocks is None or inferred > self.total_blocks:
                self.total_blocks = inferred

        # Extract announced ACK slot from last 3 transmissions (TBC 3, 2, or 1)
        tbc = comm_state.transmit_block_counter
        if 1 <= tbc <= ASM_MITDMA_ACK_ANNOUNCE_BLOCKS:
            res = comm_state.resolve_reservations(global_slot)
            if len(res) >= tbc:
                # For TBC=3 -> res[2], TBC=2 -> res[1], TBC=1 -> res[0]
                ack_slot, ack_ns = res[tbc - 1]
                if ack_ns == 1:
                    self._pending_ack_slot = ack_slot

    def step_slot(self, global_slot: int) -> MitdmaAckEvent | None:
        """Emit Msg 5 ACK (Link ID 5, same channel) at the announced ACK return slot."""
        if self._pending_ack_slot is None or global_slot != self._pending_ack_slot:
            return None

        self._pending_ack_slot = None
        expected_n = self.total_blocks if self.total_blocks is not None else (
            max(self.received_block_ids, default=0) + 1
        )
        mask = encode_ack_nack_mask(range(expected_n), self.received_block_ids)
        self._in_retransmission = False
        return MitdmaAckEvent(
            rx_node_id=self.rx_node_id,
            dest_source_id=self.source_id,
            session_id=self.session_id,
            channel=self.channel,
            global_slot=global_slot,
            link_id=ASM_ACK_LINK_ID,
            ack_nack_mask=mask,
            cqi=self._last_cqi,
        )
