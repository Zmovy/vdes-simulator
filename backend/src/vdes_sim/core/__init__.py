"""Core timebase, normative constants, domain types, and simulation entities."""

from vdes_sim.core.clock import SimClock, SlotRef
from vdes_sim.core.constants import CHANNEL_SPECS, LINK_ID_SPECS, SLOTS_PER_FRAME
from vdes_sim.core.entities import LeoSatellite, NavStatus, ShoreStation, VesselClass, VesselNode
from vdes_sim.core.types import (
    ChannelId,
    GeoPoint,
    PerModelType,
    PreemptReason,
    RxBurstEvent,
    SlotContext,
    SlotState,
    SlotStateView,
    SubsystemType,
    TxPriority,
    TxProposal,
)

__all__ = [
    "CHANNEL_SPECS",
    "LINK_ID_SPECS",
    "SLOTS_PER_FRAME",
    "ChannelId",
    "GeoPoint",
    "LeoSatellite",
    "NavStatus",
    "PerModelType",
    "PreemptReason",
    "RxBurstEvent",
    "ShoreStation",
    "SimClock",
    "SlotContext",
    "SlotRef",
    "SlotState",
    "SlotStateView",
    "SubsystemType",
    "TxPriority",
    "TxProposal",
    "VesselClass",
    "VesselNode",
]
