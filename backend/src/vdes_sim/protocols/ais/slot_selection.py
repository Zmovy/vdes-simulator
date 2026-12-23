"""AIS frame map, slot classification & 120 NM 5-level intentional slot reuse.

Normative references:
- ITU-R M.1371-6 § A2-2.11.1 (25 ms channel switch time -> adjacent slot exclusion)
- ITU-R M.1371-6 § A2-3.1.6 (Slot state definitions: Free, Allocated, Available, Unavailable)
- ITU-R M.1371-6 § A2-3.3.1.2 (Candidate slot set minimum = 4, adjacent-slot prohibition)
- ITU-R M.1371-6 § A2-3.3.4.3.1 (FATDMA Msg 20 + Msg 4 within 120 NM; >120 NM treated as FREE)
- ITU-R M.1371-6 § A2-4.4.1 & Figs. 20–21 (120 NM 5-level intentional slot reuse, 1-frame exclusion)
- ITU-R M.1371-6 § A6-4.3.1.5 (Class B CS marks Msg 20 slots UNAVAILABLE regardless of range)
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from vdes_sim.core.constants import SLOTS_PER_FRAME
from vdes_sim.core.types import ChannelId, GeoPoint, SlotState, SlotStateView
from vdes_sim.phy.geometry import haversine_distance_nm

# Normative slot selection constants (ITU-R M.1371-6)
AIS_REUSE_RADIUS_NM: float = 120.0  # § A2-3.3.4.3.1, § A2-4.4.1
AIS_MIN_CANDIDATE_SLOTS: int = 4  # § A2-3.3.1.2, § A2-4.4.1
AIS_STATION_STALE_FRAMES: int = 3  # Fig. 20 'T': unheard >= 3 min -> FREE


class AisSlotOwnership(str, Enum):
    """Internal frame-map ownership classification for an AIS slot."""

    FREE = "free"
    INTERNAL = "internal"
    EXTERNAL_MOBILE = "external_mobile"
    BASE_STATION = "base_station"
    FATDMA_BASE = "fatdma_base"


@dataclass(slots=True)
class AisSlotEntry:
    """Single slot entry tracked in a station's 2250-slot AIS frame map."""

    ownership: AisSlotOwnership
    owner_id: int
    owner_position: GeoPoint | None
    timeout_frames: int
    last_heard_global_slot: int
    is_base_station: bool = False


@dataclass(frozen=True, slots=True)
class ReuseCandidate:
    """Candidate slot (or contiguous multi-slot block) returned by slot selection."""

    start_slot: int
    rule_level: int  # 0 = Pure Free (both channels), 1..5 = § A2-4.4.1 Rules 1–5
    reused_owner_id: int | None = None
    reused_distance_nm: float = math.inf


def opposite_ais_channel(channel: ChannelId) -> ChannelId:
    """Return the companion terrestrial AIS channel (AIS1 <-> AIS2)."""
    if channel == ChannelId.AIS1:
        return ChannelId.AIS2
    if channel == ChannelId.AIS2:
        return ChannelId.AIS1
    raise ValueError(f"Expected AIS1 or AIS2, got {channel}")


