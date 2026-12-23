"""Normative constants and standard tables from ITU-R M.2092-2 (02/2026) and M.1371-6 (02/2026).

Every protocol constant and table entry explicitly cites its normative ITU-R clause or table.
"""

from __future__ import annotations

from dataclasses import dataclass

from vdes_sim.core.types import ChannelId, SubsystemType

# =============================================================================
# 1. Global UTC Synchronized Timebase & Physical Constants
# =============================================================================

# ITU-R M.1371-6 § A2-3.1.2, § A2-3.1.4; ITU-R M.2092-2 § A2-1.2.2
FRAME_DURATION_S: float = 60.0
SLOTS_PER_FRAME: int = 2250
SLOT_DURATION_S: float = FRAME_DURATION_S / SLOTS_PER_FRAME  # 26.666666... ms
SLOT_DURATION_MS: float = SLOT_DURATION_S * 1000.0

# Timing accuracy limits:
# ITU-R M.1371-6 § A2-3.2.2.8.3; ITU-R M.2092-2 § A2-1.2.1.3
AIS_MOBILE_TIMING_ACCURACY_US: float = 104.0
AIS_BASE_TIMING_ACCURACY_US: float = 52.0
VDES_TIMING_ACCURACY_US: float = 100.0
AIS_CHANNEL_SWITCH_TIME_MS: float = 25.0  # ITU-R M.1371-6 § A2-2.11.1

# Physical & geodetic constants (ITU-R M.1371-6 Table 1 Note 4; M.2092-2 § A5-2.1)
NAUTICAL_MILE_M: float = 1852.0
NAUTICAL_MILE_KM: float = 1.852
KNOT_TO_MPS: float = NAUTICAL_MILE_M / 3600.0
SPEED_OF_LIGHT_MPS: float = 299_792_458.0
BOLTZMANN_K: float = 1.380649e-23  # J/K
EARTH_RADIUS_KM: float = 6371.0
RADIO_HORIZON_K_FACTOR: float = 4.0 / 3.0

# 600 km LEO reference orbit parameters (ITU-R M.2092-2 § A5-1, § A5-2.1.1, § A5-2.1.2)
LEO_DEFAULT_ALTITUDE_KM: float = 600.0
LEO_MAX_TIMING_RANGE_KM: float = 3000.0
LEO_DEFAULT_ORBITAL_SPEED_KMS: float = 8.0
LEO_MAX_DOPPLER_HZ: float = 4000.0
SAT_DOWNLINK_PRECOMPENSATION_MS: float = 2.0  # ITU-R M.2092-2 § A5-2.1.1
POLARIZATION_LOSS_DB: float = 3.0  # ITU-R M.2092-2 Tables 59 & 61

# =============================================================================
# 2. Noise Floors, Antenna Gain Tables & Satellite TX Reference Power
# =============================================================================

# Ship receiver noise figure calculations (ITU-R M.2092-2 Table 12 & § A5-2.2.3)
SHIP_ANTENNA_NOISE_TEMP_K: float = 245.0
SHIP_LNA_NOISE_FIGURE_DB: float = 6.0
SHIP_NOISE_TEMP_K: float = 1058.8  # 30.2 dBK
SHIP_N0_DBM_HZ: float = -168.4  # Nominal intrinsic N0 (exact kT = -168.35 dBm/Hz)
SHIP_N0_PLUS_I0_DBM_HZ: float = -161.0  # IEC 61993 shipborne EMI benchmark (-114 dBm in 50 kHz)
SHIP_TERRESTRIAL_ANTENNA_GAIN_DBI: float = 2.0  # ITU-R M.2092-2 § A2-1.2.10

# Satellite receiver system noise temperature (ITU-R M.2092-2 Table 60)
SAT_ANTENNA_NOISE_TEMP_K: float = 200.0
SAT_FEED_LOSS_DB: float = 1.0
SAT_LNA_NOISE_FIGURE_DB: float = 2.0
SAT_NOISE_TEMP_K: float = 374.7  # 25.7 dBK
SAT_N0_DBW_HZ: float = -202.9
SAT_N0_DBM_HZ: float = -172.9

