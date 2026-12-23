"""Extensible plugin ABCs and PluginRegistry (DESIGN.md § 3.1 & § 4)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from vdes_sim.core.types import (
    PreemptReason,
    RxBurstEvent,
    SlotContext,
    SlotStateView,
    SubsystemType,
    TxProposal,
)


class ProtocolEngine(ABC):
    """Unified interface for all 4 standalone/coupled protocol sub-engines (DESIGN.md § 3.1)."""

    @property
    @abstractmethod
    def subsystem(self) -> SubsystemType:
        """Return the subsystem identifier handled by this engine."""

    @abstractmethod
    def on_slot_start(self, ctx: SlotContext) -> list[TxProposal]:
        """Produce transmission proposals for all managed nodes at the start of a slot."""

    @abstractmethod
    def on_tx_granted(self, proposal: TxProposal, ctx: SlotContext) -> None:
        """Notify engine that a proposed transmission won node arbitration and was transmitted."""

    @abstractmethod
    def on_tx_preempted(
        self, proposal: TxProposal, reason: PreemptReason, ctx: SlotContext
    ) -> None:
        """Notify engine that a proposed transmission was preempted or blocked."""

    @abstractmethod
    def on_rx_burst(self, rx_event: RxBurstEvent, ctx: SlotContext) -> None:
        """Deliver a received PHY burst event to the protocol state machine."""

    @abstractmethod
    def on_slot_end(self, ctx: SlotContext) -> None:
        """Finalize per-slot timers, state transitions, and telemetry hooks."""

    @abstractmethod
    def get_slot_occupancy_view(self, node_id: int) -> SlotStateView:
        """Return this engine's slot occupancy view for a given node."""


class BaseResourceScheduler(ABC):
    """Resource allocation & continuation policy for VDE-TER / VDE-SAT data channels."""

    @abstractmethod
    def select_requests(
        self,
        pending_requests: list[dict[str, Any]],
        available_channels: int,
    ) -> list[dict[str, Any]]:
        """Rank and pick pending resource requests up to available_channels."""


class BaseAcmPolicy(ABC):
    """Adaptive Coding and Modulation (ACM) Link ID selection policy."""

    @abstractmethod
    def select_link_id(
        self,
        current_link_id: int,
        cqi: int,
        allowed_link_ids: tuple[int, ...],
        all_acked: bool = True,
    ) -> int:
        """Return next Link ID within allowed_link_ids given latest CQI and ACK status."""


class BaseRacBackoffPolicy(ABC):
    """Random Access Channel (RAC) congestion control and selection-interval policy."""

    @abstractmethod
    def compute_selection_interval(
        self,
        current_si_slots: int,
        observed_load: float,
        collision_rate: float,
    ) -> int:
        """Return updated RAC selection interval in slots."""


class BasePropagationModel(ABC):
    """Pluggable terrestrial or satellite RF path loss propagation model."""

    @abstractmethod
    def path_loss_db(
        self,
        distance_km: float,
        freq_mhz: float,
        *,
        h_tx_m: float = 15.0,
        h_rx_m: float = 15.0,
        elevation_deg: float | None = None,
    ) -> float:
        """Compute path loss in dB for a single link."""


class BaseTrafficGenerator(ABC):
    """Pluggable short-message / long-session traffic arrival generator."""

    @abstractmethod
    def generate_arrivals(
        self,
        global_slot: int,
        node_ids: list[int],
        rng: Any,
    ) -> list[dict[str, Any]]:
        """Generate new message/session arrivals at global_slot."""


class PluginRegistry:
    """Central registry mapping (category, plugin_name) -> implementation class."""

    def __init__(self) -> None:
        self._registry: dict[str, dict[str, type[Any]]] = {}

    def register(
        self,
        category: str,
        name: str,
        cls: type[Any],
        *,
        overwrite: bool = False,
    ) -> None:
        cat_map = self._registry.setdefault(category, {})
        if not overwrite and name in cat_map:
            raise ValueError(f"Plugin '{name}' already registered in category '{category}'")
        cat_map[name] = cls

    def get(self, category: str, name: str) -> type[Any]:
        cat_map = self._registry.get(category)
        if cat_map is None or name not in cat_map:
            raise KeyError(f"Plugin '{name}' not found in category '{category}'")
        return cat_map[name]

    def create(self, category: str, name: str, **kwargs: Any) -> Any:
        cls = self.get(category, name)
        return cls(**kwargs)

    def list_plugins(self, category: str | None = None) -> dict[str, list[str]]:
        if category is not None:
            return {category: sorted(self._registry.get(category, {}).keys())}
        return {cat: sorted(items.keys()) for cat, items in sorted(self._registry.items())}


DEFAULT_PLUGIN_REGISTRY = PluginRegistry()
