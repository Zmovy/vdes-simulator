"""Multi-mode vessel transceiver priority arbiter and shared cross-layer slot ledger.

Normative references:
- ITU-R M.2092-2 § A1-2.6, § A3-4.3.6, § A4-4.19.1, § A5-3.14, Annex 6 (§ A6-2, § A6-4)
- ITU-R M.1371-6 § A2-2.11.1, § A2-3.3.1.2 (25 ms AIS channel-switching guard)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from vdes_sim.core.constants import SLOTS_PER_FRAME
from vdes_sim.core.types import (
    ChannelId,
    PreemptReason,
    SlotState,
    SlotStateView,
    SubsystemType,
    TxPriority,
    TxProposal,
)
from vdes_sim.plugins.base import ProtocolEngine

# VDE-SAT channels that share VHF spectrum with VDE-TER (ITU-R M.2092-2 Table 64, § A6-4)
VDE_SAT_SHARED_SPECTRUM_CHANNELS: frozenset[ChannelId] = frozenset(
    {
        ChannelId.VDE_SAT_PAIR_C_UL,
        ChannelId.VDE_SAT_PAIR_C_DL,
        ChannelId.VDE_SAT_PAIR_D_UL,
        ChannelId.VDE_SAT_PAIR_D_DL,
        ChannelId.VDE_SAT_PAIR_E_UL,
        ChannelId.VDE_SAT_PAIR_E_DL,
        ChannelId.VDE_SAT_PAIR_F_UL,
        ChannelId.VDE_SAT_PAIR_F_DL,
    }
)

# AIS dual terrestrial channels subject to 25 ms switching guard (M.1371-6 § A2-2.11.1)
AIS_TERRESTRIAL_CHANNELS: frozenset[ChannelId] = frozenset({ChannelId.AIS1, ChannelId.AIS2})

# Severity precedence when merging cross-layer slot occupancy states (M.2092-2 § A3-4.3.6)
_SLOT_STATE_SEVERITY: dict[SlotState, int] = {
    SlotState.FREE: 0,
    SlotState.GARBLED: 1,
    SlotState.AVAILABLE: 2,
    SlotState.ALLOCATED: 3,
    SlotState.UNAVAILABLE: 4,
    SlotState.INTERNAL_TX: 5,
}


class _LazyLedgerSlotView(SlotStateView):
    """Zero-cost lazy SlotStateView proxy that materializes only on first query."""

    __slots__ = ("_ledger", "_materialized")

    def __init__(self, ledger: SharedSlotLedger, node_id: int) -> None:
        self.node_id = node_id
        self._ledger = ledger
        self._materialized: dict[ChannelId, dict[int, SlotState]] | None = None

    def _ensure(self) -> dict[ChannelId, dict[int, SlotState]]:
        if self._materialized is None:
            self._materialized = self._ledger._materialize_node_states(self.node_id)
        return self._materialized

    @property  # type: ignore[override]
    def states_by_channel(self) -> dict[ChannelId, dict[int, SlotState]]:
        return self._ensure()

    def get_state(self, channel: ChannelId, slot: int) -> SlotState:
        chan_map = self._ensure().get(channel)
        if chan_map is None:
            return SlotState.FREE
        return chan_map.get(slot, SlotState.FREE)


class SharedSlotLedger:
    """Unified 2250-slot cross-layer occupancy ledger shared across AIS/ASM/VDE-TER/VDE-SAT.

    Provides `get_view(node_id)` so ASM (§ A3-4.5.3), VDE-TER (§ A4-4.21.1), and VDE-SAT
    (§ A5-3.14) can query a node's combined slot state across all enabled subsystems with
    lazy per-node caching to avoid redundant 2250-slot scans on idle slots.
    """

    def __init__(self) -> None:
        self._engines: list[ProtocolEngine] = []
        # node_id -> channel -> slot_in_frame -> SlotState
        self._internal_tx: dict[int, dict[ChannelId, dict[int, SlotState]]] = {}
        self._cached_states: dict[int, dict[ChannelId, dict[int, SlotState]]] = {}
        self._current_frame: int = 0

    def register_engine(self, engine: ProtocolEngine) -> None:
        """Register an active protocol engine whose occupancy views contribute to this ledger."""
        if engine not in self._engines:
            self._engines.append(engine)
            self._cached_states.clear()

    def mark_dirty(self, node_id: int) -> None:
        """Invalidate cached merged slot view for node_id after TX/RX state changes."""
        self._cached_states.pop(node_id, None)

    def advance_frame_if_needed(self, global_slot: int) -> None:
        """Reset per-minute internal TX marks cleanly when crossing a 2250-slot UTC frame boundary."""
        frame = global_slot // SLOTS_PER_FRAME
        if frame != self._current_frame:
            self._internal_tx.clear()
            self._cached_states.clear()
            self._current_frame = frame

    def record_internal_tx(
        self,
        node_id: int,
        channel: ChannelId,
        global_slot: int,
        num_slots: int = 1,
    ) -> None:
        """Mark granted internal TX slot(s) on channel for node_id (M.2092-2 § A3-4.3.6)."""
        self.advance_frame_if_needed(global_slot)
        node_map = self._internal_tx.setdefault(node_id, {})
        ch_map = node_map.setdefault(channel, {})
        for offset in range(max(1, num_slots)):
            slot_in_frame = (global_slot + offset) % SLOTS_PER_FRAME
            ch_map[slot_in_frame] = SlotState.INTERNAL_TX
        self._cached_states.pop(node_id, None)

    def _materialize_node_states(self, node_id: int) -> dict[ChannelId, dict[int, SlotState]]:
        cached = self._cached_states.get(node_id)
        if cached is not None:
            return cached

        merged: dict[ChannelId, dict[int, SlotState]] = {}

        def _merge_channel_map(ch: ChannelId, src: dict[int, SlotState]) -> None:
            dst = merged.setdefault(ch, {})
            for s, st in src.items():
                prev = dst.get(s)
                if prev is None or _SLOT_STATE_SEVERITY[st] > _SLOT_STATE_SEVERITY[prev]:
                    dst[s] = st

        for engine in self._engines:
            view = engine.get_slot_occupancy_view(node_id)
            for ch, ch_map in view.states_by_channel.items():
                if ch_map:
                    _merge_channel_map(ch, ch_map)

        internal_node = self._internal_tx.get(node_id)
        if internal_node:
            for ch, ch_map in internal_node.items():
                _merge_channel_map(ch, ch_map)

        self._cached_states[node_id] = merged
        return merged

    def get_view(self, node_id: int) -> SlotStateView:
        """Return lazy cross-layer SlotStateView for node_id."""
        return _LazyLedgerSlotView(self, node_id)

    def get_state(self, node_id: int, channel: ChannelId, slot: int) -> SlotState:
        """Direct cross-layer slot state query used by VDE-SAT § A5-3.14 AIS avoidance."""
        states = self._materialize_node_states(node_id)
        chan_map = states.get(channel)
        if chan_map is None:
            return SlotState.FREE
        return chan_map.get(slot % SLOTS_PER_FRAME, SlotState.FREE)


@dataclass(slots=True)
class NodeTransceiverState:
    """Per-node RF transceiver lock, AIS switch memory, and TBB coverage state."""

    tx_lock_until_slot: int = -1  # Exclusive global slot when current TX finishes
    active_priority: TxPriority | None = None
    active_subsystem: SubsystemType | None = None
    active_channel: ChannelId | None = None
    last_ais_tx_end_slot: int = -10
    last_ais_channel: ChannelId | None = None
    in_vde_ter_service_area: bool = False


@dataclass(slots=True)
class ArbitrationDecision:
    """Outcome of node-level transceiver arbitration for a single global slot."""

    global_slot: int
    granted: list[TxProposal] = field(default_factory=list)
    preempted: list[tuple[TxProposal, PreemptReason]] = field(default_factory=list)
    transmitting_nodes: set[int] = field(default_factory=set)


class TransceiverArbiter:
    """Node-level multi-mode transceiver arbiter enforcing ITU-R M.2092-2 & M.1371-6 coexistence.

    Priority hierarchy (SPEC.md § 1.3, M.2092-2 § A4-4.19.1, Annex 6 § A6-4):
        P1 (AIS) > P2 (ASM) > P3 (VDE-TER in TBB) > P4 (VDE-SAT)
    """

    def __init__(
        self,
        *,
        colocated_half_duplex: bool = True,
        enforce_tbb_spectrum_sharing: bool = True,
        enforce_ais_switch_guard: bool = True,
        allow_mid_burst_ais_preemption: bool = True,
        infrastructure_node_ids: Sequence[int] = (),
    ) -> None:
        self.colocated_half_duplex = colocated_half_duplex
        self.enforce_tbb_spectrum_sharing = enforce_tbb_spectrum_sharing
        self.enforce_ais_switch_guard = enforce_ais_switch_guard
        self.allow_mid_burst_ais_preemption = allow_mid_burst_ais_preemption
        self.infrastructure_node_ids: set[int] = set(infrastructure_node_ids)

        self._states: dict[int, NodeTransceiverState] = {}
        self.total_preempted: int = 0
        self.preempted_by_subsystem: dict[SubsystemType, int] = {
            sub: 0 for sub in SubsystemType
        }
        self.preempted_by_reason: dict[PreemptReason, int] = {
            reason: 0 for reason in PreemptReason
        }
        self.self_interference_blocked_rx: int = 0

    def _state(self, node_id: int) -> NodeTransceiverState:
        st = self._states.get(node_id)
        if st is None:
            st = NodeTransceiverState()
            self._states[node_id] = st
        return st

    def set_node_service_area(self, node_id: int, in_vde_ter_service_area: bool) -> None:
        """Update whether node_id is currently inside a shore VDE-TER TBB control service area."""
        self._state(node_id).in_vde_ter_service_area = in_vde_ter_service_area

    def is_node_transmitting(self, node_id: int, global_slot: int) -> bool:
        """Return True if node_id is actively transmitting during global_slot."""
        st = self._states.get(node_id)
        return st is not None and global_slot < st.tx_lock_until_slot

    def is_rx_blocked_by_self_interference(self, node_id: int, global_slot: int) -> bool:
        """Return True if co-located half-duplex self-interference blocks RX at node_id."""
        if not self.colocated_half_duplex:
            return False
        if node_id in self.infrastructure_node_ids:
            # Shore stations & satellites may have spatially isolated antennas / separate payloads
            return False
        return self.is_node_transmitting(node_id, global_slot)

    def record_self_interference_block(self, count: int = 1) -> None:
        """Increment telemetry counter for RX bursts lost due to own-ship half-duplex TX."""
        self.self_interference_blocked_rx += count

    def _record_preemption(
        self,
        decision: ArbitrationDecision,
        proposal: TxProposal,
        reason: PreemptReason,
    ) -> None:
        decision.preempted.append((proposal, reason))
        self.total_preempted += 1
        self.preempted_by_subsystem[proposal.subsystem] += 1
        self.preempted_by_reason[reason] += 1

    def arbitrate(
        self,
        proposals: Sequence[TxProposal],
        global_slot: int,
    ) -> ArbitrationDecision:
        """Resolve all TX proposals for global_slot under single-TX and priority rules."""
        decision = ArbitrationDecision(global_slot=global_slot)

        # Group proposals by originating node_id preserving deterministic input order
        by_node: dict[int, list[TxProposal]] = {}
        for prop in proposals:
            by_node.setdefault(prop.node_id, []).append(prop)

        for node_id, node_props in by_node.items():
            st = self._state(node_id)

            # Infrastructure nodes (shore stations with separate AIS/ASM/VDE-TER radios, LEO sats)
            if node_id in self.infrastructure_node_ids:
                for prop in node_props:
                    decision.granted.append(prop)
                continue

            eligible: list[TxProposal] = []
            for prop in node_props:
                # 1) Shared VDE-SAT/VDE-TER band protection inside TBB control area (M.2092-2 § A6-4)
                if (
                    self.enforce_tbb_spectrum_sharing
                    and st.in_vde_ter_service_area
                    and prop.subsystem == SubsystemType.VDE_SAT
                    and prop.channel in VDE_SAT_SHARED_SPECTRUM_CHANNELS
                ):
                    self._record_preemption(decision, prop, PreemptReason.CHANNEL_UNAVAILABLE)
                    continue

                # 2) AIS 25 ms opposite-channel adjacent-slot switching guard (M.1371-6 § A2-2.11.1)
                if (
                    self.enforce_ais_switch_guard
                    and prop.subsystem == SubsystemType.AIS
                    and prop.channel in AIS_TERRESTRIAL_CHANNELS
                    and st.last_ais_channel in AIS_TERRESTRIAL_CHANNELS
                    and prop.channel != st.last_ais_channel
                    and global_slot == st.last_ais_tx_end_slot + 1
                ):
                    self._record_preemption(decision, prop, PreemptReason.AIS_ADJACENT_SLOT_GUARD)
                    continue

                eligible.append(prop)

            if not eligible:
                continue

            # 3) Check active multi-slot TX lock
            if global_slot < st.tx_lock_until_slot:
                ais_overrides = [
                    p
                    for p in eligible
                    if self.allow_mid_burst_ais_preemption
                    and p.priority == TxPriority.AIS
                    and st.active_priority is not None
                    and st.active_priority > TxPriority.AIS
                ]
                if not ais_overrides:
                    for prop in eligible:
                        self._record_preemption(decision, prop, PreemptReason.TX_LOCKED)
                    continue
                # AIS (P1) preempts ongoing lower-priority multi-slot burst (§ A4-4.19.1, § A5-3.14)
                winner = ais_overrides[0]
                for prop in eligible:
                    if prop is not winner:
                        self._record_preemption(decision, prop, PreemptReason.HIGHER_PRIORITY_TX)
            else:
                # 4) Select highest priority winner: P1 AIS < P2 ASM < P3 VDE-TER < P4 VDE-SAT
                ordered = sorted(eligible, key=lambda p: int(p.priority))
                winner = ordered[0]
                for loser in ordered[1:]:
                    self._record_preemption(decision, loser, PreemptReason.HIGHER_PRIORITY_TX)

            # Commit winner to transceiver state
            duration = max(1, winner.num_slots)
            st.tx_lock_until_slot = global_slot + duration
            st.active_priority = winner.priority
            st.active_subsystem = winner.subsystem
            st.active_channel = winner.channel
            if winner.subsystem == SubsystemType.AIS and winner.channel in AIS_TERRESTRIAL_CHANNELS:
                st.last_ais_tx_end_slot = global_slot + duration - 1
                st.last_ais_channel = winner.channel
            decision.granted.append(winner)

        # Populate complete set of nodes actively transmitting during global_slot
        for nid, st in self._states.items():
            if global_slot < st.tx_lock_until_slot:
                decision.transmitting_nodes.add(nid)

        return decision