# Satellite nominal downlink RF transmit power:
# ITU-R M.2092-2 § A5-2.2.1 Table 58 (-9.4 dBW in 50 kHz for PFD mask compliance)
# ITU-R M.2092-2 § A5-2.2.3 Table 59 (-10.2 dBW in 42 kHz signal bandwidth within 50 kHz channel)
SAT_DEFAULT_TX_POWER_50KHZ_TABLE58_DBW: float = -9.4
SAT_DEFAULT_TX_POWER_42KHZ_TABLE59_DBW: float = -10.2
SAT_REF_LINK_BUDGET_FREQ_MHZ: float = 161.9125  # ITU-R M.2092-2 § A5-2.2.3, § A5-2.3.1.2

# Ship antenna gain vs elevation angle (degrees, dBi) — ITU-R M.2092-2 Table 14
SHIP_ANTENNA_GAIN_TABLE_14: tuple[tuple[float, float], ...] = (
    (0.0, 3.0),
    (10.0, 3.0),
    (20.0, 2.5),
    (30.0, 1.0),
    (40.0, 0.0),
    (50.0, -1.5),
    (60.0, -3.0),
    (70.0, -4.0),
    (80.0, -10.0),
    (90.0, -20.0),
)

# Satellite 3-element circularly polarized Yagi gain vs ship elevation angle — ITU-R M.2092-2 Table 56
SAT_ANTENNA_GAIN_TABLE_56: tuple[tuple[float, float], ...] = (
    (0.0, 8.0),
    (10.0, 8.0),
    (20.0, 8.0),
    (30.0, 7.8),
    (40.0, 6.9),
    (50.0, 5.5),
    (60.0, 3.6),
    (70.0, 0.7),
    (80.0, -2.2),
    (90.0, -5.5),
)

# =============================================================================
# 3. VHF Maritime Mobile Band Channel Plan (RR Appendix 18)
# =============================================================================


@dataclass(frozen=True, slots=True)
class ChannelSpec:
    """RF specification for a VHF maritime mobile channel."""

    channel_id: ChannelId
    rr_channel: str
    subsystem: SubsystemType
    center_freq_mhz: float
    bandwidth_khz: float
    description: str
    standard_ref: str


