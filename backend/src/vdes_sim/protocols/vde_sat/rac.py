"""VDE-SAT Random Access Channel (RAC) and MAC #10 congestion control (M.2092-2 Annex 5).

Normative references:
- ITU-R M.2092-2 § A5-3.5.4 (RAC default Link ID 20 & optional additional Link IDs 21-24)
- ITU-R M.2092-2 § A5-3.10.2 & Table 72 (MAC #10: priority, 15-slot SI, 15-min limit, Field 12 mask)
- ITU-R M.2092-2 § A5-3.10.14-19 & Tables 86-91 (Link ID 20 short msgs & M.2092-2 #37/#38)
- ITU-R M.2092-2 § A5-3.14 (Random access candidate gathering, AIS priority avoidance, max 3 retries)
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

import numpy as np

from vdes_sim.core.constants import LINK_ID_SPECS, VDE_SAT_RAC_15MIN_ACCESS_LIMIT
from vdes_sim.plugins.base import DEFAULT_PLUGIN_REGISTRY, BaseRacBackoffPolicy
from vdes_sim.protocols.vde_sat.slotmap import (
    VDE_SAT_ADDITIONAL_RAC_LINK_IDS,
    VDE_SAT_DEFAULT_MAX_RETRIES,
    VDE_SAT_DEFAULT_RAC_LINK_ID,
    VDE_SAT_DEFAULT_RAC_SI_UNITS,
    VDE_SAT_LINK20_NO_DEST_DATA_BYTES,
    VDE_SAT_LINK20_SHORT_DATA_BYTES,
    VDE_SAT_RAC_SI_STEP_SLOTS,
    VDE_SAT_RAC_WINDOW_SLOTS,
    VdeSatMessageType,
    VdeSatSlotmap,
    net_vde_sat_var_short_payload_bytes,
)

# Short data message types sent on uplink RAC (Tables 86-88, 90-91)
_SHORT_DATA_RAC_TYPES: frozenset[VdeSatMessageType] = frozenset(
    {
        VdeSatMessageType.UL_SHORT_NO_ACK,
        VdeSatMessageType.UL_SHORT_5B_0,
        VdeSatMessageType.UL_SHORT_5B_1,
        VdeSatMessageType.UL_SHORT_5B_2,
        VdeSatMessageType.UL_SHORT_5B_3,
        VdeSatMessageType.UL_SHORT_5B_4,
        VdeSatMessageType.UL_SHORT_ACK,
        VdeSatMessageType.VAR_UL_SHORT_ACK,
        VdeSatMessageType.VAR_UL_SHORT_NO_ACK,
    }
)
_VARIABLE_SHORT_RAC_TYPES: frozenset[VdeSatMessageType] = frozenset(
    {
        VdeSatMessageType.VAR_UL_SHORT_ACK,
        VdeSatMessageType.VAR_UL_SHORT_NO_ACK,
    }
)
_FIVE_BYTE_SHORT_RAC_TYPES: frozenset[VdeSatMessageType] = frozenset(
    {
        VdeSatMessageType.UL_SHORT_5B_0,
        VdeSatMessageType.UL_SHORT_5B_1,
        VdeSatMessageType.UL_SHORT_5B_2,
        VdeSatMessageType.UL_SHORT_5B_3,
        VdeSatMessageType.UL_SHORT_5B_4,
    }
)


class MediaAccessPriority(IntEnum):
    """MAC #10 Field 6 Media Access Priority values (ITU-R M.2092-2 Table 72)."""

    ALL_ALLOWED = 0
    NO_SHORT_DATA = 1
    ONLY_SHORT_DATA = 2
    SYSTEM_BUSY = 255


