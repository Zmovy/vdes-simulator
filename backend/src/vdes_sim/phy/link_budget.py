"""Terrestrial & satellite RF link budget models (M.2092-2 Tables 59 & 61, § A2-1.2.8 CQI)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import overload

import numpy as np

from vdes_sim.core.constants import (
    BOLTZMANN_K,
    LEO_DEFAULT_ALTITUDE_KM,
    POLARIZATION_LOSS_DB,
    SAT_DEFAULT_TX_POWER_42KHZ_TABLE59_DBW,
    SAT_FEED_LOSS_DB,
    SAT_NOISE_TEMP_K,
    SAT_REF_LINK_BUDGET_FREQ_MHZ,
    SHIP_N0_PLUS_I0_DBM_HZ,
    SHIP_NOISE_TEMP_K,
    SHIP_TERRESTRIAL_ANTENNA_GAIN_DBI,
    SPEED_OF_LIGHT_MPS,
)
from vdes_sim.phy.antenna_pfd import (
    clamp_sat_eirp_to_pfd,
    sat_antenna_gain_dbi,
    ship_antenna_gain_dbi,
)
from vdes_sim.phy.geometry import leo_slant_range_km, radio_horizon_km
from vdes_sim.plugins.base import DEFAULT_PLUGIN_REGISTRY, BasePropagationModel


@overload
def fspl_db(distance_km: float, freq_mhz: float) -> float: ...


@overload
def fspl_db(distance_km: np.ndarray, freq_mhz: float) -> np.ndarray: ...


def fspl_db(distance_km: float | np.ndarray, freq_mhz: float) -> float | np.ndarray:
    """Compute exact Free-Space Path Loss (FSPL) in dB: 20*log10(4*pi*d*f/c)."""
    is_scalar = np.ndim(distance_km) == 0
    d_m = np.maximum(np.asarray(distance_km, dtype=np.float64), 1e-4) * 1000.0
    f_hz = freq_mhz * 1e6
    loss = 20.0 * np.log10(4.0 * math.pi * d_m * f_hz / SPEED_OF_LIGHT_MPS)
    if is_scalar:
        return float(loss)
    return loss


@overload
def terrestrial_path_loss_db(
    distance_km: float,
    freq_mhz: float,
    h_tx_m: float = 15.0,
    h_rx_m: float = 15.0,
    model: str = "maritime_two_ray",
) -> float: ...


@overload
def terrestrial_path_loss_db(
    distance_km: np.ndarray,
    freq_mhz: float,
    h_tx_m: float = 15.0,
    h_rx_m: float = 15.0,
    model: str = "maritime_two_ray",
) -> np.ndarray: ...


def terrestrial_path_loss_db(
    distance_km: float | np.ndarray,
    freq_mhz: float,
    h_tx_m: float = 15.0,
    h_rx_m: float = 15.0,
    model: str = "maritime_two_ray",
) -> float | np.ndarray:
    """Compute terrestrial maritime VHF path loss in dB.

    Supported models:
    - "fspl": Free-space path loss only.
    - "maritime_two_ray": FSPL within near-field breakpoint transitioning smoothly to
      sea-surface two-ray (40*log10(d)) plus beyond-radio-horizon diffraction attenuation,
      matching typical 20–50 NM maritime VHF coverage (M.2092-2 § A4-3.1).
    """
    is_scalar = np.ndim(distance_km) == 0
    d_km = np.maximum(np.asarray(distance_km, dtype=np.float64), 1e-4)
    loss_fspl = fspl_db(d_km, freq_mhz)

    if model == "fspl":
        return float(loss_fspl) if is_scalar else loss_fspl
    if model != "maritime_two_ray":
        raise ValueError(f"Unknown terrestrial propagation model: {model}")

    # Plane-earth two-ray asymptote: L_2ray = 40*log10(d_m) - 20*log10(h_tx * h_rx)
    h_prod = max(1.0, h_tx_m * h_rx_m)
    d_m = d_km * 1000.0
    loss_two_ray = 40.0 * np.log10(d_m) - 20.0 * math.log10(h_prod)

    # Take dominant regime between FSPL and two-ray ground/sea reflection
    base_loss = np.maximum(loss_fspl, loss_two_ray)

    # Beyond radio line-of-sight smooth-earth diffraction excess attenuation (~0.6 dB/km)
    rlos_km = radio_horizon_km(h_tx_m, h_rx_m)
    beyond_km = np.maximum(0.0, d_km - rlos_km)
    diffraction_excess_db = 0.6 * beyond_km

    total = base_loss + diffraction_excess_db
    return float(total) if is_scalar else total


class MaritimeTwoRayModel(BasePropagationModel):
    """Pluggable maritime two-ray + beyond-horizon diffraction propagation model."""

    def path_loss_db(
        self,
        distance_km: float,
        freq_mhz: float,
        *,
        h_tx_m: float = 15.0,
        h_rx_m: float = 15.0,
        elevation_deg: float | None = None,
    ) -> float:
        return terrestrial_path_loss_db(
            distance_km, freq_mhz, h_tx_m=h_tx_m, h_rx_m=h_rx_m, model="maritime_two_ray"
        )


class FreeSpaceLeoModel(BasePropagationModel):
    """Pluggable LEO satellite free-space + polarization loss propagation model."""

    def __init__(self, polarization_loss_db: float = POLARIZATION_LOSS_DB) -> None:
        self.polarization_loss_db = polarization_loss_db

    def path_loss_db(
        self,
        distance_km: float,
        freq_mhz: float,
        *,
        h_tx_m: float = 15.0,
        h_rx_m: float = 15.0,
        elevation_deg: float | None = None,
    ) -> float:
        return fspl_db(distance_km, freq_mhz) + self.polarization_loss_db


DEFAULT_PLUGIN_REGISTRY.register("propagation", "maritime_two_ray", MaritimeTwoRayModel, overwrite=True)
DEFAULT_PLUGIN_REGISTRY.register("propagation", "free_space_leo", FreeSpaceLeoModel, overwrite=True)


@dataclass(frozen=True, slots=True)
class SatelliteDownlinkBudgetResult:
    """VDE-SAT downlink link budget breakdown matching ITU-R M.2092-2 Table 59."""

    elevation_deg: float
    slant_range_km: float
    sat_antenna_gain_dbi: float
    sat_eirp_dbw: float
    pfd_margin_db: float
    path_loss_db: float
    polarization_loss_db: float
    ship_antenna_gain_dbi: float
    rx_power_dbm: float
    c_n0_db_hz: float
    c_n0_i0_db_hz: float


def compute_sat_downlink_budget(
    elevation_deg: float,
    *,
    sat_tx_power_dbw: float = SAT_DEFAULT_TX_POWER_42KHZ_TABLE59_DBW,
    freq_mhz: float = SAT_REF_LINK_BUDGET_FREQ_MHZ,
    channel_bw_khz: float = 50.0,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
    ship_noise_temp_k: float = SHIP_NOISE_TEMP_K,
    ship_n0_plus_i0_dbm_hz: float = SHIP_N0_PLUS_I0_DBM_HZ,
    polarization_loss_db: float = POLARIZATION_LOSS_DB,
    enforce_pfd_mask: bool = True,
    fading_loss_db: float = 0.0,
) -> SatelliteDownlinkBudgetResult:
    """Compute VDE-SAT downlink link budget vs elevation angle (ITU-R M.2092-2 Table 59)."""
    slant_km = leo_slant_range_km(elevation_deg, altitude_km=altitude_km)
    g_sat = sat_antenna_gain_dbi(elevation_deg)
    g_ship = ship_antenna_gain_dbi(elevation_deg)
    raw_eirp_dbw = sat_tx_power_dbw + g_sat

    clamped_eirp_dbw, pfd_margin = clamp_sat_eirp_to_pfd(
        raw_eirp_dbw, elevation_deg, bandwidth_khz=channel_bw_khz, altitude_km=altitude_km
    )
    eff_eirp_dbw = clamped_eirp_dbw if enforce_pfd_mask else raw_eirp_dbw

    pl_db = fspl_db(slant_km, freq_mhz)
    rx_power_dbm = (
        eff_eirp_dbw + 30.0 - pl_db - polarization_loss_db - fading_loss_db + g_ship
    )

    n0_dbm_hz = 10.0 * math.log10(BOLTZMANN_K * ship_noise_temp_k) + 30.0
    c_n0 = rx_power_dbm - n0_dbm_hz
    c_n0_i0 = rx_power_dbm - ship_n0_plus_i0_dbm_hz

    return SatelliteDownlinkBudgetResult(
        elevation_deg=elevation_deg,
        slant_range_km=slant_km,
        sat_antenna_gain_dbi=g_sat,
        sat_eirp_dbw=eff_eirp_dbw,
        pfd_margin_db=pfd_margin,
        path_loss_db=pl_db,
        polarization_loss_db=polarization_loss_db,
        ship_antenna_gain_dbi=g_ship,
        rx_power_dbm=rx_power_dbm,
        c_n0_db_hz=c_n0,
        c_n0_i0_db_hz=c_n0_i0,
    )


@dataclass(frozen=True, slots=True)
class SatelliteUplinkBudgetResult:
    """VDE-SAT uplink link budget breakdown matching ITU-R M.2092-2 Table 61."""

    elevation_deg: float
    slant_range_km: float
    ship_antenna_gain_dbi: float
    ship_eirp_dbw: float
    path_loss_db: float
    polarization_loss_db: float
    sat_antenna_gain_dbi: float
    sat_feed_loss_db: float
    rx_power_dbw: float
    rx_power_dbm: float
    c_n0_db_hz: float
    c_n0_i0_db_hz: float


def compute_sat_uplink_budget(
    elevation_deg: float,
    *,
    ship_tx_power_w: float = 6.0,
    freq_mhz: float = SAT_REF_LINK_BUDGET_FREQ_MHZ,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
    sat_noise_temp_k: float = SAT_NOISE_TEMP_K,
    sat_feed_loss_db: float = SAT_FEED_LOSS_DB,
    polarization_loss_db: float = POLARIZATION_LOSS_DB,
    external_i0_dbw_hz: float | None = None,
    fading_loss_db: float = 0.0,
) -> SatelliteUplinkBudgetResult:
    """Compute VDE-SAT uplink link budget vs elevation angle (ITU-R M.2092-2 Tables 60 & 61)."""
    if ship_tx_power_w <= 0.0:
        raise ValueError(f"ship_tx_power_w must be > 0, got {ship_tx_power_w}")
    slant_km = leo_slant_range_km(elevation_deg, altitude_km=altitude_km)
    g_ship = ship_antenna_gain_dbi(elevation_deg)
    g_sat = sat_antenna_gain_dbi(elevation_deg)

    ship_tx_dbw = 10.0 * math.log10(ship_tx_power_w)
    ship_eirp_dbw = ship_tx_dbw + g_ship
    pl_db = fspl_db(slant_km, freq_mhz)

    # Table 61 includes satellite 1.0 dB feed loss in carrier level at LNA
    rx_power_dbw = (
        ship_eirp_dbw - polarization_loss_db - pl_db - fading_loss_db + g_sat - sat_feed_loss_db
    )
    rx_power_dbm = rx_power_dbw + 30.0

    n0_dbw_hz = 10.0 * math.log10(BOLTZMANN_K * sat_noise_temp_k)
    c_n0 = rx_power_dbw - n0_dbw_hz

    if external_i0_dbw_hz is not None:
        n0_lin = 10.0 ** (n0_dbw_hz / 10.0)
        i0_lin = 10.0 ** (external_i0_dbw_hz / 10.0)
        n0_i0_dbw_hz = 10.0 * math.log10(n0_lin + i0_lin)
        c_n0_i0 = rx_power_dbw - n0_i0_dbw_hz
    else:
        c_n0_i0 = c_n0

    return SatelliteUplinkBudgetResult(
        elevation_deg=elevation_deg,
        slant_range_km=slant_km,
        ship_antenna_gain_dbi=g_ship,
        ship_eirp_dbw=ship_eirp_dbw,
        path_loss_db=pl_db,
        polarization_loss_db=polarization_loss_db,
        sat_antenna_gain_dbi=g_sat,
        sat_feed_loss_db=sat_feed_loss_db,
        rx_power_dbw=rx_power_dbw,
        rx_power_dbm=rx_power_dbm,
        c_n0_db_hz=c_n0,
        c_n0_i0_db_hz=c_n0_i0,
    )


def compute_terrestrial_rx_power_dbm(
    tx_power_w: float,
    distance_km: float,
    freq_mhz: float,
    *,
    h_tx_m: float = 15.0,
    h_rx_m: float = 15.0,
    g_tx_dbi: float = SHIP_TERRESTRIAL_ANTENNA_GAIN_DBI,
    g_rx_dbi: float = SHIP_TERRESTRIAL_ANTENNA_GAIN_DBI,
    model: str = "maritime_two_ray",
    fading_loss_db: float = 0.0,
) -> float:
    """Compute terrestrial received power in dBm for AIS / ASM / VDE-TER links."""
    if tx_power_w <= 0.0:
        raise ValueError(f"tx_power_w must be > 0, got {tx_power_w}")
    tx_dbm = 10.0 * math.log10(tx_power_w) + 30.0
    pl_db = terrestrial_path_loss_db(distance_km, freq_mhz, h_tx_m=h_tx_m, h_rx_m=h_rx_m, model=model)
    return tx_dbm + g_tx_dbi + g_rx_dbi - pl_db - fading_loss_db


@overload
def sinr_to_cqi(sinr_db: float) -> int: ...


@overload
def sinr_to_cqi(sinr_db: np.ndarray) -> np.ndarray: ...


def sinr_to_cqi(sinr_db: float | np.ndarray) -> int | np.ndarray:
    """Convert estimated SINR (dB) to 1-byte CQI integer in [0, 255] (M.2092-2 § A2-1.2.8).

    CQI = clip(round(40 + 4 * SINR_dB), 0, 255), precision 0.25 dB over [-10.0, +53.75] dB.
    """
    is_scalar = np.ndim(sinr_db) == 0
    raw = np.rint(40.0 + 4.0 * np.asarray(sinr_db, dtype=np.float64))
    clipped = np.clip(raw, 0, 255).astype(np.int64)
    if is_scalar:
        return int(clipped)
    return clipped


@overload
def cqi_to_sinr_db(cqi: int) -> float: ...


@overload
def cqi_to_sinr_db(cqi: np.ndarray) -> np.ndarray: ...


def cqi_to_sinr_db(cqi: int | np.ndarray) -> float | np.ndarray:
    """Inverse CQI -> SINR (dB) conversion (M.2092-2 § A2-1.2.8)."""
    is_scalar = np.ndim(cqi) == 0
    clipped = np.clip(np.asarray(cqi, dtype=np.float64), 0.0, 255.0)
    sinr = (clipped - 40.0) / 4.0
    if is_scalar:
        return float(sinr)
    return sinr


def sinr_to_c_n0_i0(sinr_db: float, symbol_rate_ksps: float) -> float:
    """Convert SINR (dB) to C/(N0+I0) (dB-Hz) using symbol rate Rs (M.2092-2 § A2-1.2.8)."""
    if symbol_rate_ksps <= 0.0:
        raise ValueError("symbol_rate_ksps must be > 0")
    return sinr_db + 10.0 * math.log10(symbol_rate_ksps * 1000.0)


def c_n0_i0_to_sinr(c_n0_i0_db_hz: float, symbol_rate_ksps: float) -> float:
    """Convert C/(N0+I0) (dB-Hz) to SINR (dB) using symbol rate Rs (M.2092-2 § A2-1.2.8)."""
    if symbol_rate_ksps <= 0.0:
        raise ValueError("symbol_rate_ksps must be > 0")
    return c_n0_i0_db_hz - 10.0 * math.log10(symbol_rate_ksps * 1000.0)
