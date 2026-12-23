"""Shared UTC-synchronized 2250-slot simulation clock (M.1371-6 § A2-3.1.2, M.2092-2 § A2-1.2.2)."""

from __future__ import annotations

from dataclasses import dataclass

from vdes_sim.core.constants import SLOT_DURATION_MS, SLOT_DURATION_S, SLOTS_PER_FRAME


@dataclass(frozen=True, slots=True)
class SlotRef:
    """Immutable reference to a specific UTC-aligned TDMA slot."""

    frame: int
    slot: int
    global_slot: int

    def __post_init__(self) -> None:
        if self.frame < 0:
            raise ValueError(f"frame must be >= 0, got {self.frame}")
        if not (0 <= self.slot < SLOTS_PER_FRAME):
            raise ValueError(f"slot must be in [0, {SLOTS_PER_FRAME - 1}], got {self.slot}")
        expected = self.frame * SLOTS_PER_FRAME + self.slot
        if self.global_slot != expected:
            raise ValueError(
                f"global_slot ({self.global_slot}) inconsistent with frame*2250+slot ({expected})"
            )

    @property
    def time_s(self) -> float:
        """Start time of this slot in seconds since UTC epoch of frame 0."""
        return self.global_slot * SLOT_DURATION_S

    @property
    def time_ms(self) -> float:
        """Start time of this slot in milliseconds since UTC epoch of frame 0."""
        return self.global_slot * SLOT_DURATION_MS

    @classmethod
    def from_global_slot(cls, global_slot: int) -> SlotRef:
        if global_slot < 0:
            raise ValueError(f"global_slot must be >= 0, got {global_slot}")
        frame, slot = divmod(global_slot, SLOTS_PER_FRAME)
        return cls(frame=frame, slot=slot, global_slot=global_slot)

    @classmethod
    def from_frame_slot(cls, frame: int, slot: int) -> SlotRef:
        return cls(frame=frame, slot=slot, global_slot=frame * SLOTS_PER_FRAME + slot)

    def advance(self, delta_slots: int) -> SlotRef:
        """Return a new SlotRef offset by delta_slots."""
        return SlotRef.from_global_slot(self.global_slot + delta_slots)


class SimClock:
    """Deterministic UTC-aligned slot-stepped simulation clock."""

    def __init__(self, start_global_slot: int = 0) -> None:
        if start_global_slot < 0:
            raise ValueError(f"start_global_slot must be >= 0, got {start_global_slot}")
        self._global_slot: int = start_global_slot

    def now(self) -> SlotRef:
        """Return the current SlotRef."""
        return SlotRef.from_global_slot(self._global_slot)

    def tick(self) -> SlotRef:
        """Advance clock by 1 slot (26.6667 ms) and return the new SlotRef."""
        self._global_slot += 1
        return self.now()

    def advance(self, slots: int = 1) -> SlotRef:
        """Advance clock by a non-negative integer number of slots."""
        if slots < 0:
            raise ValueError(f"slots must be >= 0, got {slots}")
        self._global_slot += slots
        return self.now()

    def reset(self, start_global_slot: int = 0) -> None:
        """Reset clock to a specified global slot."""
        if start_global_slot < 0:
            raise ValueError(f"start_global_slot must be >= 0, got {start_global_slot}")
        self._global_slot = start_global_slot

    @property
    def global_slot(self) -> int:
        return self._global_slot

    @property
    def is_frame_start(self) -> bool:
        return (self._global_slot % SLOTS_PER_FRAME) == 0

    @property
    def is_frame_end(self) -> bool:
        return (self._global_slot % SLOTS_PER_FRAME) == (SLOTS_PER_FRAME - 1)

    @property
    def elapsed_s(self) -> float:
        return self._global_slot * SLOT_DURATION_S

    @staticmethod
    def slots_from_seconds(seconds: float) -> int:
        """Convert duration in seconds to nearest integer slot count."""
        return round(seconds / SLOT_DURATION_S)

    @staticmethod
    def seconds_from_slots(slots: int) -> float:
        """Convert integer slot count to duration in seconds."""
        return slots * SLOT_DURATION_S
