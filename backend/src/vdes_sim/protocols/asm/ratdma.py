"""ASM p-persistent RATDMA channel access controller (ITU-R M.2092-2 § A3-4.5.7.4, Table 19, Fig. 17).

Normative parameters (Table 19):
- Selection Interval (SI) = 235 slots (~6.3 s)
- Minimum initial candidate slots (RTCSC) = 8
- Start probability RTPS = min(12, 100 / RTCSC) %
- Probability increment RTPI = (100 - RTP2) / RTCSC %
- Dynamic complement invariant: whenever RTCSC + RTA < 8 (e.g., due to external allocation
  removing a candidate slot), complement candidate set with a new slot in [current_slot, RTES].
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from vdes_sim.core.constants import ASM_SELECTION_INTERVAL_SLOTS, SLOTS_PER_FRAME
from vdes_sim.core.types import ChannelId, SlotStateView
from vdes_sim.protocols.asm.slot_selection import (
    ASM_MIN_CANDIDATE_SLOTS,
    AsmFrameMap,
    classify_asm_slot_rule,
    select_asm_candidate_slots,
)

# Normative RATDMA parameters (ITU-R M.2092-2 Table 19)
ASM_RATDMA_MAX_START_PROB_PCT: float = 12.0  # Table 19 Note 2: max RTPS = 12 (100 / 8)


@dataclass(frozen=True, slots=True)
class AsmRatdmaDecision:
    """Result emitted when an ASM RATDMA candidate slot is evaluated or the SI expires."""

    transmitted: bool
    global_slot: int
    channel: ChannelId
    num_slots: int
    rtp1: float = 0.0
    rtp2: float = 0.0
    rta: int = 0
    rtcsc: int = 0
    reschedule_required: bool = False


class AsmRatdmaController:
    """Single-transaction p-persistent ASM RATDMA state machine (Table 19 & Fig. 17)."""

    def __init__(self, node_id: int, *, rng: Any | None = None) -> None:
        self.node_id: int = node_id
        self.rng: Any = rng if rng is not None else np.random.default_rng(node_id + 3001)

        self._active: bool = False
        self._channel: ChannelId = ChannelId.ASM1
        self._num_slots: int = 1
        self._candidate_globals: list[int] = []
        self._attempted_globals: set[int] = set()
        self._rtes_global: int = 0
        self._rta: int = 0
        self._rtp2: float = 0.0

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def channel(self) -> ChannelId:
        return self._channel

    @property
    def num_slots(self) -> int:
        return self._num_slots

    @property
    def candidate_globals(self) -> list[int]:
        return list(self._candidate_globals)

    @property
    def rtcsc(self) -> int:
        """LME.RTCSC: remaining candidate slot count."""
        return len(self._candidate_globals)

    @property
    def rta(self) -> int:
        """LME.RTA: number of inhibited transmission attempts so far."""
        return self._rta

    @property
    def rtes_global(self) -> int:
        """LME.RTES: last global slot of the initial 235-slot selection interval."""
        return self._rtes_global

    @property
    def current_prob_pct(self) -> float:
        """LME.RTP2: current transmission probability in [0, 100]."""
        return self._rtp2

    def reset(self) -> None:
        """Abort any active RATDMA slot selection."""
        self._active = False
        self._candidate_globals.clear()
        self._attempted_globals.clear()
        self._rta = 0
        self._rtp2 = 0.0

    def begin(
        self,
        channel: ChannelId,
        *,
        num_slots: int,
        current_global_slot: int,
        frame_map: AsmFrameMap,
        external_view: SlotStateView | None = None,
        si_slots_len: int = ASM_SELECTION_INTERVAL_SLOTS,
    ) -> bool:
        """Initiate a new p-persistent RATDMA search across SI = 235 slots.

        Returns True if >= 8 candidate slots were found, False if transmission must be rescheduled.
        """
        si_globals = list(range(current_global_slot, current_global_slot + si_slots_len))
        si_mod = [g % SLOTS_PER_FRAME for g in si_globals]
        selection = select_asm_candidate_slots(
            frame_map,
            channel,
            si_mod,
            global_slot=current_global_slot,
            external_view=external_view,
            num_slots=num_slots,
            min_candidates=ASM_MIN_CANDIDATE_SLOTS,
        )
        if not selection.sufficient:
            self._active = False
            return False

        mod_to_global = {g % SLOTS_PER_FRAME: g for g in si_globals}
        cand_globals = sorted(
            mod_to_global[c.start_slot]
            for c in selection.candidates
            if c.start_slot in mod_to_global
        )
        if len(cand_globals) < ASM_MIN_CANDIDATE_SLOTS:
            self._active = False
            return False

        self._active = True
        self._channel = channel
        self._num_slots = num_slots
        self._candidate_globals = cand_globals
        self._attempted_globals = set()
        self._rtes_global = current_global_slot + si_slots_len - 1
        self._rta = 0
        # Table 19: RTPS = 100 / RTCSC, maximum value 12%
        self._rtp2 = min(ASM_RATDMA_MAX_START_PROB_PCT, 100.0 / float(len(cand_globals)))
        return True

    def _block_rule(
        self,
        start_global: int,
        current_global_slot: int,
        frame_map: AsmFrameMap,
        external_view: SlotStateView | None,
    ) -> int | None:
        max_rule = 1
        for offset in range(self._num_slots):
            r = classify_asm_slot_rule(
                frame_map,
                self._channel,
                (start_global + offset) % SLOTS_PER_FRAME,
                current_global_slot,
                external_view=external_view,
            )
            if r is None:
                return None
            if r > max_rule:
                max_rule = r
        return max_rule

    def _complement_candidates(
        self,
        current_global_slot: int,
        frame_map: AsmFrameMap,
        external_view: SlotStateView | None = None,
    ) -> None:
        """Enforce Fig. 17: if RTCSC + RTA < 8, complement from [current_slot, RTES] by Rules 1..5."""
        needed = ASM_MIN_CANDIDATE_SLOTS - (len(self._candidate_globals) + self._rta)
        if needed <= 0 or current_global_slot > self._rtes_global:
            return

        existing = set(self._candidate_globals) | self._attempted_globals
        by_rule: dict[int, list[int]] = {r: [] for r in range(1, 6)}
        for g in range(current_global_slot, self._rtes_global + 1):
            if g in existing:
                continue
            r = self._block_rule(g, current_global_slot, frame_map, external_view)
            if r is not None:
                by_rule[r].append(g)

        added = 0
        for r in range(1, 6):
            for g in by_rule[r]:
                self._candidate_globals.append(g)
                added += 1
                if added >= needed:
                    self._candidate_globals.sort()
                    return
        if added > 0:
            self._candidate_globals.sort()

    def on_external_slot_allocated(
        self,
        channel: ChannelId,
        allocated_global_slot: int,
        *,
        current_global_slot: int,
        frame_map: AsmFrameMap,
        external_view: SlotStateView | None = None,
        allocated_num_slots: int = 1,
    ) -> None:
        """Remove any candidate slot invalidated by external allocation & complement if RTCSC+RTA<8."""
        if not self._active or channel != self._channel:
            return
        alloc_end = allocated_global_slot + allocated_num_slots
        filtered = [
            c
            for c in self._candidate_globals
            if (c + self._num_slots <= allocated_global_slot) or (c >= alloc_end)
        ]
        if len(filtered) != len(self._candidate_globals):
            self._candidate_globals = filtered
            if (len(self._candidate_globals) + self._rta) < ASM_MIN_CANDIDATE_SLOTS:
                self._complement_candidates(current_global_slot, frame_map, external_view)

    def step_slot(
        self,
        global_slot: int,
        frame_map: AsmFrameMap,
        *,
        external_view: SlotStateView | None = None,
    ) -> AsmRatdmaDecision | None:
        """Advance p-persistent RATDMA by one slot (ITU-R M.2092-2 Fig. 17)."""
        if not self._active:
            return None

        # Drop past candidate slots
        while self._candidate_globals and self._candidate_globals[0] < global_slot:
            self._candidate_globals.pop(0)

        # Ensure next candidate is still eligible; if invalidated, remove and complement
        while self._candidate_globals and self._candidate_globals[0] == global_slot:
            if self._block_rule(global_slot, global_slot, frame_map, external_view) is None:
                self._candidate_globals.pop(0)
                if (len(self._candidate_globals) + self._rta) < ASM_MIN_CANDIDATE_SLOTS:
                    self._complement_candidates(global_slot + 1, frame_map, external_view)
            else:
                break

        if (len(self._candidate_globals) + self._rta) < ASM_MIN_CANDIDATE_SLOTS:
            self._complement_candidates(global_slot, frame_map, external_view)

        if not self._candidate_globals:
            if global_slot >= self._rtes_global:
                ch = self._channel
                ns = self._num_slots
                rta = self._rta
                self._active = False
                return AsmRatdmaDecision(
                    transmitted=False,
                    global_slot=global_slot,
                    channel=ch,
                    num_slots=ns,
                    rta=rta,
                    rtcsc=0,
                    reschedule_required=True,
                )
            return None

        if self._candidate_globals[0] != global_slot:
            return None

        # Candidate slot entered: execute Fig. 17 p-persistent Bernoulli trial
        rtcsc_before = len(self._candidate_globals)
        rtp1 = float(self.rng.uniform(0.0, 100.0))
        rtp2_cur = self._rtp2
        is_last = rtcsc_before == 1

        self._candidate_globals.pop(0)
        self._attempted_globals.add(global_slot)

        if rtp1 <= rtp2_cur or is_last:
            ch = self._channel
            ns = self._num_slots
            rta = self._rta
            self._active = False
            return AsmRatdmaDecision(
                transmitted=True,
                global_slot=global_slot,
                channel=ch,
                num_slots=ns,
                rtp1=rtp1,
                rtp2=rtp2_cur,
                rta=rta,
                rtcsc=rtcsc_before,
                reschedule_required=False,
            )

        # Transmission inhibited: update RTP2, RTCSC, RTA per Table 19 & Fig. 17
        rtpi = (100.0 - rtp2_cur) / float(rtcsc_before)
        self._rtp2 = min(100.0, rtp2_cur + rtpi)
        self._rta += 1
        return AsmRatdmaDecision(
            transmitted=False,
            global_slot=global_slot,
            channel=self._channel,
            num_slots=self._num_slots,
            rtp1=rtp1,
            rtp2=self._rtp2,
            rta=self._rta,
            rtcsc=len(self._candidate_globals),
            reschedule_required=False,
        )
