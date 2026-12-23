"""VDE-TER ACM rate adaptation, re-fragmentation, and pluggable scheduler/backoff policies.

Normative references:
- ITU-R M.2092-2 Table 8 & Table 34 (VDE-TER Link IDs 11-19: 25/50/100 kHz tiers & Es/N0 thresholds)
- ITU-R M.2092-2 § A2-1.2.8 (CQI <-> SINR mapping, 0.25 dB resolution over [-10.0, +53.75] dB)
- ITU-R M.2092-2 § A4-4.7 & Table 38 Field 10 (Same-bandwidth ACM, ACK-mask==0 gate, re-fragmentation)
- ITU-R M.2092-2 Table 36 Field 5 (MAC #0 random access selection interval in hexslots)
- DESIGN.md § 4 (Pluggable BaseAcmPolicy, BaseResourceScheduler, BaseRacBackoffPolicy ABCs)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from vdes_sim.core.constants import (
    LINK_ID_SPECS,
    VDE_TER_FRAG_HEADER_BYTES,
    VDE_TER_HEXSLOT_SLOTS,
)
from vdes_sim.phy.link_budget import cqi_to_sinr_db
from vdes_sim.plugins.base import (
    DEFAULT_PLUGIN_REGISTRY,
    BaseAcmPolicy,
    BaseRacBackoffPolicy,
    BaseResourceScheduler,
)
from vdes_sim.protocols.vde_ter.slotmap import (
    VDE_TER_CRC_BYTES,
    VDE_TER_MSG_92_OVERHEAD_BYTES,
    VDE_TER_MSG_93_OVERHEAD_BYTES,
)

# Normative VDE-TER bandwidth tiers (ITU-R M.2092-2 Table 8 & § A4-4.7)
# Physical channel bandwidth is fixed in a service area; ACM only switches within the same tier.
VDE_TER_BANDWIDTH_TIERS: dict[int, tuple[int, int, int]] = {
    25: (11, 12, 13),
    50: (14, 15, 16),
    100: (17, 18, 19),
}


class AcmOrEdnCommand(IntEnum):
    """VDE-TER Message #13 Field 10 ACM / End Delivery Notification values (Table 38)."""

    MAINTAIN = 0
    INCREMENT_LINK_ID = 1
    DECREASE_LINK_ID = 2
    END_DELIVERY_NOTIFICATION = 3


def get_allowed_link_ids_for_bandwidth(bandwidth_khz: int) -> tuple[int, int, int]:
    """Return the ascending (robust -> high-rate) Link IDs for a VDE-TER bandwidth tier."""
    if bandwidth_khz not in VDE_TER_BANDWIDTH_TIERS:
        raise ValueError(
            f"Unsupported VDE-TER bandwidth {bandwidth_khz} kHz; expected one of (25, 50, 100)"
        )
    return VDE_TER_BANDWIDTH_TIERS[bandwidth_khz]


def get_bandwidth_tier_for_link_id(link_id: int) -> int:
    """Return the bandwidth tier (25, 50, or 100 kHz) that owns a VDE-TER Link ID (11..19)."""
    for bw, lids in VDE_TER_BANDWIDTH_TIERS.items():
        if link_id in lids:
            return bw
    raise ValueError(f"Invalid VDE-TER Link ID {link_id}; expected 11..19 (M.2092-2 Table 8)")


def net_fragment_payload_bytes(link_id: int) -> int:
    """Return maximum net data bytes carried in a single VDE-TER fragment (#74/#75/#76)."""
    get_bandwidth_tier_for_link_id(link_id)
    spec = LINK_ID_SPECS[link_id]
    return spec.fec_output_bytes - VDE_TER_CRC_BYTES - VDE_TER_FRAG_HEADER_BYTES


def net_short_msg_payload_bytes(link_id: int, *, with_ack: bool = True) -> int:
    """Return maximum net application bytes carried in a VDE-TER short message (#92 or #93)."""
    get_bandwidth_tier_for_link_id(link_id)
    spec = LINK_ID_SPECS[link_id]
    overhead = VDE_TER_MSG_92_OVERHEAD_BYTES if with_ack else VDE_TER_MSG_93_OVERHEAD_BYTES
    return spec.fec_output_bytes - overhead