class AisFrameMap:
    """Per-station 2250-slot dual-channel (AIS1 & AIS2) frame map and user directory."""

    def __init__(self) -> None:
        self._slots: dict[ChannelId, list[AisSlotEntry | None]] = {
            ChannelId.AIS1: [None] * SLOTS_PER_FRAME,
            ChannelId.AIS2: [None] * SLOTS_PER_FRAME,
        }
        # Maps intentionally reused owner_id -> expiry global_slot (1 frame = 2250 slots, § A2-4.4.1)
        self._reuse_exclusions: dict[int, int] = {}
        # Known base stations heard via Msg 4: base_id -> (position, last_heard_global_slot)
        self._known_base_stations: dict[int, tuple[GeoPoint, int]] = {}

    def get_entry(self, channel: ChannelId, slot: int) -> AisSlotEntry | None:
        return self._slots[channel][slot % SLOTS_PER_FRAME]

    def mark_internal(
        self,
        channel: ChannelId,
        slot: int,
        timeout_frames: int,
        owner_id: int,
        global_slot: int,
        *,
        num_slots: int = 1,
    ) -> None:
        """Mark one or more consecutive slots as internally allocated by own station."""
        for offset in range(num_slots):
            s = (slot + offset) % SLOTS_PER_FRAME
            self._slots[channel][s] = AisSlotEntry(
                ownership=AisSlotOwnership.INTERNAL,
                owner_id=owner_id,
                owner_position=None,
                timeout_frames=max(0, timeout_frames),
                last_heard_global_slot=global_slot,
                is_base_station=False,
            )

    def release_internal(self, channel: ChannelId, slot: int, *, num_slots: int = 1) -> None:
        """Release internally allocated slot(s) back to FREE."""
        for offset in range(num_slots):
            s = (slot + offset) % SLOTS_PER_FRAME
            entry = self._slots[channel][s]
            if entry is not None and entry.ownership == AisSlotOwnership.INTERNAL:
                self._slots[channel][s] = None

    def mark_external(
        self,
        channel: ChannelId,
        slot: int,
        owner_id: int,
        owner_position: GeoPoint | None,
        timeout_frames: int,
        global_slot: int,
        *,
        is_base_station: bool = False,
        num_slots: int = 1,
    ) -> None:
        """Record an externally allocated slot heard on AIS1 or AIS2."""
        ownership = (
            AisSlotOwnership.BASE_STATION if is_base_station else AisSlotOwnership.EXTERNAL_MOBILE
        )
        for offset in range(num_slots):
            s = (slot + offset) % SLOTS_PER_FRAME
            existing = self._slots[channel][s]
            if existing is not None and existing.ownership == AisSlotOwnership.INTERNAL:
                continue  # Never overwrite own internal allocation
            self._slots[channel][s] = AisSlotEntry(
                ownership=ownership,
                owner_id=owner_id,
                owner_position=owner_position,
                timeout_frames=max(0, timeout_frames),
                last_heard_global_slot=global_slot,
                is_base_station=is_base_station,
            )

    def register_base_station_msg4(
        self,
        base_id: int,
        position: GeoPoint,
        global_slot: int,
    ) -> None:
        """Record reception of Base Station Report (Msg 4) for FATDMA 120 NM validation."""
        self._known_base_stations[base_id] = (position, global_slot)

    def apply_fatdma_msg20(
        self,
        channel: ChannelId,
        base_id: int,
        start_slot: int,
        increment: int,
        block_size: int,
        timeout_frames: int,
        global_slot: int,
        *,
        is_class_b_cs: bool = False,
    ) -> bool:
        """Apply FATDMA Data Link Management Message 20 reservation (§ A2-3.3.4.3.1, § A6-4.3.1.5).

        For Class A / Class B SO: requires prior Msg 4 from the same base_id (otherwise ignored).
        For Class B CS (§ A6-4.3.1.5): reserves slots UNAVAILABLE regardless of range/Msg 4.
        """
        base_pos: GeoPoint | None = None
        if not is_class_b_cs:
            base_record = self._known_base_stations.get(base_id)
            if base_record is None:
                return False
            base_pos = base_record[0]

        if not (1 <= block_size <= 5):
            raise ValueError(f"FATDMA block_size must be in [1, 5], got {block_size}")

        # Expand reserved slots across the 2250-slot frame (Table 15)
        slots_to_reserve: list[int] = []
        if increment <= 0:
            for offset in range(block_size):
                slots_to_reserve.append((start_slot + offset) % SLOTS_PER_FRAME)
        else:
            cur = start_slot % SLOTS_PER_FRAME
            visited_starts: set[int] = set()
            while cur not in visited_starts and cur < SLOTS_PER_FRAME:
                visited_starts.add(cur)
                for offset in range(block_size):
                    slots_to_reserve.append((cur + offset) % SLOTS_PER_FRAME)
                cur += increment

        for s in slots_to_reserve:
            existing = self._slots[channel][s]
            if existing is not None and existing.ownership == AisSlotOwnership.INTERNAL:
                continue
            self._slots[channel][s] = AisSlotEntry(
                ownership=AisSlotOwnership.FATDMA_BASE,
                owner_id=base_id,
                owner_position=base_pos,
                timeout_frames=max(1, timeout_frames),
                last_heard_global_slot=global_slot,
                is_base_station=True,
            )
        return True

    def record_intentional_reuse(self, owner_id: int, global_slot: int) -> None:
        """Exclude a distant station from further intentional reuse for 1 frame (§ A2-4.4.1)."""
        self._reuse_exclusions[owner_id] = global_slot + SLOTS_PER_FRAME

    def is_owner_excluded_from_reuse(self, owner_id: int, global_slot: int) -> bool:
        """Check whether owner_id is still inside its 1-frame post-reuse exclusion period."""
        expiry = self._reuse_exclusions.get(owner_id)
        if expiry is None:
            return False
        if global_slot >= expiry:
            del self._reuse_exclusions[owner_id]
            return False
        return True

    def advance_frame(self, global_slot: int) -> None:
        """Perform end-of-frame housekeeping: decrement external timeouts and prune stale entries."""
        stale_slots = AIS_STATION_STALE_FRAMES * SLOTS_PER_FRAME
        for ch in (ChannelId.AIS1, ChannelId.AIS2):
            arr = self._slots[ch]
            for idx in range(SLOTS_PER_FRAME):
                entry = arr[idx]
                if entry is None or entry.ownership == AisSlotOwnership.INTERNAL:
                    continue
                if entry.timeout_frames <= 0:
                    arr[idx] = None
                    continue
                entry.timeout_frames -= 1
                if (
                    entry.ownership == AisSlotOwnership.EXTERNAL_MOBILE
                    and (global_slot - entry.last_heard_global_slot) >= stale_slots
                ):
                    arr[idx] = None

        expired_owners = [
            oid for oid, exp in self._reuse_exclusions.items() if global_slot >= exp
        ]
        for oid in expired_owners:
            del self._reuse_exclusions[oid]

    def is_internal_slot(self, channel: ChannelId, slot: int) -> bool:
        entry = self._slots[channel][slot % SLOTS_PER_FRAME]
        return entry is not None and entry.ownership == AisSlotOwnership.INTERNAL

    def free_slot_ratio(
        self,
        channel: ChannelId,
        global_slot: int,
        own_position: GeoPoint | None,
    ) -> float:
        """Compute fraction of 2250 slots currently FREE on channel (Table 2 Note 3)."""
        free_count = 0
        for s in range(SLOTS_PER_FRAME):
            state, _, _ = classify_slot(self, channel, s, own_position, global_slot)
            if state == SlotState.FREE:
                free_count += 1
        return free_count / SLOTS_PER_FRAME

    def to_slot_state_view(
        self,
        node_id: int,
        global_slot: int,
        own_position: GeoPoint | None,
    ) -> SlotStateView:
        """Export per-channel slot states as SlotStateView for cross-layer ASM/VDE queries."""
        states_by_ch: dict[ChannelId, dict[int, SlotState]] = {}
        for ch in (ChannelId.AIS1, ChannelId.AIS2):
            ch_map: dict[int, SlotState] = {}
            for s in range(SLOTS_PER_FRAME):
                state, _, _ = classify_slot(self, ch, s, own_position, global_slot)
                if state != SlotState.FREE:
                    ch_map[s] = state
            states_by_ch[ch] = ch_map
        return SlotStateView(node_id=node_id, states_by_channel=states_by_ch)