# ITU-R M.1371-6 § A1-5, Table 3; ITU-R M.2092-2 § A1-2.3, Table 15, § A4-4.14, Table 64
# Note: For Pair E UL channel 1224, Table 64 & RR Appendix 18 specify 157.2125 MHz
# (resolving the 157.2625 MHz typographical error in M.2092-2 Table 69 Field 3).
CHANNEL_SPECS: dict[ChannelId, ChannelSpec] = {
    ChannelId.AIS1: ChannelSpec(
        ChannelId.AIS1, "87B (2087)", SubsystemType.AIS, 161.9750, 25.0,
        "AIS channel 1 (ship/shore/sat RX)", "M.1371-6 § A1-5, Table 3",
    ),
    ChannelId.AIS2: ChannelSpec(
        ChannelId.AIS2, "88B (2088)", SubsystemType.AIS, 162.0250, 25.0,
        "AIS channel 2 (ship/shore/sat RX)", "M.1371-6 § A1-5, Table 3",
    ),
    ChannelId.CH75: ChannelSpec(
        ChannelId.CH75, "75", SubsystemType.AIS, 156.7750, 25.0,
        "AIS long-range satellite uplink Msg 27", "M.1371-6 § A1-5, Annex 3",
    ),
    ChannelId.CH76: ChannelSpec(
        ChannelId.CH76, "76", SubsystemType.AIS, 156.8250, 25.0,
        "AIS long-range satellite uplink Msg 27", "M.1371-6 § A1-5, Annex 3",
    ),
    ChannelId.ASM1: ChannelSpec(
        ChannelId.ASM1, "2027", SubsystemType.ASM, 161.9500, 25.0,
        "ASM channel 1 (13.0 kHz signal BW)", "M.2092-2 Table 15",
    ),
    ChannelId.ASM2: ChannelSpec(
        ChannelId.ASM2, "2028", SubsystemType.ASM, 162.0000, 25.0,
        "ASM channel 2 (13.0 kHz signal BW)", "M.2092-2 Table 15",
    ),
    ChannelId.VDE_TER_LOWER: ChannelSpec(
        ChannelId.VDE_TER_LOWER, "1284 (1024+1084+1025+1085)", SubsystemType.VDE_TER, 157.2375, 100.0,
        "VDE-TER Lower Leg (PC0: ship->shore or simplex)", "M.2092-2 § A4-4.14",
    ),
    ChannelId.VDE_TER_UPPER: ChannelSpec(
        ChannelId.VDE_TER_UPPER, "2284 (2024+2084+2025+2085)", SubsystemType.VDE_TER, 161.8375, 100.0,
        "VDE-TER Upper Leg (PC1: shore->ship / ship<->ship)", "M.2092-2 § A4-4.14",
    ),
    ChannelId.VDE_SAT_PAIR_A_UL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_A_UL, "1226", SubsystemType.VDE_SAT, 157.3125, 50.0,
        "VDE-SAT Pair A dedicated UL", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_A_DL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_A_DL, "2226", SubsystemType.VDE_SAT, 161.9125, 50.0,
        "VDE-SAT Pair A dedicated DL", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_B_UL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_B_UL, "2226", SubsystemType.VDE_SAT, 161.9125, 50.0,
        "VDE-SAT Pair B dedicated UL (reversed)", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_B_DL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_B_DL, "1226", SubsystemType.VDE_SAT, 157.3125, 50.0,
        "VDE-SAT Pair B dedicated DL (reversed)", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_C_UL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_C_UL, "1225", SubsystemType.VDE_SAT, 157.2625, 50.0,
        "VDE-SAT Pair C shared UL", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_C_DL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_C_DL, "2284", SubsystemType.VDE_SAT, 161.8375, 100.0,
        "VDE-SAT Pair C shared DL (100 kHz)", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_D_UL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_D_UL, "2225", SubsystemType.VDE_SAT, 161.8625, 50.0,
        "VDE-SAT Pair D shared UL", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_D_DL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_D_DL, "1284", SubsystemType.VDE_SAT, 157.2375, 100.0,
        "VDE-SAT Pair D shared DL (100 kHz)", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_E_UL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_E_UL, "1224", SubsystemType.VDE_SAT, 157.2125, 50.0,
        "VDE-SAT Pair E shared UL (Table 64 authoritative 157.2125 MHz)", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_E_DL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_E_DL, "2225 (150k)", SubsystemType.VDE_SAT, 161.8625, 150.0,
        "VDE-SAT Pair E shared DL (150 kHz)", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_F_UL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_F_UL, "2224", SubsystemType.VDE_SAT, 161.8125, 50.0,
        "VDE-SAT Pair F shared UL", "M.2092-2 Table 64",
    ),
    ChannelId.VDE_SAT_PAIR_F_DL: ChannelSpec(
        ChannelId.VDE_SAT_PAIR_F_DL, "1225 (150k)", SubsystemType.VDE_SAT, 157.2625, 150.0,
        "VDE-SAT Pair F shared DL (150 kHz)", "M.2092-2 Table 64",
    ),
}

# =============================================================================
# 4. AIS Normative Constants (ITU-R M.1371-6)
# =============================================================================

# ITU-R M.1371-6 Tables 3 & 4
AIS_BIT_RATE_BPS: int = 9600
AIS_CHANNEL_BW_KHZ: float = 25.0
AIS_TX_POWER_W: dict[str, float] = {
    "class_a_high": 12.5,
    "class_a_low": 1.0,
    "class_b_so_high": 5.0,
    "class_b_so_low": 1.0,
    "class_b_cs": 2.0,  # ITU-R M.1371-6 Annex 6
}

# ITU-R M.1371-6 Table 7 & Table 36 receiver characteristics
AIS_SENSITIVITY_DBM: float = -107.0
AIS_SENSITIVITY_PER: float = 0.20
AIS_CO_CHANNEL_REJECTION_DB: float = 10.0
AIS_ADJACENT_CHANNEL_SELECTIVITY_DB: float = 70.0
AIS_BLOCKING_DB: float = 86.0

# ITU-R M.1371-6 Table 12 default 1-slot transmission packet structure (256 bits)
AIS_RAMP_UP_BITS: int = 8
AIS_TRAINING_BITS: int = 24
AIS_START_FLAG_BITS: int = 8
AIS_DEFAULT_DATA_BITS: int = 168
AIS_CRC_BITS: int = 16
AIS_END_FLAG_BITS: int = 8
AIS_BUFFER_BITS: int = 24
AIS_PACKET_TOTAL_BITS: int = 256