@dataclass(frozen=True, slots=True)
class DataFragmentChunk:
    """Byte-range slice produced by (re-)fragmentation for a given VDE-TER Link ID (§ A4-4.7)."""

    frag_num: int  # 0..255 (wraps mod 256 per Tables 49-51)
    link_id: int
    byte_start: int
    byte_end: int

    @property
    def num_bytes(self) -> int:
        return self.byte_end - self.byte_start


def refragment_remaining_bytes(
    total_bytes: int,
    acked_bytes: int,
    new_link_id: int,
    *,
    start_frag_num: int = 0,
) -> list[DataFragmentChunk]:
    """Re-fragment unacknowledged payload starting from first unacknowledged byte (§ A4-4.7)."""
    if total_bytes < 0 or acked_bytes < 0 or acked_bytes > total_bytes:
        raise ValueError(f"Invalid byte bounds: acked_bytes={acked_bytes}, total_bytes={total_bytes}")
    chunk_size = net_fragment_payload_bytes(new_link_id)
    chunks: list[DataFragmentChunk] = []
    offset = acked_bytes
    seq = start_frag_num % 256
    while offset < total_bytes:
        end = min(total_bytes, offset + chunk_size)
        chunks.append(
            DataFragmentChunk(
                frag_num=seq,
                link_id=new_link_id,
                byte_start=offset,
                byte_end=end,
            )
        )
        offset = end
        seq = (seq + 1) % 256
    return chunks


class ThresholdHysteresisAcm(BaseAcmPolicy):
    """CQI threshold-with-hysteresis ACM policy operating strictly within one bandwidth tier.

    Enforces M.2092-2 § A4-4.7 & Table 38 Field 10:
    - Link ID changes are only permitted when all_acked is True (ACK/NACK mask == 0).
    - Steps by at most +/-1 Link ID per TDMA frame inside allowed_link_ids.
    - Uses Table 8 AWGN Es/N0 thresholds with separate upgrade & downgrade hysteresis margins.
    """

    def __init__(
        self,
        *,
        upgrade_margin_db: float = 2.0,
        downgrade_margin_db: float = 0.5,
    ) -> None:
        self.upgrade_margin_db = upgrade_margin_db
        self.downgrade_margin_db = downgrade_margin_db

    def select_link_id(
        self,
        current_link_id: int,
        cqi: int,
        allowed_link_ids: tuple[int, ...],
        all_acked: bool = True,
    ) -> int:
        if current_link_id not in allowed_link_ids:
            raise ValueError(
                f"current_link_id {current_link_id} not in allowed_link_ids {allowed_link_ids}"
            )
        if not all_acked or len(allowed_link_ids) <= 1:
            return current_link_id

        sinr_db = cqi_to_sinr_db(cqi)
        idx = allowed_link_ids.index(current_link_id)
        cur_th = LINK_ID_SPECS[current_link_id].es_n0_awgn_db
        assert cur_th is not None

        if idx > 0 and sinr_db < cur_th + self.downgrade_margin_db:
            return allowed_link_ids[idx - 1]

        if idx < len(allowed_link_ids) - 1:
            next_lid = allowed_link_ids[idx + 1]
            next_th = LINK_ID_SPECS[next_lid].es_n0_awgn_db
            assert next_th is not None
            if sinr_db >= next_th + self.upgrade_margin_db:
                return next_lid

        return current_link_id


class FixedLinkIdAcm(BaseAcmPolicy):
    """Fixed-MCS ACM policy that always maintains the current Link ID."""

    def select_link_id(
        self,
        current_link_id: int,
        cqi: int,
        allowed_link_ids: tuple[int, ...],
        all_acked: bool = True,
    ) -> int:
        _ = (cqi, allowed_link_ids, all_acked)
        return current_link_id


def compute_acm_command(
    current_link_id: int,
    next_link_id: int,
    allowed_link_ids: tuple[int, ...],
) -> AcmOrEdnCommand:
    """Translate (current_link_id, next_link_id) into Table 38 Field 10 ACM command."""
    if next_link_id == current_link_id:
        return AcmOrEdnCommand.MAINTAIN
    cur_idx = allowed_link_ids.index(current_link_id)
    nxt_idx = allowed_link_ids.index(next_link_id)
    if nxt_idx > cur_idx:
        return AcmOrEdnCommand.INCREMENT_LINK_ID
    return AcmOrEdnCommand.DECREASE_LINK_ID


