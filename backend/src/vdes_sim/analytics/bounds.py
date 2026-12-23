"""Closed-form analytical theoretical capacity upper bounds for AIS, ASM, VDE-TER & VDE-SAT.

Implements SPEC.md § 4 strictly from ITU-R M.1371-6 & M.2092-2 frame structures.
"""

from __future__ import annotations

import math

from pydantic import BaseModel

from vdes_sim.core.constants import (
    AIS_DEFAULT_DATA_BITS,
    AIS_RATDMA_MAX_SLOTS_PER_FRAME,
    ASM_BROADCAST_APP_DATA_BITS,
    ASM_MAX_NEW_SLOTS_PER_MIN,
    ASM_SELECTION_INTERVAL_SLOTS,
    FRAME_DURATION_S,
    LINK_ID_SPECS,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
    VDE_SAT_DC_30_COUNT_PER_SUBFRAME,
    VDE_SAT_DC_90_COUNT_PER_SUBFRAME,
    VDE_SAT_DC_SLOTS_PER_SUBFRAME,
    VDE_SAT_FRAG_HEADER_BYTES,
    VDE_SAT_NUM_SUBFRAMES,
    VDE_SAT_RAC_15MIN_ACCESS_LIMIT,
    VDE_SAT_RAC_SLOTS_FULL_DUPLEX_PER_SUBFRAME,
    VDE_SAT_RAC_SLOTS_HALF_DUPLEX_PER_SUBFRAME,
    VDE_TER_DATA_TDMA_CHANNELS,
    VDE_TER_DC_SLOTS_PER_TDMA_FRAME,
    VDE_TER_FRAG_HEADER_BYTES,
    VDE_TER_RAC_SLOTS_LOWER_PER_TDMA_FRAME,
    VDE_TER_TDMA_FRAMES_PER_MIN,
)


def ideal_scheduled_throughput_bps(
    data_slots_per_frame: int,
    net_payload_bytes_per_burst: float,
    slots_per_burst: int = 1,
) -> float:
    """Compute ideal collision-free scheduled throughput in bit/s (SPEC.md § 4)."""
    if slots_per_burst <= 0:
        raise ValueError("slots_per_burst must be > 0")
    bursts_per_frame = data_slots_per_frame / slots_per_burst
    return (bursts_per_frame * net_payload_bytes_per_burst * 8.0) / FRAME_DURATION_S


def slotted_aloha_max_rate(opportunities_per_min: float) -> float:
    """Compute Slotted ALOHA 1/e maximum successful access rate per minute."""
    return opportunities_per_min / math.e


class AisBounds(BaseModel):
    """Theoretical capacity upper bounds for AIS (ITU-R M.1371-6)."""

    num_channels: int
    total_slots_per_min: int
    reporting_interval_s: float
    ideal_throughput_kbps: float
    max_vessels_no_reuse: int
    sla_load_fraction: float
    sla_max_vessels: int
    ratdma_aloha_slots_per_min: float
    ratdma_per_vessel_slot_cap: int


def compute_ais_bounds(
    reporting_interval_s: float = 10.0,
    num_channels: int = 2,
    sla_load_fraction: float = 0.50,
) -> AisBounds:
    """Compute AIS ideal throughput, max non-reused vessels, and SLA capacity limit."""
    if reporting_interval_s <= 0.0:
        raise ValueError("reporting_interval_s must be > 0")
    total_slots = num_channels * SLOTS_PER_FRAME
    ideal_bps = (total_slots * AIS_DEFAULT_DATA_BITS) / FRAME_DURATION_S
    reports_per_vessel_per_min = FRAME_DURATION_S / reporting_interval_s
    max_vessels = int(math.floor(total_slots / reports_per_vessel_per_min))
    sla_vessels = int(math.floor(max_vessels * sla_load_fraction))
    return AisBounds(
        num_channels=num_channels,
        total_slots_per_min=total_slots,
        reporting_interval_s=reporting_interval_s,
        ideal_throughput_kbps=ideal_bps / 1000.0,
        max_vessels_no_reuse=max_vessels,
        sla_load_fraction=sla_load_fraction,
        sla_max_vessels=sla_vessels,
        ratdma_aloha_slots_per_min=slotted_aloha_max_rate(float(total_slots)),
        ratdma_per_vessel_slot_cap=AIS_RATDMA_MAX_SLOTS_PER_FRAME,
    )