def classify_slot(
    frame_map: AisFrameMap,
    channel: ChannelId,
    slot: int,
    own_position: GeoPoint | None,
    global_slot: int,
) -> tuple[SlotState, int | None, float]:
    """Classify a slot as FREE, AVAILABLE, UNAVAILABLE, or INTERNAL_TX (M.1371-6 § A2-4.4.1)."""
    entry = frame_map.get_entry(channel, slot)
    if entry is None:
        return SlotState.FREE, None, math.inf

    if entry.ownership == AisSlotOwnership.INTERNAL:
        return SlotState.INTERNAL_TX, entry.owner_id, 0.0

    # Base station / FATDMA reservation handling (§ A2-3.3.4.3.1, § A2-4.4.1, § A6-4.3.1.5)
    if entry.ownership in (AisSlotOwnership.FATDMA_BASE, AisSlotOwnership.BASE_STATION):
        if entry.owner_position is None:
            # Class B CS Msg 20 UNAVAILABLE regardless of range, or base without position
            return SlotState.UNAVAILABLE, entry.owner_id, 0.0
        if own_position is not None:
            dist_nm = haversine_distance_nm(own_position, entry.owner_position)
            if dist_nm > AIS_REUSE_RADIUS_NM:
                return SlotState.FREE, None, math.inf
            return SlotState.UNAVAILABLE, entry.owner_id, dist_nm
        return SlotState.UNAVAILABLE, entry.owner_id, 0.0

    # External mobile station
    stale_slots = AIS_STATION_STALE_FRAMES * SLOTS_PER_FRAME
    if (global_slot - entry.last_heard_global_slot) >= stale_slots:
        return SlotState.FREE, None, math.inf

    # No-position station or own position unknown -> cannot intentionally reuse (§ A2-4.4.1)
    if entry.owner_position is None or own_position is None:
        return SlotState.UNAVAILABLE, entry.owner_id, 0.0

    dist_nm = haversine_distance_nm(own_position, entry.owner_position)
    if dist_nm > AIS_REUSE_RADIUS_NM:
        return SlotState.FREE, None, math.inf

    if frame_map.is_owner_excluded_from_reuse(entry.owner_id, global_slot):
        return SlotState.UNAVAILABLE, entry.owner_id, dist_nm

    return SlotState.AVAILABLE, entry.owner_id, dist_nm