class FifoScheduler(BaseResourceScheduler):
    """First-In First-Out LC resource scheduler (ordered by created_slot)."""

    def select_requests(
        self,
        pending_requests: list[dict[str, Any]],
        available_channels: int,
    ) -> list[dict[str, Any]]:
        if available_channels <= 0 or not pending_requests:
            return []
        ordered = sorted(pending_requests, key=lambda r: int(r.get("created_slot", 0)))
        return ordered[:available_channels]


class ShortestJobFirstScheduler(BaseResourceScheduler):
    """Shortest-Job-First LC resource scheduler (minimizing average session completion latency)."""

    def select_requests(
        self,
        pending_requests: list[dict[str, Any]],
        available_channels: int,
    ) -> list[dict[str, Any]]:
        if available_channels <= 0 or not pending_requests:
            return []
        ordered = sorted(
            pending_requests,
            key=lambda r: (int(r.get("payload_bytes", 0)), int(r.get("created_slot", 0))),
        )
        return ordered[:available_channels]


class PriorityWeightedScheduler(BaseResourceScheduler):
    """Priority-first LC resource scheduler (lower numeric priority served first, FIFO tie-break)."""

    def select_requests(
        self,
        pending_requests: list[dict[str, Any]],
        available_channels: int,
    ) -> list[dict[str, Any]]:
        if available_channels <= 0 or not pending_requests:
            return []
        ordered = sorted(
            pending_requests,
            key=lambda r: (int(r.get("priority", 0)), int(r.get("created_slot", 0))),
        )
        return ordered[:available_channels]


class StandardFixedSiPolicy(BaseRacBackoffPolicy):
    """Constant RAC selection interval policy (default SI = 235 slots per § A4-4.21.1)."""

    def compute_selection_interval(
        self,
        current_si_slots: int,
        observed_load: float,
        collision_rate: float,
    ) -> int:
        _ = (observed_load, collision_rate)
        return current_si_slots


class LoadAdaptiveMacSiPolicy(BaseRacBackoffPolicy):
    """Dynamic MAC #0 RAC selection interval policy quantized to hexslots (Table 36 Field 5)."""

    def __init__(
        self,
        *,
        min_si_slots: int = 90,
        max_si_slots: int = 600,
        high_collision_threshold: float = 0.25,
        low_load_threshold: float = 0.15,
    ) -> None:
        self.min_si_slots = min_si_slots
        self.max_si_slots = max_si_slots
        self.high_collision_threshold = high_collision_threshold
        self.low_load_threshold = low_load_threshold

    def compute_selection_interval(
        self,
        current_si_slots: int,
        observed_load: float,
        collision_rate: float,
    ) -> int:
        if collision_rate >= self.high_collision_threshold or observed_load >= 0.5:
            target = int(round(current_si_slots * 1.5))
        elif observed_load <= self.low_load_threshold and collision_rate < 0.05:
            target = int(round(current_si_slots * 0.75))
        else:
            target = current_si_slots

        clamped = max(self.min_si_slots, min(self.max_si_slots, target))
        # Quantize to integer hexslots (6-slot increments per M.2092-2 Table 36 Field 5)
        hexslots = max(1, int(round(clamped / VDE_TER_HEXSLOT_SLOTS)))
        return hexslots * VDE_TER_HEXSLOT_SLOTS


# Register built-in VDE-TER plugins in DEFAULT_PLUGIN_REGISTRY (DESIGN.md § 4)
DEFAULT_PLUGIN_REGISTRY.register("acm", "threshold_hysteresis", ThresholdHysteresisAcm, overwrite=True)
DEFAULT_PLUGIN_REGISTRY.register("acm", "fixed_link_id", FixedLinkIdAcm, overwrite=True)
DEFAULT_PLUGIN_REGISTRY.register("scheduler", "fifo", FifoScheduler, overwrite=True)
DEFAULT_PLUGIN_REGISTRY.register("scheduler", "sjf", ShortestJobFirstScheduler, overwrite=True)
DEFAULT_PLUGIN_REGISTRY.register(
    "scheduler", "priority_weighted", PriorityWeightedScheduler, overwrite=True
)
DEFAULT_PLUGIN_REGISTRY.register(
    "rac_backoff", "standard_fixed_si", StandardFixedSiPolicy, overwrite=True
)
DEFAULT_PLUGIN_REGISTRY.register(
    "rac_backoff", "load_adaptive_mac_si", LoadAdaptiveMacSiPolicy, overwrite=True
)