# ITU-R M.1371-6 Table 21 maximum data bits for multi-slot binary/safety packets
AIS_MULTISLOT_MAX_DATA_BITS: dict[int, int] = {
    1: 136,
    2: 360,
    3: 584,
    4: 808,
    5: 1032,
}

# ITU-R M.1371-6 Table 1 Class A shipborne reporting intervals (seconds)
AIS_CLASS_A_REPORTING_INTERVALS_S: dict[str, float] = {
    "anchored_le_3kn": 180.0,
    "anchored_gt_3kn": 10.0,
    "0_to_14kn": 10.0,
    "0_to_14kn_changing_course": 10.0 / 3.0,  # 3 1/3 s
    "14_to_23kn": 6.0,
    "14_to_23kn_changing_course": 2.0,
    "gt_23kn": 2.0,
}

# ITU-R M.1371-6 Table 2 Class B "SO" reporting intervals: (nominal_s, modified_s)
AIS_CLASS_B_SO_REPORTING_INTERVALS_S: dict[str, tuple[float, float]] = {
    "le_2kn": (180.0, 180.0),
    "2_to_14kn": (30.0, 30.0),
    "14_to_23kn": (15.0, 30.0),
    "14_to_23kn_changing_course": (5.0, 15.0),
    "gt_23kn": (5.0, 15.0),
}

# ITU-R M.1371-6 Table 2 Class B "CS" reporting intervals (seconds)
AIS_CLASS_B_CS_REPORTING_INTERVALS_S: dict[str, float] = {
    "le_2kn": 180.0,
    "2_to_14kn": 30.0,
    "gt_14kn": 15.0,
}

# ITU-R M.1371-6 § A2-5.2.1 RATDMA single-frame slot cap
AIS_RATDMA_MAX_SLOTS_PER_FRAME: int = 20

# =============================================================================
# 5. VDES Link ID Parameter Tables (ITU-R M.2092-2 Tables 7, 8, 9, 10, 11, 34)
# =============================================================================


@dataclass(frozen=True, slots=True)
class LinkIdSpec:
    """Normative physical layer specification for a VDES Link ID."""

    link_id: int
    format_name: str
    subsystem: SubsystemType
    direction: str  # "both", "uplink", or "downlink"
    channel_bw_khz: float
    signal_bw_khz: float
    symbol_rate_ksps: float
    modulation: str
    bits_per_symbol: int
    spreading_factor: int | None
    tx_power_w: float | None
    burst_slots: int
    guard_time_ms: float
    burst_duration_ms: float
    fec_rate: float
    fec_output_bits: int
    fec_output_bytes: int
    crc_bits: int
    es_n0_awgn_db: float | None
    c_n0_i0_threshold_db_hz: float
    sensitivity_1pct_dbm: float | None
    standard_ref: str