@dataclass(slots=True)
class MacControlMessage:
    """VDE-SAT Media Access Control Message #10 (ITU-R M.2092-2 Table 72)."""

    satellite_id: int = 1
    primary_network_id: int = 1
    roaming_network_id: int = 0
    media_access_priority: MediaAccessPriority = MediaAccessPriority.ALL_ALLOWED
    random_selection_interval_units: int = VDE_SAT_DEFAULT_RAC_SI_UNITS  # 12 * 15 = 180 slots
    rac_message_access_limit: int = VDE_SAT_RAC_15MIN_ACCESS_LIMIT  # 3 msgs / 15 min
    network_status: int = 0  # 0=Operational, 1=Reduced, 2=Down
    max_arq_retries: int = VDE_SAT_DEFAULT_MAX_RETRIES  # 4 MSB of Field 10
    sbb_version: int = 1
    additional_rac_link_ids_mask: int = 0  # Field 12: bit0=21, bit1=22, bit2=23, bit3=24

    def __post_init__(self) -> None:
        if not (1 <= self.random_selection_interval_units <= 255):
            raise ValueError(
                f"random_selection_interval_units must be in [1, 255], got {self.random_selection_interval_units}"
            )
        if not (0 <= self.rac_message_access_limit <= 255):
            raise ValueError(
                f"rac_message_access_limit must be in [0, 255], got {self.rac_message_access_limit}"
            )
        if not (0 <= self.max_arq_retries <= 15):
            raise ValueError(f"max_arq_retries must be in [0, 15], got {self.max_arq_retries}")

    @property
    def selection_interval_slots(self) -> int:
        """Selection interval in slots (Table 72 Field 7: units * 15)."""
        return self.random_selection_interval_units * VDE_SAT_RAC_SI_STEP_SLOTS

    @property
    def supported_rac_link_ids(self) -> tuple[int, ...]:
        """Return Link ID 20 plus any additional RAC Link IDs enabled by Field 12."""
        lids: list[int] = [VDE_SAT_DEFAULT_RAC_LINK_ID]
        for bit_idx, lid in enumerate(VDE_SAT_ADDITIONAL_RAC_LINK_IDS):
            if (self.additional_rac_link_ids_mask >> bit_idx) & 1:
                lids.append(lid)
        return tuple(lids)

    @property
    def supports_variable_short_messages(self) -> bool:
        """Whether M.2092-2 #37/#38 variable-length RAC short messages are permitted."""
        return (self.additional_rac_link_ids_mask & 0x0F) != 0

    @staticmethod
    def encode_additional_link_ids(link_ids: Iterable[int]) -> int:
        """Encode a collection of Link IDs in (21..24) into Table 72 Field 12 bitmask."""
        mask = 0
        for lid in link_ids:
            if lid not in VDE_SAT_ADDITIONAL_RAC_LINK_IDS:
                raise ValueError(
                    f"Additional RAC Link ID must be in (21, 22, 23, 24), got {lid}"
                )
            mask |= 1 << (lid - 21)
        return mask


@dataclass(slots=True)
class SatRacAccessRequest:
    """Pending ship-side RAC transmission request (#20, #21, #23-28, #33, #36, #37, #38)."""

    msg_type: VdeSatMessageType
    source_node_id: int
    dest_node_id: int = 0
    payload_bytes: int = 1
    created_global_slot: int = 0
    preferred_link_id: int | None = None
    priority: int = 0
    retries_used: int = 0
    rate_limited_counted: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def is_short_data(self) -> bool:
        return self.msg_type in _SHORT_DATA_RAC_TYPES

    @property
    def requires_ack(self) -> bool:
        return self.msg_type in (
            VdeSatMessageType.UL_SHORT_ACK,
            VdeSatMessageType.VAR_UL_SHORT_ACK,
            VdeSatMessageType.RESOURCE_REQUEST,
        )


@dataclass(frozen=True, slots=True)
class ScheduledSatRacTx:
    """Concrete scheduled RAC burst ready for emission on the uplink channel."""

    request: SatRacAccessRequest
    tx_global_slot: int
    link_id: int
    num_slots: int


