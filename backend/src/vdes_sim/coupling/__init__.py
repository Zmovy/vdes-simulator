"""Full-stack coupling arbiter, shared cross-layer slot ledger, and unified DES simulator."""

from vdes_sim.coupling.arbiter import (
    AIS_TERRESTRIAL_CHANNELS,
    VDE_SAT_SHARED_SPECTRUM_CHANNELS,
    ArbitrationDecision,
    NodeTransceiverState,
    SharedSlotLedger,
    TransceiverArbiter,
)
from vdes_sim.coupling.simulator import (
    BurstStormTrafficGenerator,
    EfficiencyLossAttribution,
    LatencyCdfPoint,
    LogNormalShadowingWrapper,
    OverallMetrics,
    PeriodicTrafficGenerator,
    PoissonTrafficGenerator,
    ProtocolDiagnostics,
    SimulationResult,
    SlotWaterfallEvent,
    SubsystemMetrics,
    VdesSimulator,
    WaterfallData,
    compute_bounds_for_scenario,
)

__all__ = [
    "AIS_TERRESTRIAL_CHANNELS",
    "VDE_SAT_SHARED_SPECTRUM_CHANNELS",
    "ArbitrationDecision",
    "BurstStormTrafficGenerator",
    "EfficiencyLossAttribution",
    "LatencyCdfPoint",
    "LogNormalShadowingWrapper",
    "NodeTransceiverState",
    "OverallMetrics",
    "PeriodicTrafficGenerator",
    "PoissonTrafficGenerator",
    "ProtocolDiagnostics",
    "SharedSlotLedger",
    "SimulationResult",
    "SlotWaterfallEvent",
    "SubsystemMetrics",
    "TransceiverArbiter",
    "VdesSimulator",
    "WaterfallData",
    "compute_bounds_for_scenario",
]
