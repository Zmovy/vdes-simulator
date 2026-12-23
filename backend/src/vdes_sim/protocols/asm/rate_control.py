"""ASM per-channel 50+22 slots/min rate limiting & Mandatory Quiet Time (ITU-R M.2092-2 § A3-5.3).

Normative references:
- ITU-R M.2092-2 § A3-5.3: Max 50 new slots/min per channel (2.2% duty cycle) + up to 22 slots/min
  reserved for addressed data retransmission; max 3 retransmission attempts of the same data.
- ITU-R M.2092-2 § A3-5.3.1, Table 21: Mandatory Quiet Time = tx_slots * Multiplier [seconds],
  where Multiplier = 1 (<10% load), 2 (10%-30% load), 3 (>30% load).
- ITU-R M.2092-2 § A3-6.5.2: Selective retransmission aborted if total retx slots > 22 or if adding
  them exceeds 22 retx slots within 1 minute.
"""

from __future__ import annotations

import math
from collections import deque

from vdes_sim.core.constants import (
    ASM_MAX_NEW_SLOTS_PER_MIN,
    ASM_MAX_RETX_SLOTS_PER_MIN,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
)
from vdes_sim.core.types import ChannelId
from vdes_sim.protocols.asm.slot_selection import ASM_CHANNELS

# Normative ASM congestion prevention constants (ITU-R M.2092-2 § A3-5.3, Table 21)
ASM_MAX_RETRANSMISSIONS: int = 3  # § A3-5.3, § A3-6.3.1
ASM_QUIET_LOAD_LOW_THRESHOLD: float = 0.10  # Table 21: < 10% -> 1x
ASM_QUIET_LOAD_HIGH_THRESHOLD: float = 0.30  # Table 21: 10%-30% -> 2x; > 30% -> 3x


def quiet_time_multiplier(channel_load_ratio: float) -> int:
    """Return Table 21 Mandatory Quiet Time multiplier (1, 2, or 3) for channel load in [0, 1]."""
    if channel_load_ratio < 0.0:
        raise ValueError(f"channel_load_ratio must be >= 0, got {channel_load_ratio}")
    if channel_load_ratio < ASM_QUIET_LOAD_LOW_THRESHOLD:
        return 1
    if channel_load_ratio <= ASM_QUIET_LOAD_HIGH_THRESHOLD:
        return 2
    return 3


def compute_mandatory_quiet_time_s(tx_slots: int, channel_load_ratio: float) -> float:
    """Compute Mandatory Quiet Time in seconds (ITU-R M.2092-2 Table 21).

    Quiet Time [seconds] = Transmission slots * Multiplier.
    """
    if tx_slots < 0:
        raise ValueError(f"tx_slots must be >= 0, got {tx_slots}")
    return float(tx_slots * quiet_time_multiplier(channel_load_ratio))


def compute_mandatory_quiet_time_slots(tx_slots: int, channel_load_ratio: float) -> int:
    """Convert Table 21 Mandatory Quiet Time to integer slots (ceiling guarantees full duration)."""
    quiet_s = compute_mandatory_quiet_time_s(tx_slots, channel_load_ratio)
    if quiet_s <= 0.0:
        return 0
    return int(math.ceil(quiet_s / SLOT_DURATION_S))