LINK_ID_SPECS: dict[int, LinkIdSpec] = {
    # --- ASM Link IDs 1–7 (ITU-R M.2092-2 Table 7, § A2-1.2.5) ---
    1: LinkIdSpec(
        1, "ASM-MCS-1.16-1", SubsystemType.ASM, "both", 16.0, 13.0, 9.6,
        "pi/4-QPSK", 2, None, 12.5, 1, 0.83, 25.8, 1.0, 384, 48, 32,
        11.0, 50.8, None, "M.2092-2 Table 7",
    ),
    2: LinkIdSpec(
        2, "ASM-MCS-1.16-2", SubsystemType.ASM, "both", 16.0, 13.0, 9.6,
        "pi/4-QPSK", 2, None, 12.5, 2, 0.83, 52.5, 1.0, 896, 112, 32,
        11.0, 50.8, None, "M.2092-2 Table 7",
    ),
    3: LinkIdSpec(
        3, "ASM-MCS-1.16-3", SubsystemType.ASM, "both", 16.0, 13.0, 9.6,
        "pi/4-QPSK", 2, None, 12.5, 3, 0.83, 79.2, 1.0, 1408, 176, 32,
        11.0, 50.8, None, "M.2092-2 Table 7",
    ),
    4: LinkIdSpec(
        4, "ASM-MCS-1.16-4", SubsystemType.ASM, "uplink", 16.0, 13.0, 9.6,
        "pi/4-QPSK", 2, None, 12.5, 3, 8.0, 72.0, 0.75, 952, 119, 32,
        4.5, 44.3, None, "M.2092-2 Table 7 (SAT)",
    ),
    5: LinkIdSpec(
        5, "ASM-MCS-1.16-5", SubsystemType.ASM, "both", 16.0, 13.0, 9.6,
        "pi/4-QPSK", 2, None, 12.5, 1, 0.83, 25.8, 0.75, 288, 36, 32,
        5.3, 45.1, None, "M.2092-2 Table 7",
    ),
    6: LinkIdSpec(
        6, "ASM-MCS-1.16-6", SubsystemType.ASM, "both", 16.0, 13.0, 9.6,
        "pi/4-QPSK", 2, None, 12.5, 2, 0.83, 52.5, 0.75, 672, 84, 32,
        5.0, 44.8, None, "M.2092-2 Table 7",
    ),
    7: LinkIdSpec(
        7, "ASM-MCS-1.16-7", SubsystemType.ASM, "both", 16.0, 13.0, 9.6,
        "pi/4-QPSK", 2, None, 12.5, 3, 0.83, 79.2, 0.75, 1056, 132, 32,
        4.8, 44.6, None, "M.2092-2 Table 7",
    ),
    # --- VDE-TER Link IDs 11–19 (ITU-R M.2092-2 Table 8 & Table 34) ---
    11: LinkIdSpec(
        11, "TER-MCS-1.25", SubsystemType.VDE_TER, "both", 25.0, 25.0, 19.2,
        "pi/4-QPSK", 2, None, 12.5, 1, 0.83, 25.8, 0.5, 432, 54, 32,
        1.0, 43.8, -111.0, "M.2092-2 Tables 8 & 34",
    ),
    12: LinkIdSpec(
        12, "TER-MCS-3.25", SubsystemType.VDE_TER, "both", 25.0, 25.0, 19.2,
        "8-PSK", 3, None, 11.0, 1, 0.83, 25.8, 0.75, 972, 121, 32,
        7.9, 50.7, None, "M.2092-2 Table 8",
    ),
    13: LinkIdSpec(
        13, "TER-MCS-5.25", SubsystemType.VDE_TER, "both", 25.0, 25.0, 19.2,
        "16-QAM", 4, None, 6.5, 1, 0.83, 25.8, 0.75, 1296, 162, 32,
        10.2, 53.0, -108.0, "M.2092-2 Tables 8 & 34",
    ),
    14: LinkIdSpec(
        14, "TER-MCS-1.50", SubsystemType.VDE_TER, "both", 50.0, 49.9, 38.4,
        "pi/4-QPSK", 2, None, 12.5, 1, 0.83, 25.8, 0.5, 896, 112, 32,
        1.0, 46.8, -108.0, "M.2092-2 Tables 8 & 34",
    ),
    15: LinkIdSpec(
        15, "TER-MCS-3.50", SubsystemType.VDE_TER, "both", 50.0, 49.9, 38.4,
        "8-PSK", 3, None, 11.0, 1, 0.83, 25.8, 0.75, 2016, 252, 32,
        7.9, 53.7, None, "M.2092-2 Table 8",
    ),
    16: LinkIdSpec(
        16, "TER-MCS-5.50", SubsystemType.VDE_TER, "both", 50.0, 49.9, 38.4,
        "16-QAM", 4, None, 6.5, 1, 0.83, 25.8, 0.75, 2688, 336, 32,
        10.2, 56.0, -105.0, "M.2092-2 Tables 8 & 34",
    ),
    17: LinkIdSpec(
        17, "TER-MCS-1.100", SubsystemType.VDE_TER, "both", 100.0, 99.8, 76.8,
        "pi/4-QPSK", 2, None, 12.5, 1, 0.83, 25.8, 0.5, 1872, 234, 32,
        1.0, 49.9, -105.0, "M.2092-2 Tables 8 & 34",
    ),
    18: LinkIdSpec(
        18, "TER-MCS-3.100", SubsystemType.VDE_TER, "both", 100.0, 99.8, 76.8,
        "8-PSK", 3, None, 11.0, 1, 0.83, 25.8, 0.75, 4032, 504, 32,
        7.9, 56.8, None, "M.2092-2 Table 8",
    ),
    19: LinkIdSpec(
        19, "TER-MCS-5.100", SubsystemType.VDE_TER, "both", 100.0, 99.8, 76.8,
        "16-QAM", 4, None, 6.5, 1, 0.83, 25.8, 0.75, 5616, 702, 32,
        10.2, 59.1, -102.0, "M.2092-2 Tables 8 & 34",
    ),
    # --- VDE-SAT Uplink Link IDs 20–24 (ITU-R M.2092-2 Table 9, § A2-1.2.5) ---
    20: LinkIdSpec(
        20, "SAT-MCS-1.50-2", SubsystemType.VDE_SAT, "uplink", 50.0, 42.0, 2.1,
        "QPSK/CDMA", 2, 16, 12.5, 5, 8.0, 125.3, 0.25, 96, 12, 16,
        -0.9, 32.3, None, "M.2092-2 Table 9",
    ),
    21: LinkIdSpec(
        21, "SAT-MCS-1.50-3", SubsystemType.VDE_SAT, "uplink", 50.0, 42.0, 33.6,
        "pi/4-QPSK", 2, None, 11.0, 1, 8.0, 18.7, 2.0 / 3.0, 736, 92, 32,
        3.9, 49.2, None, "M.2092-2 Table 9",
    ),
    22: LinkIdSpec(
        22, "SAT-MCS-1.50-4", SubsystemType.VDE_SAT, "uplink", 50.0, 42.0, 33.6,
        "pi/4-QPSK", 2, None, 11.0, 3, 8.0, 72.0, 2.0 / 3.0, 3120, 390, 32,
        3.9, 49.2, None, "M.2092-2 Table 9",
    ),
    23: LinkIdSpec(
        23, "SAT-MCS-3.50-2", SubsystemType.VDE_SAT, "uplink", 50.0, 42.0, 33.6,
        "8-PSK", 3, None, 10.0, 3, 8.0, 72.0, 2.0 / 3.0, 4544, 568, 32,
        8.0, 53.3, None, "M.2092-2 Table 9",
    ),
    24: LinkIdSpec(
        24, "SAT-MCS-5.50", SubsystemType.VDE_SAT, "uplink", 50.0, 42.0, 33.6,
        "16-QAM", 4, None, 6.0, 3, 8.0, 72.0, 5.0 / 6.0, 7576, 947, 32,
        12.2, 57.5, None, "M.2092-2 Table 9",
    ),
    # --- VDE-SAT Downlink Long (90-slot) Link IDs 25–29 (ITU-R M.2092-2 Table 10) ---
    25: LinkIdSpec(
        25, "SAT-MCS-0.50-1", SubsystemType.VDE_SAT, "downlink", 50.0, 42.0, 4.2,
        "BPSK/CDMA", 1, 8, None, 90, 8.0, 2392.0, 0.5, 4776, 597, 32,
        -2.0, 34.2, None, "M.2092-2 Table 10",
    ),
    26: LinkIdSpec(
        26, "SAT-MCS-1.50-1", SubsystemType.VDE_SAT, "downlink", 50.0, 42.0, 33.6,
        "pi/4-QPSK", 2, None, None, 90, 8.0, 2392.0, 0.25, 7 * 5456, 7 * 682, 32,
        -2.4, 42.9, None, "M.2092-2 Table 10",
    ),
    27: LinkIdSpec(
        27, "SAT-MCS-3.50-1", SubsystemType.VDE_SAT, "downlink", 50.0, 42.0, 33.6,
        "8-PSK", 3, None, None, 90, 8.0, 2392.0, 0.5, 19 * 6032, 19 * 754, 32,
        5.0, 50.3, None, "M.2092-2 Table 10",
    ),
    28: LinkIdSpec(
        28, "SAT-MCS-0.100", SubsystemType.VDE_SAT, "downlink", 100.0, 90.0, 36.0,
        "BPSK/CDMA", 1, 2, None, 90, 8.0, 2392.0, 0.25, 4 * 5280, 4 * 660, 32,
        -2.0, 40.6, None, "M.2092-2 Table 10",
    ),
    29: LinkIdSpec(
        29, "SAT-MCS-0.150", SubsystemType.VDE_SAT, "downlink", 150.0, 141.0, 56.4,
        "BPSK/CDMA", 1, 2, None, 90, 8.0, 2392.0, 0.25, 6 * 5552, 6 * 694, 32,
        None, 42.5, None, "M.2092-2 Table 10",
    ),
    # --- VDE-SAT Downlink Short (15-slot) Link IDs 32–34 (ITU-R M.2092-2 Table 11) ---
    32: LinkIdSpec(
        32, "SAT-MCS-0.50-2", SubsystemType.VDE_SAT, "downlink", 50.0, 42.0, 4.2,
        "BPSK/CDMA", 1, 8, None, 15, 8.238, 392.0, 0.25, 312, 39, 32,
        -4.5, 31.6, None, "M.2092-2 Table 11",
    ),
    33: LinkIdSpec(
        33, "SAT-MCS-0.50-3", SubsystemType.VDE_SAT, "downlink", 50.0, 42.0, 33.6,
        "BPSK", 1, None, None, 15, 8.0, 392.0, 1.0 / 3.0, 4280, 535, 32,
        -3.6, 41.7, None, "M.2092-2 Table 11",
    ),
    34: LinkIdSpec(
        34, "SAT-MCS-1.50-2", SubsystemType.VDE_SAT, "downlink", 50.0, 42.0, 33.6,
        "pi/4-QPSK", 2, None, None, 15, 8.625, 392.0, 1.0 / 3.0, 2 * 4160, 1040, 32,
        -0.6, 44.7, None, "M.2092-2 Table 11",
    ),
}