class AsmBounds(BaseModel):
    """Theoretical capacity upper bounds for ASM (ITU-R M.2092-2 Annex 3)."""

    link_id: int
    num_channels: int
    burst_slots: int
    app_payload_bits_per_burst: int
    ideal_throughput_kbps: float
    aloha_throughput_kbps: float
    channel_load: float
    quiet_time_multiplier: int
    single_vessel_max_kbps: float


def _asm_quiet_time_multiplier(channel_load: float) -> int:
    """Determine mandatory quiet time load multiplier per ITU-R M.2092-2 Table 21."""
    if channel_load < 0.10:
        return 1
    if channel_load <= 0.30:
        return 2
    return 3


def compute_asm_bounds(
    link_id: int = 7,
    num_channels: int = 2,
    channel_load: float = 0.05,
) -> AsmBounds:
    """Compute ASM aggregate ideal/ALOHA throughput and single-vessel rate-limited ceiling."""
    if link_id not in ASM_BROADCAST_APP_DATA_BITS:
        raise ValueError(f"Unsupported ASM Link ID: {link_id} (expected 1..7)")
    spec = LINK_ID_SPECS[link_id]
    app_bits = ASM_BROADCAST_APP_DATA_BITS[link_id]
    total_slots = num_channels * SLOTS_PER_FRAME
    ideal_bps = (total_slots / spec.burst_slots) * app_bits / FRAME_DURATION_S
    aloha_bps = ideal_bps / math.e

    quiet_mult = _asm_quiet_time_multiplier(channel_load)
    # Single vessel is bounded by both (50 new slots/min per channel) and Mandatory Quiet Time + SI/2
    max_bursts_by_quota = (ASM_MAX_NEW_SLOTS_PER_MIN * num_channels) / spec.burst_slots
    quiet_s = spec.burst_slots * float(quiet_mult)
    avg_cycle_s = (
        spec.burst_slots * SLOT_DURATION_S
        + quiet_s
        + (ASM_SELECTION_INTERVAL_SLOTS * SLOT_DURATION_S) / 2.0
    )
    max_bursts_by_quiet = FRAME_DURATION_S / avg_cycle_s
    single_vessel_bursts_per_min = min(max_bursts_by_quota, max_bursts_by_quiet)
    single_vessel_kbps = (single_vessel_bursts_per_min * app_bits / FRAME_DURATION_S) / 1000.0

    return AsmBounds(
        link_id=link_id,
        num_channels=num_channels,
        burst_slots=spec.burst_slots,
        app_payload_bits_per_burst=app_bits,
        ideal_throughput_kbps=ideal_bps / 1000.0,
        aloha_throughput_kbps=aloha_bps / 1000.0,
        channel_load=channel_load,
        quiet_time_multiplier=quiet_mult,
        single_vessel_max_kbps=single_vessel_kbps,
    )


class VdeTerBounds(BaseModel):
    """Theoretical capacity upper bounds for VDE-TER (ITU-R M.2092-2 Annex 4)."""

    link_id: int
    duplex: bool
    enable_idle_lc_borrowing: bool
    dc_slots_per_min: int
    net_payload_bytes_per_slot: int
    unidirectional_throughput_kbps: float
    total_throughput_kbps: float
    rac_slots_per_min: int
    rac_aloha_msgs_per_min: float