class SatLoadAdaptiveMacSiPolicy(BaseRacBackoffPolicy):
    """Dynamic MAC #10 RAC selection interval policy quantized to 15-slot steps (Table 72 Field 7)."""

    def __init__(
        self,
        *,
        min_si_slots: int = 90,
        max_si_slots: int = 1080,
        high_collision_threshold: float = 0.25,
        high_load_threshold: float = 0.50,
        low_load_threshold: float = 0.15,
    ) -> None:
        self.min_si_slots = min_si_slots
        self.max_si_slots = max_si_slots
        self.high_collision_threshold = high_collision_threshold
        self.high_load_threshold = high_load_threshold
        self.low_load_threshold = low_load_threshold

    def compute_selection_interval(
        self,
        current_si_slots: int,
        observed_load: float,
        collision_rate: float,
    ) -> int:
        if collision_rate >= self.high_collision_threshold or observed_load >= self.high_load_threshold:
            target = int(round(current_si_slots * 1.5))
        elif observed_load <= self.low_load_threshold and collision_rate < 0.05:
            target = int(round(current_si_slots * 0.75))
        else:
            target = current_si_slots

        clamped = max(self.min_si_slots, min(self.max_si_slots, target))
        # Quantize to 15-slot increments (ITU-R M.2092-2 Table 72 Field 7)
        units = max(1, min(255, int(round(clamped / VDE_SAT_RAC_SI_STEP_SLOTS))))
        return units * VDE_SAT_RAC_SI_STEP_SLOTS


class SatStandardFixedSiPolicy(BaseRacBackoffPolicy):
    """Constant MAC #10 RAC selection interval policy (default 180 slots)."""

    def compute_selection_interval(
        self,
        current_si_slots: int,
        observed_load: float,
        collision_rate: float,
    ) -> int:
        _ = (observed_load, collision_rate)
        units = max(1, min(255, int(round(current_si_slots / VDE_SAT_RAC_SI_STEP_SLOTS))))
        return units * VDE_SAT_RAC_SI_STEP_SLOTS


DEFAULT_PLUGIN_REGISTRY.register(
    "rac_backoff", "sat_load_adaptive_mac_si", SatLoadAdaptiveMacSiPolicy, overwrite=True
)
DEFAULT_PLUGIN_REGISTRY.register(
    "rac_backoff", "sat_fixed_si", SatStandardFixedSiPolicy, overwrite=True
)