class AsmRateController:
    """Per-station ASM congestion control: 50+22 slots/min per channel & Mandatory Quiet Time."""

    def __init__(self) -> None:
        # Rolling 1-minute (2250-slot) transmission logs per ASM channel: (global_slot, num_slots)
        self._new_tx_log: dict[ChannelId, deque[tuple[int, int]]] = {
            ch: deque() for ch in ASM_CHANNELS
        }
        self._retx_tx_log: dict[ChannelId, deque[tuple[int, int]]] = {
            ch: deque() for ch in ASM_CHANNELS
        }
        # Station-level Mandatory Quiet Time (§ A3-5.3.1)
        self._quiet_until_global_slot: int = 0
        self.last_quiet_duration_s: float = 0.0
        self.last_quiet_multiplier: int = 1
        self.quiet_trigger_count: int = 0
        self.new_rate_limit_blocks: int = 0
        self.retx_rate_limit_blocks: int = 0

    def _prune(self, log: deque[tuple[int, int]], current_global_slot: int) -> None:
        cutoff = current_global_slot - SLOTS_PER_FRAME + 1
        while log and log[0][0] < cutoff:
            log.popleft()

    def new_slots_used_last_minute(self, channel: ChannelId, global_slot: int) -> int:
        """Return total new-transmission slots used on channel over the past 2250 slots."""
        log = self._new_tx_log[channel]
        self._prune(log, global_slot)
        return sum(slots for _, slots in log)

    def retx_slots_used_last_minute(self, channel: ChannelId, global_slot: int) -> int:
        """Return total retransmission slots used on channel over the past 2250 slots."""
        log = self._retx_tx_log[channel]
        self._prune(log, global_slot)
        return sum(slots for _, slots in log)

    def can_transmit_new(self, channel: ChannelId, num_slots: int, global_slot: int) -> bool:
        """Check whether num_slots new TX fits within the 50 slots/min channel cap (§ A3-5.3)."""
        if num_slots <= 0:
            return False
        used = self.new_slots_used_last_minute(channel, global_slot)
        if used + num_slots > ASM_MAX_NEW_SLOTS_PER_MIN:
            self.new_rate_limit_blocks += 1
            return False
        return True

    def can_transmit_retransmit(
        self, channel: ChannelId, num_slots: int, global_slot: int
    ) -> bool:
        """Check whether num_slots retransmission fits within 22 slots/min cap (§ A3-5.3, § A3-6.5.2)."""
        if num_slots <= 0 or num_slots > ASM_MAX_RETX_SLOTS_PER_MIN:
            self.retx_rate_limit_blocks += 1
            return False
        used = self.retx_slots_used_last_minute(channel, global_slot)
        if used + num_slots > ASM_MAX_RETX_SLOTS_PER_MIN:
            self.retx_rate_limit_blocks += 1
            return False
        return True

    def record_new_tx(self, channel: ChannelId, num_slots: int, global_slot: int) -> None:
        """Record a new transmission of num_slots on channel at global_slot."""
        if num_slots <= 0:
            return
        log = self._new_tx_log[channel]
        self._prune(log, global_slot)
        log.append((global_slot, num_slots))

    def record_retx_tx(self, channel: ChannelId, num_slots: int, global_slot: int) -> None:
        """Record a retransmission of num_slots on channel at global_slot."""
        if num_slots <= 0:
            return
        log = self._retx_tx_log[channel]
        self._prune(log, global_slot)
        log.append((global_slot, num_slots))

    def start_quiet_time(
        self,
        *,
        tx_slots: int,
        channel_load_ratio: float,
        completion_global_slot: int,
    ) -> float:
        """Start Mandatory Quiet Time after a singular TX or completed MITDMA chain (§ A3-5.3.1)."""
        mult = quiet_time_multiplier(channel_load_ratio)
        quiet_s = float(tx_slots * mult)
        quiet_slots = compute_mandatory_quiet_time_slots(tx_slots, channel_load_ratio)
        self.last_quiet_multiplier = mult
        self.last_quiet_duration_s = quiet_s
        self.quiet_trigger_count += 1
        self._quiet_until_global_slot = max(
            self._quiet_until_global_slot, completion_global_slot + quiet_slots
        )
        return quiet_s

    @property
    def quiet_until_global_slot(self) -> int:
        return self._quiet_until_global_slot

    def is_in_quiet_time(self, global_slot: int) -> bool:
        """Return True while the station is inside its Mandatory Quiet Time window."""
        return global_slot < self._quiet_until_global_slot