def compute_vde_ter_bounds(
    link_id: int = 19,
    duplex: bool = True,
    enable_idle_lc_borrowing: bool = False,
) -> VdeTerBounds:
    """Compute VDE-TER scheduled DC throughput and RAC Slotted ALOHA access ceiling."""
    if link_id not in range(11, 20):
        raise ValueError(f"Unsupported VDE-TER Link ID: {link_id} (expected 11..19)")
    spec = LINK_ID_SPECS[link_id]
    dc_slots_per_min = (
        VDE_TER_TDMA_FRAMES_PER_MIN * VDE_TER_DATA_TDMA_CHANNELS * VDE_TER_DC_SLOTS_PER_TDMA_FRAME
    )  # 25 * 5 * 14 = 1750 slots/min
    crc_bytes = spec.crc_bits // 8
    net_bytes = spec.fec_output_bytes - crc_bytes - VDE_TER_FRAG_HEADER_BYTES
    uni_bps = ideal_scheduled_throughput_bps(dc_slots_per_min, float(net_bytes), slots_per_burst=1)
    total_bps = uni_bps * (2.0 if duplex else 1.0)

    base_rac_slots = VDE_TER_TDMA_FRAMES_PER_MIN * VDE_TER_RAC_SLOTS_LOWER_PER_TDMA_FRAME  # 300
    eff_rac_slots = base_rac_slots + (dc_slots_per_min if enable_idle_lc_borrowing else 0)
    rac_aloha = slotted_aloha_max_rate(float(eff_rac_slots))

    return VdeTerBounds(
        link_id=link_id,
        duplex=duplex,
        enable_idle_lc_borrowing=enable_idle_lc_borrowing,
        dc_slots_per_min=dc_slots_per_min,
        net_payload_bytes_per_slot=net_bytes,
        unidirectional_throughput_kbps=uni_bps / 1000.0,
        total_throughput_kbps=total_bps / 1000.0,
        rac_slots_per_min=eff_rac_slots,
        rac_aloha_msgs_per_min=rac_aloha,
    )


class VdeSatBounds(BaseModel):
    """Theoretical capacity upper bounds for VDE-SAT (ITU-R M.2092-2 Annex 5)."""

    ul_link_id: int
    dl_long_link_id: int
    dl_short_link_id: int | None
    rac_link_id: int
    half_duplex: bool
    dc_slots_per_min: int
    uplink_throughput_kbps: float
    downlink_throughput_kbps: float
    rac_slots_per_min: int
    rac_opportunities_per_min: int
    rac_aloha_msgs_per_min: float
    rac_15min_per_vessel_limit: int