def _block_violates_internal_or_adjacent(
    frame_map: AisFrameMap,
    sel_channel: ChannelId,
    opp_channel: ChannelId,
    start_slot: int,
    num_slots: int,
) -> bool:
    """Check opposite-channel & adjacent-slot hard exclusions (Fig. 20 No. 9, 10, 11)."""
    for offset in range(num_slots):
        s = (start_slot + offset) % SLOTS_PER_FRAME
        if frame_map.is_internal_slot(sel_channel, s):
            return True
        if frame_map.is_internal_slot(opp_channel, s):
            return True
    # Adjacent slots on opposite channel (±1 around block) violate 25 ms switch time (§ A2-2.11.1)
    before_slot = (start_slot - 1) % SLOTS_PER_FRAME
    after_slot = (start_slot + num_slots) % SLOTS_PER_FRAME
    if frame_map.is_internal_slot(opp_channel, before_slot):
        return True
    if frame_map.is_internal_slot(opp_channel, after_slot):
        return True
    return False


def _aggregate_block_state(
    frame_map: AisFrameMap,
    channel: ChannelId,
    start_slot: int,
    num_slots: int,
    own_position: GeoPoint | None,
    global_slot: int,
) -> tuple[SlotState, int | None, float]:
    """Classify a contiguous block of num_slots by its strictest slot state."""
    worst_state = SlotState.FREE
    reused_owner: int | None = None
    min_dist = math.inf

    for offset in range(num_slots):
        s = (start_slot + offset) % SLOTS_PER_FRAME
        state, owner_id, dist_nm = classify_slot(frame_map, channel, s, own_position, global_slot)
        if state in (SlotState.UNAVAILABLE, SlotState.INTERNAL_TX):
            return SlotState.UNAVAILABLE, owner_id, 0.0
        if state == SlotState.AVAILABLE:
            worst_state = SlotState.AVAILABLE
            if dist_nm < min_dist:
                min_dist = dist_nm
                reused_owner = owner_id

    return worst_state, reused_owner, min_dist


