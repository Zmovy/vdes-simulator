"""Simulation entities: Vessels, Shore Stations, and 600 km LEO Satellites."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from vdes_sim.core.constants import (
    EARTH_RADIUS_KM,
    KNOT_TO_MPS,
    LEO_DEFAULT_ALTITUDE_KM,
    SAT_DEFAULT_TX_POWER_42KHZ_TABLE59_DBW,
)
from vdes_sim.core.types import GeoPoint


class VesselClass(str, Enum):
    """AIS/VDES mobile station equipment classes (ITU-R M.1371-6 § A1-2.1.1)."""

    CLASS_A = "class_a"
    CLASS_B_SO = "class_b_so"
    CLASS_B_CS = "class_b_cs"


class NavStatus(str, Enum):
    """AIS navigational status subset affecting dynamic reporting intervals (M.1371-6 Table 1)."""

    UNDER_WAY = "under_way"
    AT_ANCHOR = "at_anchor"
    MOORED = "moored"
    NOT_UNDER_COMMAND = "not_under_command"


def _advance_geopoint(origin: GeoPoint, distance_km: float, bearing_deg: float) -> GeoPoint:
    """Advance a WGS-84 spherical surface point along a great-circle bearing."""
    if distance_km == 0.0:
        return origin

    lat1 = math.radians(origin.lat_deg)
    lon1 = math.radians(origin.lon_deg)
    bearing = math.radians(bearing_deg)
    angular_dist = distance_km / EARTH_RADIUS_KM

    sin_lat1 = math.sin(lat1)
    cos_lat1 = math.cos(lat1)
    sin_ad = math.sin(angular_dist)
    cos_ad = math.cos(angular_dist)

    sin_lat2 = max(-1.0, min(1.0, sin_lat1 * cos_ad + cos_lat1 * sin_ad * math.cos(bearing)))
    lat2 = math.asin(sin_lat2)
    lon2 = lon1 + math.atan2(
        math.sin(bearing) * sin_ad * cos_lat1,
        cos_ad - sin_lat1 * sin_lat2,
    )
    # Normalize longitude into [-180, 180]
    lon2_deg = ((math.degrees(lon2) + 180.0) % 360.0) - 180.0
    lat2_deg = max(-90.0, min(90.0, math.degrees(lat2)))
    return GeoPoint(lat_deg=lat2_deg, lon_deg=lon2_deg, altitude_m=origin.altitude_m)


@dataclass(slots=True)
class VesselNode:
    """Maritime vessel equipped with AIS/VDES transceiver(s)."""

    node_id: int
    mmsi: int
    position: GeoPoint
    sog_knots: float = 10.0
    cog_deg: float = 0.0
    heading_deg: float = 0.0
    antenna_height_m: float = 15.0
    vessel_class: VesselClass = VesselClass.CLASS_A
    nav_status: NavStatus = NavStatus.UNDER_WAY
    rate_of_turn_deg_per_min: float = 0.0
    tx_power_high_w: float = 12.5

    def step_kinematics(self, dt_s: float) -> None:
        """Advance vessel position and heading deterministically over dt_s seconds."""
        if dt_s <= 0.0:
            return
        if self.rate_of_turn_deg_per_min != 0.0:
            delta_heading = self.rate_of_turn_deg_per_min * (dt_s / 60.0)
            self.cog_deg = (self.cog_deg + delta_heading) % 360.0
            self.heading_deg = (self.heading_deg + delta_heading) % 360.0
        distance_km = (self.sog_knots * KNOT_TO_MPS * dt_s) / 1000.0
        if distance_km > 0.0:
            self.position = _advance_geopoint(self.position, distance_km, self.cog_deg)


@dataclass(slots=True)
class ShoreStation:
    """Terrestrial AIS/ASM/VDE-TER base/control station."""

    node_id: int
    mmsi: int
    position: GeoPoint
    antenna_height_m: float = 50.0
    coverage_radius_nm: float = 25.0
    tx_power_w: float = 12.5
    name: str = "ShoreStation"


@dataclass(slots=True)
class LeoSatellite:
    """Low Earth Orbit VDE-SAT / satellite-AIS payload (default 600 km, M.2092-2 § A5-1)."""

    node_id: int
    sat_id: int
    subsatellite_point: GeoPoint
    altitude_km: float = LEO_DEFAULT_ALTITUDE_KM
    inclination_deg: float = 97.8
    ground_track_bearing_deg: float = 12.0
    orbital_speed_kms: float = 7.56  # Circular 600 km LEO orbital velocity (~7.56 km/s)
    half_duplex: bool = True
    tx_power_dbw: float = SAT_DEFAULT_TX_POWER_42KHZ_TABLE59_DBW
    min_elevation_deg: float = 0.0

    def step_orbit(self, dt_s: float) -> None:
        """Advance sub-satellite nadir track deterministically along ground_track_bearing_deg."""
        if dt_s <= 0.0:
            return
        # Ground-track speed scales by R_E / (R_E + h) relative to orbital velocity
        ground_speed_kms = self.orbital_speed_kms * (
            EARTH_RADIUS_KM / (EARTH_RADIUS_KM + self.altitude_km)
        )
        ground_dist_km = ground_speed_kms * dt_s
        self.subsatellite_point = _advance_geopoint(
            self.subsatellite_point, ground_dist_km, self.ground_track_bearing_deg
        )