def compute_vde_sat_bounds(
    ul_link_id: int = 24,
    dl_long_link_id: int = 27,
    dl_short_link_id: int | None = 34,
    *,
    half_duplex: bool = True,
    rac_link_id: int = 20,
) -> VdeSatBounds:
    """Compute VDE-SAT uplink/downlink DC throughput and RAC Slotted ALOHA ceiling."""
    if ul_link_id not in (21, 22, 23, 24):
        raise ValueError(f"Unsupported VDE-SAT UL DC Link ID: {ul_link_id} (expected 21..24)")
    if dl_long_link_id not in (25, 26, 27, 28, 29):
        raise ValueError(f"Unsupported VDE-SAT DL long Link ID: {dl_long_link_id} (expected 25..29)")
    if dl_short_link_id is not None and dl_short_link_id not in (32, 33, 34):
        raise ValueError(
            f"Unsupported VDE-SAT DL short Link ID: {dl_short_link_id} (expected 32..34 or None)"
        )
    if rac_link_id not in (20, 21, 22, 23, 24):
        raise ValueError(f"Unsupported VDE-SAT RAC Link ID: {rac_link_id} (expected 20..24)")

    dc_slots_per_min = VDE_SAT_NUM_SUBFRAMES * VDE_SAT_DC_SLOTS_PER_SUBFRAME  # 3 * 420 = 1260

    # Uplink DC upper bound (all 1260 DC slots/min used for uplink)
    ul_spec = LINK_ID_SPECS[ul_link_id]
    ul_net_bytes = ul_spec.fec_output_bytes - (ul_spec.crc_bits // 8) - VDE_SAT_FRAG_HEADER_BYTES
    ul_bps = ideal_scheduled_throughput_bps(
        dc_slots_per_min, float(ul_net_bytes), slots_per_burst=ul_spec.burst_slots
    )

    # Downlink DC upper bound: 4x90-slot DCs + optional 2x30-slot DCs (each holds two 15-slot bursts)
    dl_long_spec = LINK_ID_SPECS[dl_long_link_id]
    dl_long_net = (
        dl_long_spec.fec_output_bytes - (dl_long_spec.crc_bits // 8) - VDE_SAT_FRAG_HEADER_BYTES
    )
    long_bursts_per_min = VDE_SAT_NUM_SUBFRAMES * VDE_SAT_DC_90_COUNT_PER_SUBFRAME  # 12
    dl_bytes_per_min = long_bursts_per_min * dl_long_net

    if dl_short_link_id is not None:
        dl_short_spec = LINK_ID_SPECS[dl_short_link_id]
        dl_short_net = (
            dl_short_spec.fec_output_bytes
            - (dl_short_spec.crc_bits // 8)
            - VDE_SAT_FRAG_HEADER_BYTES
        )
        # 2x30-slot DCs per subframe -> 4x15-slot bursts per subframe -> 12 bursts/min
        short_bursts_per_min = (
            VDE_SAT_NUM_SUBFRAMES * VDE_SAT_DC_30_COUNT_PER_SUBFRAME * (30 // dl_short_spec.burst_slots)
        )
        dl_bytes_per_min += short_bursts_per_min * dl_short_net

    dl_bps = (dl_bytes_per_min * 8.0) / FRAME_DURATION_S

    # RAC capacity per subframe (half-duplex deducts 1 GS -> 179 slots; full-duplex -> 180 slots)
    rac_per_sf = (
        VDE_SAT_RAC_SLOTS_HALF_DUPLEX_PER_SUBFRAME
        if half_duplex
        else VDE_SAT_RAC_SLOTS_FULL_DUPLEX_PER_SUBFRAME
    )
    rac_spec = LINK_ID_SPECS[rac_link_id]
    rac_slots_per_min = VDE_SAT_NUM_SUBFRAMES * rac_per_sf
    rac_opps_per_min = VDE_SAT_NUM_SUBFRAMES * (rac_per_sf // rac_spec.burst_slots)
    rac_aloha = slotted_aloha_max_rate(float(rac_opps_per_min))

    return VdeSatBounds(
        ul_link_id=ul_link_id,
        dl_long_link_id=dl_long_link_id,
        dl_short_link_id=dl_short_link_id,
        rac_link_id=rac_link_id,
        half_duplex=half_duplex,
        dc_slots_per_min=dc_slots_per_min,
        uplink_throughput_kbps=ul_bps / 1000.0,
        downlink_throughput_kbps=dl_bps / 1000.0,
        rac_slots_per_min=rac_slots_per_min,
        rac_opportunities_per_min=rac_opps_per_min,
        rac_aloha_msgs_per_min=rac_aloha,
        rac_15min_per_vessel_limit=VDE_SAT_RAC_15MIN_ACCESS_LIMIT,
    )


class AnalyticalBoundsSummary(BaseModel):
    """Combined analytical upper bounds across all four subsystems."""

    ais: AisBounds
    asm: AsmBounds
    vde_ter: VdeTerBounds
    vde_sat: VdeSatBounds


def compute_all_subsystem_bounds(
    *,
    ais_reporting_interval_s: float = 10.0,
    asm_link_id: int = 7,
    asm_channel_load: float = 0.05,
    vde_ter_link_id: int = 19,
    vde_ter_duplex: bool = True,
    vde_ter_idle_lc_borrowing: bool = False,
    vde_sat_ul_link_id: int = 24,
    vde_sat_dl_long_link_id: int = 27,
    vde_sat_dl_short_link_id: int | None = 34,
    vde_sat_half_duplex: bool = True,
    vde_sat_rac_link_id: int = 20,
) -> AnalyticalBoundsSummary:
    """Compute a complete AnalyticalBoundsSummary across AIS, ASM, VDE-TER, and VDE-SAT."""
    return AnalyticalBoundsSummary(
        ais=compute_ais_bounds(reporting_interval_s=ais_reporting_interval_s),
        asm=compute_asm_bounds(link_id=asm_link_id, channel_load=asm_channel_load),
        vde_ter=compute_vde_ter_bounds(
            link_id=vde_ter_link_id,
            duplex=vde_ter_duplex,
            enable_idle_lc_borrowing=vde_ter_idle_lc_borrowing,
        ),
        vde_sat=compute_vde_sat_bounds(
            ul_link_id=vde_sat_ul_link_id,
            dl_long_link_id=vde_sat_dl_long_link_id,
            dl_short_link_id=vde_sat_dl_short_link_id,
            half_duplex=vde_sat_half_duplex,
            rac_link_id=vde_sat_rac_link_id,
        ),
    )