def select_candidate_slots(
    frame_map: AisFrameMap,
    channel: ChannelId,
    si_slots: Sequence[int],
    own_position: GeoPoint | None,
    global_slot: int,
    *,
    num_slots: int = 1,
    min_candidates: int = AIS_MIN_CANDIDATE_SLOTS,
) -> list[ReuseCandidate]:
    """Select candidate slots within SI applying 120 NM 5-level reuse (ITU-R M.1371-6 § A2-4.4.1).

    Priority order:
      - Rule 0: FREE on selection channel and FREE on opposite channel.
      - Rule 1: FREE on selection channel and AVAILABLE on opposite channel.
      - Rule 2: AVAILABLE on selection channel and FREE on opposite channel.
      - Rule 3: AVAILABLE on both channels.
      - Rule 4: FREE on selection channel and UNAVAILABLE on opposite channel.
      - Rule 5: AVAILABLE on selection channel and UNAVAILABLE on opposite channel.

    Within each reuse rule involving AVAILABLE slots, the most distant mobile station(s)
    within 120 NM are prioritized first. Candidate set stops expanding once it reaches
    min_candidates (default 4).
    """
    opp_channel = opposite_ais_channel(channel)
    buckets: dict[int, list[tuple[int, ReuseCandidate]]] = {r: [] for r in range(6)}

    for order_idx, raw_slot in enumerate(si_slots):
        s = raw_slot % SLOTS_PER_FRAME
        if _block_violates_internal_or_adjacent(frame_map, channel, opp_channel, s, num_slots):
            continue

        sel_state, sel_owner, sel_dist = _aggregate_block_state(
            frame_map, channel, s, num_slots, own_position, global_slot
        )
        if sel_state == SlotState.UNAVAILABLE:
            continue

        opp_state, opp_owner, opp_dist = _aggregate_block_state(
            frame_map, opp_channel, s, num_slots, own_position, global_slot
        )

        if sel_state == SlotState.FREE and opp_state == SlotState.FREE:
            buckets[0].append((order_idx, ReuseCandidate(s, 0, None, math.inf)))
        elif sel_state == SlotState.FREE and opp_state == SlotState.AVAILABLE:
            buckets[1].append((order_idx, ReuseCandidate(s, 1, opp_owner, opp_dist)))
        elif sel_state == SlotState.AVAILABLE and opp_state == SlotState.FREE:
            buckets[2].append((order_idx, ReuseCandidate(s, 2, sel_owner, sel_dist)))
        elif sel_state == SlotState.AVAILABLE and opp_state == SlotState.AVAILABLE:
            # Prefer farthest station on selection channel; secondary distance on opposite channel
            eff_dist = min(sel_dist, opp_dist) if sel_dist == opp_dist else sel_dist
            buckets[3].append((order_idx, ReuseCandidate(s, 3, sel_owner, eff_dist)))
        elif sel_state == SlotState.FREE and opp_state == SlotState.UNAVAILABLE:
            buckets[4].append((order_idx, ReuseCandidate(s, 4, None, math.inf)))
        elif sel_state == SlotState.AVAILABLE and opp_state == SlotState.UNAVAILABLE:
            buckets[5].append((order_idx, ReuseCandidate(s, 5, sel_owner, sel_dist)))

    # Pure Free slots (Rule 0) always come first without reuse
    pure_free = [cand for _, cand in buckets[0]]
    if len(pure_free) >= min_candidates:
        return pure_free

    # Intentional slot reuse only permitted when own position is available (§ A2-4.4.1)
    result: list[ReuseCandidate] = list(pure_free)
    if own_position is None:
        # Even without own position, Rule 4 (FREE on sel, UNAVAILABLE on opp) does not reuse sel
        for _, cand in buckets[4]:
            result.append(cand)
            if len(result) >= min_candidates:
                break
        return result

    for rule in (1, 2, 3, 4, 5):
        if len(result) >= min_candidates:
            break
        entries = buckets[rule]
        if not entries:
            continue
        # Most distant station first, breaking ties by slot order in SI
        entries.sort(key=lambda item: (-item[1].reused_distance_nm, item[0]))
        for _, cand in entries:
            result.append(cand)
            if len(result) >= min_candidates:
                break

    return result
