"""Antenna gain patterns (Tables 14 & 56) and VDE-SAT downlink PFD mask (§ A1-2.1, Tables 57–58)."""

from __future__ import annotations

import math
from typing import overload

import numpy as np

from vdes_sim.core.constants import (
    LEO_DEFAULT_ALTITUDE_KM,
    SAT_ANTENNA_GAIN_TABLE_56,
    SHIP_ANTENNA_GAIN_TABLE_14,
)
from vdes_sim.phy.geometry import leo_slant_range_km

_SHIP_ELEV_XP = np.array([row[0] for row in SHIP_ANTENNA_GAIN_TABLE_14], dtype=np.float64)
_SHIP_GAIN_FP = np.array([row[1] for row in SHIP_ANTENNA_GAIN_TABLE_14], dtype=np.float64)

_SAT_ELEV_XP = np.array([row[0] for row in SAT_ANTENNA_GAIN_TABLE_56], dtype=np.float64)
_SAT_GAIN_FP = np.array([row[1] for row in SAT_ANTENNA_GAIN_TABLE_56], dtype=np.float64)

_FOUR_PI_DB: float = 10.0 * math.log10(4.0 * math.pi)


@overload
def ship_antenna_gain_dbi(elevation_deg: float) -> float: ...


@overload
def ship_antenna_gain_dbi(elevation_deg: np.ndarray) -> np.ndarray: ...


def ship_antenna_gain_dbi(elevation_deg: float | np.ndarray) -> float | np.ndarray:
    """Linearly interpolate shipborne VDES antenna gain vs elevation angle (M.2092-2 Table 14)."""
    is_scalar = np.ndim(elevation_deg) == 0
    clipped = np.clip(np.asarray(elevation_deg, dtype=np.float64), 0.0, 90.0)
    gain = np.interp(clipped, _SHIP_ELEV_XP, _SHIP_GAIN_FP)
    if is_scalar:
        return float(gain)
    return gain


@overload
def sat_antenna_gain_dbi(elevation_deg: float) -> float: ...


@overload
def sat_antenna_gain_dbi(elevation_deg: np.ndarray) -> np.ndarray: ...


def sat_antenna_gain_dbi(elevation_deg: float | np.ndarray) -> float | np.ndarray:
    """Linearly interpolate satellite 3-element Yagi antenna gain vs ship elevation (M.2092-2 Table 56)."""
    is_scalar = np.ndim(elevation_deg) == 0
    clipped = np.clip(np.asarray(elevation_deg, dtype=np.float64), 0.0, 90.0)
    gain = np.interp(clipped, _SAT_ELEV_XP, _SAT_GAIN_FP)
    if is_scalar:
        return float(gain)
    return gain


@overload
def pfd_mask_dbw_m2_4khz(elevation_deg: float) -> float: ...


@overload
def pfd_mask_dbw_m2_4khz(elevation_deg: np.ndarray) -> np.ndarray: ...


def pfd_mask_dbw_m2_4khz(elevation_deg: float | np.ndarray) -> float | np.ndarray:
    """Compute VDE-SAT downlink PFD mask in dB(W/(m^2 * 4 kHz)) (ITU-R M.2092-2 § A1-2.1).

    Piecewise definition:
    - 0  <= theta < 45 : -149.0 + 0.16 * theta
    - 45 <= theta < 60 : -142.0 + 0.53 * (theta - 45.0)
    - 60 <= theta <= 90: -134.0 + 0.10 * (theta - 60.0)
    """
    is_scalar = np.ndim(elevation_deg) == 0
    theta = np.clip(np.asarray(elevation_deg, dtype=np.float64), 0.0, 90.0)
    pfd = np.where(
        theta < 45.0,
        -149.0 + 0.16 * theta,
        np.where(
            theta < 60.0,
            -142.0 + 0.53 * (theta - 45.0),
            -134.0 + 0.10 * (theta - 60.0),
        ),
    )
    if is_scalar:
        return float(pfd)
    return pfd


@overload
def max_sat_eirp_dbw(
    elevation_deg: float,
    bandwidth_khz: float = 50.0,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
) -> float: ...


@overload
def max_sat_eirp_dbw(
    elevation_deg: np.ndarray,
    bandwidth_khz: float = 50.0,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
) -> np.ndarray: ...


def max_sat_eirp_dbw(
    elevation_deg: float | np.ndarray,
    bandwidth_khz: float = 50.0,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
) -> float | np.ndarray:
    """Compute maximum permitted satellite downlink EIRP (dBW) under PFD mask (M.2092-2 Table 57)."""
    if bandwidth_khz <= 0.0:
        raise ValueError(f"bandwidth_khz must be > 0, got {bandwidth_khz}")
    is_scalar = np.ndim(elevation_deg) == 0
    theta = np.asarray(elevation_deg, dtype=np.float64)
    pfd_4k = pfd_mask_dbw_m2_4khz(theta)
    slant_m = leo_slant_range_km(theta, altitude_km=altitude_km) * 1000.0
    max_eirp_4k = pfd_4k + _FOUR_PI_DB + 20.0 * np.log10(slant_m)
    max_eirp_bw = max_eirp_4k + 10.0 * math.log10(bandwidth_khz / 4.0)
    if is_scalar:
        return float(max_eirp_bw)
    return max_eirp_bw


def clamp_sat_eirp_to_pfd(
    raw_eirp_dbw: float,
    elevation_deg: float,
    bandwidth_khz: float = 50.0,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
) -> tuple[float, float]:
    """Clamp satellite EIRP to PFD mask and return (clamped_eirp_dbw, margin_to_mask_db).

    Positive margin_to_mask_db indicates compliance headroom (M.2092-2 Table 58).
    Negative margin_to_mask_db indicates raw_eirp_dbw exceeded the PFD mask and was clamped.
    """
    limit = max_sat_eirp_dbw(elevation_deg, bandwidth_khz=bandwidth_khz, altitude_km=altitude_km)
    margin = limit - raw_eirp_dbw
    clamped = min(raw_eirp_dbw, limit)
    return clamped, margin