# =============================================================================
# 6. Frame/Slotmap Structural Constants for Capacity Analytics
# =============================================================================

# ASM broadcast Message 2 application payload bits per Link ID (ITU-R M.2092-2 Table 28)
# (Header = 4+1+2+6+32+11 = 56 bits; plus 32-bit CRC = 88 bits overhead)
ASM_BROADCAST_APP_DATA_BITS: dict[int, int] = {
    1: 296,
    2: 808,
    3: 1320,
    4: 864,
    5: 200,
    6: 584,
    7: 968,
}

# ASM per-channel rate limiting and quiet time (ITU-R M.2092-2 § A3-5.3, Table 21)
ASM_MAX_NEW_SLOTS_PER_MIN: int = 50
ASM_MAX_RETX_SLOTS_PER_MIN: int = 22
ASM_SELECTION_INTERVAL_SLOTS: int = 235  # ITU-R M.2092-2 Table 19

# VDE-TER default TDMA slotmap parameters (ITU-R M.2092-2 § A4-4.1, Figs. 27-28)
VDE_TER_HEXSLOT_SLOTS: int = 6
VDE_TER_TDMA_FRAME_HEXSLOTS: int = 15
VDE_TER_TDMA_FRAMES_PER_MIN: int = 25
VDE_TER_DATA_TDMA_CHANNELS: int = 5
VDE_TER_DC_SLOTS_PER_TDMA_FRAME: int = 14
VDE_TER_RAC_SLOTS_LOWER_PER_TDMA_FRAME: int = 12
VDE_TER_RAC_SLOTS_UPPER_PER_TDMA_FRAME: int = 6
VDE_TER_FRAG_HEADER_BYTES: int = 14  # ITU-R M.2092-2 Tables 49-51 (plus 4 B CRC-32)

# VDE-SAT default 3-subframe SBB slotmap parameters (ITU-R M.2092-2 Figs. 51-54)
VDE_SAT_SUBFRAME_SLOTS: tuple[int, int, int] = (810, 720, 720)
VDE_SAT_NUM_SUBFRAMES: int = 3
VDE_SAT_DC_90_COUNT_PER_SUBFRAME: int = 4
VDE_SAT_DC_30_COUNT_PER_SUBFRAME: int = 2
VDE_SAT_DC_SLOTS_PER_SUBFRAME: int = 420  # 30 + 4*90 + 30
VDE_SAT_RAC_SLOTS_HALF_DUPLEX_PER_SUBFRAME: int = 179
VDE_SAT_RAC_SLOTS_FULL_DUPLEX_PER_SUBFRAME: int = 180
VDE_SAT_FRAG_HEADER_BYTES: int = 15  # ITU-R M.2092-2 Tables 77-79 (plus 4 B CRC-32)
VDE_SAT_RAC_15MIN_ACCESS_LIMIT: int = 3  # ITU-R M.2092-2 Table 72
