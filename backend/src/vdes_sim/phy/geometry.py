"""Geodetic WGS-84 Haversine distance, radio horizon, and 600 km LEO orbital geometry."""

from __future__ import annotations

import math
from typing import overload

import numpy as np

from vdes_sim.core.constants import (
    EARTH_RADIUS_KM,
    LEO_DEFAULT_ALTITUDE_KM,
    LEO_DEFAULT_ORBITAL_SPEED_KMS,
    NAUTICAL_MILE_KM,
    RADIO_HORIZON_K_FACTOR,
    SPEED_OF_LIGHT_MPS,
)
from vdes_sim.core.types import GeoPoint


def haversine_distance_km(p1: GeoPoint, p2: GeoPoint) -> float:
    """Compute great-circle surface distance between two WGS-84 points in km."""
    lat1 = math.radians(p1.lat_deg)
    lat2 = math.radians(p2.lat_deg)
    dlat = lat2 - lat1
    dlon = math.radians(p2.lon_deg - p1.lon_deg)
    a = math.sin(dlat / 2.0) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def haversine_distance_nm(p1: GeoPoint, p2: GeoPoint) -> float:
    """Compute great-circle surface distance between two points in nautical miles (1 NM = 1.852 km)."""
    return haversine_distance_km(p1, p2) / NAUTICAL_MILE_KM


def haversine_distance_matrix_km(
    lats1_deg: np.ndarray,
    lons1_deg: np.ndarray,
    lats2_deg: np.ndarray,
    lons2_deg: np.ndarray,
) -> np.ndarray:
    """Vectorized pairwise great-circle distance matrix of shape (len(lats1), len(lats2)) in km."""
    lat1 = np.radians(np.asarray(lats1_deg, dtype=np.float64))[:, np.newaxis]
    lon1 = np.radians(np.asarray(lons1_deg, dtype=np.float64))[:, np.newaxis]
    lat2 = np.radians(np.asarray(lats2_deg, dtype=np.float64))[np.newaxis, :]
    lon2 = np.radians(np.asarray(lons2_deg, dtype=np.float64))[np.newaxis, :]

    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2.0) ** 2
    a = np.clip(a, 0.0, 1.0)
    c = 2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def radio_horizon_km(
    h_tx_m: float,
    h_rx_m: float,
    k_factor: float = RADIO_HORIZON_K_FACTOR,
) -> float:
    """Compute VHF radio line-of-sight horizon in km (k = 4/3 effective Earth radius).

    d_RLOS = sqrt(2 * k * R_E) * (sqrt(h_tx) + sqrt(h_rx)) ~= 4.12 * (sqrt(h_tx_m) + sqrt(h_rx_m)) km.
    """
    if h_tx_m < 0.0 or h_rx_m < 0.0:
        raise ValueError("Antenna heights must be non-negative")
    coeff = math.sqrt(2.0 * k_factor * EARTH_RADIUS_KM / 1000.0)
    return coeff * (math.sqrt(h_tx_m) + math.sqrt(h_rx_m))


@overload
def leo_slant_range_km(
    elevation_deg: float,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
    earth_radius_km: float = EARTH_RADIUS_KM,
) -> float: ...


@overload
def leo_slant_range_km(
    elevation_deg: np.ndarray,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
    earth_radius_km: float = EARTH_RADIUS_KM,
) -> np.ndarray: ...


def leo_slant_range_km(
    elevation_deg: float | np.ndarray,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
    earth_radius_km: float = EARTH_RADIUS_KM,
) -> float | np.ndarray:
    """Compute satellite-to-surface slant range in km from elevation angle (ITU-R M.2092-2 § A5-2.1.1).

    d(theta) = sqrt((R_E * sin(theta))^2 + 2*R_E*h + h^2) - R_E * sin(theta).
    """
    is_scalar = np.ndim(elevation_deg) == 0
    theta_rad = np.radians(np.asarray(elevation_deg, dtype=np.float64))
    re_sin = earth_radius_km * np.sin(theta_rad)
    slant = np.sqrt(re_sin**2 + 2.0 * earth_radius_km * altitude_km + altitude_km**2) - re_sin
    if is_scalar:
        return float(slant)
    return slant


def leo_elevation_and_slant_range(
    vessel: GeoPoint,
    sat_subpoint: GeoPoint,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
    earth_radius_km: float = EARTH_RADIUS_KM,
) -> tuple[float, float, float]:
    """Compute (elevation_deg, slant_range_km, nadir_angle_deg) from vessel and sub-satellite point."""
    surface_dist_km = haversine_distance_km(vessel, sat_subpoint)
    psi = surface_dist_km / earth_radius_km  # Earth central angle (rad)
    r_sat = earth_radius_km + altitude_km

    slant_sq = earth_radius_km**2 + r_sat**2 - 2.0 * earth_radius_km * r_sat * math.cos(psi)
    slant_km = math.sqrt(max(0.0, slant_sq))

    if psi == 0.0:
        return 90.0, altitude_km, 0.0

    elev_rad = math.atan2(r_sat * math.cos(psi) - earth_radius_km, r_sat * math.sin(psi))
    elev_deg = math.degrees(elev_rad)

    # Nadir offset angle alpha = arcsin((R_E / (R_E + h)) * cos(theta)) (M.2092-2 Table 56)
    sin_nadir = min(1.0, max(-1.0, (earth_radius_km / r_sat) * math.cos(elev_rad)))
    nadir_deg = math.degrees(math.asin(sin_nadir))
    return elev_deg, slant_km, nadir_deg


@overload
def propagation_delay_ms(distance_km: float) -> float: ...


@overload
def propagation_delay_ms(distance_km: np.ndarray) -> np.ndarray: ...


def propagation_delay_ms(distance_km: float | np.ndarray) -> float | np.ndarray:
    """Compute free-space electromagnetic propagation delay in milliseconds."""
    is_scalar = np.ndim(distance_km) == 0
    delay = (np.asarray(distance_km, dtype=np.float64) * 1000.0 / SPEED_OF_LIGHT_MPS) * 1000.0
    if is_scalar:
        return float(delay)
    return delay


def leo_max_doppler_hz(
    freq_mhz: float,
    elevation_deg: float,
    orbital_speed_kms: float = LEO_DEFAULT_ORBITAL_SPEED_KMS,
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM,
    earth_radius_km: float = EARTH_RADIUS_KM,
) -> float:
    """Estimate maximum Doppler frequency shift magnitude (Hz) at given elevation (M.2092-2 § A5-2.1.2)."""
    theta_rad = math.radians(max(0.0, min(90.0, elevation_deg)))
    v_radial_mps = orbital_speed_kms * 1000.0 * (
        earth_radius_km / (earth_radius_km + altitude_km)
    ) * math.cos(theta_rad)
    return abs((v_radial_mps / SPEED_OF_LIGHT_MPS) * (freq_mhz * 1e6))