class VdeSatRacController:
    """Ship-side VDE-SAT RAC access controller enforcing MAC #10 rules and § A5-3.14 retries."""

    def __init__(
        self,
        node_id: int,
        rng: np.random.Generator,
        *,
        max_retries: int = VDE_SAT_DEFAULT_MAX_RETRIES,
    ) -> None:
        self.node_id = node_id
        self.rng = rng
        self.max_retries = max_retries
        self._access_history: deque[int] = deque()
        self.rate_limited_count: int = 0
        self.priority_blocked_count: int = 0
        self.no_candidate_count: int = 0

    def _prune_window(self, current_global_slot: int) -> None:
        """Evict RAC transmissions older than the 15-minute sliding window (Table 72 Field 8)."""
        cutoff = current_global_slot - VDE_SAT_RAC_WINDOW_SLOTS
        while self._access_history and self._access_history[0] <= cutoff:
            self._access_history.popleft()

    def remaining_quota(self, current_global_slot: int, mac: MacControlMessage) -> int:
        """Return remaining RAC accesses permitted within the current 15-minute window."""
        self._prune_window(current_global_slot)
        return max(0, mac.rac_message_access_limit - len(self._access_history))

    def record_transmission(self, tx_global_slot: int) -> None:
        """Record an actual ship-originated RAC transmission against the 15-minute quota."""
        self._prune_window(tx_global_slot)
        self._access_history.append(tx_global_slot)

    @staticmethod
    def _is_permitted_by_priority(
        req: SatRacAccessRequest, priority: MediaAccessPriority
    ) -> bool:
        if priority == MediaAccessPriority.SYSTEM_BUSY:
            return False
        if priority == MediaAccessPriority.NO_SHORT_DATA and req.is_short_data:
            return False
        if priority == MediaAccessPriority.ONLY_SHORT_DATA and not req.is_short_data:
            # Allow DL short ACK #36 even under ONLY_SHORT_DATA; block #20 resource requests
            return req.msg_type == VdeSatMessageType.DL_SHORT_ACK_RESP
        return True

    @staticmethod
    def select_link_id_for_request(
        req: SatRacAccessRequest, mac: MacControlMessage
    ) -> int | None:
        """Select or validate the Link ID for a RAC request per § A5-3.5.4 & Tables 72, 86-91."""
        if req.msg_type in _VARIABLE_SHORT_RAC_TYPES:
            if not mac.supports_variable_short_messages:
                return None
            supported_extra = tuple(
                lid for lid in mac.supported_rac_link_ids if lid in VDE_SAT_ADDITIONAL_RAC_LINK_IDS
            )
            if req.preferred_link_id is not None:
                if req.preferred_link_id not in supported_extra:
                    return None
                if req.payload_bytes > net_vde_sat_var_short_payload_bytes(req.preferred_link_id):
                    return None
                return req.preferred_link_id
            # Automatically pick the smallest supported Link ID (21 -> 24) that fits payload_bytes
            for lid in supported_extra:
                if req.payload_bytes <= net_vde_sat_var_short_payload_bytes(lid):
                    return lid
            return None

        # Standard RAC messages (#20, #21, #23-28, #33, #36) always use 5-slot Link ID 20
        if req.msg_type in (VdeSatMessageType.UL_SHORT_ACK, VdeSatMessageType.UL_SHORT_NO_ACK):
            if req.payload_bytes > VDE_SAT_LINK20_SHORT_DATA_BYTES:
                return None
        elif req.msg_type in _FIVE_BYTE_SHORT_RAC_TYPES:
            if req.payload_bytes > VDE_SAT_LINK20_NO_DEST_DATA_BYTES:
                return None
        return VDE_SAT_DEFAULT_RAC_LINK_ID

    def schedule_access(
        self,
        req: SatRacAccessRequest,
        *,
        current_global_slot: int,
        slotmap: VdeSatSlotmap,
        mac: MacControlMessage,
        ais_busy_checker: Callable[[int], bool] | None = None,
        count_against_quota: bool = True,
    ) -> ScheduledSatRacTx | None:
        """Select a random candidate RAC burst slot honoring MAC #10, 15-min quota, and AIS priority."""
        if mac.network_status == 2:  # Network down (Table 72 Field 9)
            self.priority_blocked_count += 1
            return None

        if not self._is_permitted_by_priority(req, mac.media_access_priority):
            self.priority_blocked_count += 1
            return None

        # Enforce 15-minute access limit on ship-originated requests (exempt #36 DL ACK)
        enforce_quota = count_against_quota and req.msg_type != VdeSatMessageType.DL_SHORT_ACK_RESP
        if enforce_quota and self.remaining_quota(current_global_slot, mac) <= 0:
            if not req.rate_limited_counted:
                self.rate_limited_count += 1
                req.rate_limited_counted = True
            return None
        req.rate_limited_counted = False

        link_id = self.select_link_id_for_request(req, mac)
        if link_id is None:
            return None

        burst_slots = LINK_ID_SPECS[link_id].burst_slots
        candidates = slotmap.collect_rac_burst_starts(
            from_global_slot=current_global_slot,
            selection_interval_slots=mac.selection_interval_slots,
            burst_slots=burst_slots,
        )

        # AIS always has priority over VDE-SAT transmissions (§ A5-3.14)
        if ais_busy_checker is not None:
            candidates = [
                start_g
                for start_g in candidates
                if not any(ais_busy_checker(s) for s in range(start_g, start_g + burst_slots))
            ]

        if not candidates:
            self.no_candidate_count += 1
            return None

        chosen_idx = int(self.rng.integers(0, len(candidates)))
        chosen_slot = candidates[chosen_idx]
        return ScheduledSatRacTx(
            request=req,
            tx_global_slot=chosen_slot,
            link_id=link_id,
            num_slots=burst_slots,
        )

    def can_retry(self, req: SatRacAccessRequest) -> bool:
        """Return True if request has remaining retries (max 3 retries per § A5-3.14)."""
        return req.retries_used < self.max_retries


__all__ = [
    "MacControlMessage",
    "MediaAccessPriority",
    "SatLoadAdaptiveMacSiPolicy",
    "SatRacAccessRequest",
    "SatStandardFixedSiPolicy",
    "ScheduledSatRacTx",
    "VdeSatRacController",
]
