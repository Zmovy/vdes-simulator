"""AIS dynamic reporting intervals, course-change detection & Class B SO hysteresis.

Normative references:
- ITU-R M.1371-6 Table 1 (Class A shipborne reporting intervals)
- ITU-R M.1371-6 Table 2 & Note 3 (Class B "SO" / "CS" & Base Station intervals + 4-frame hysteresis)
- ITU-R M.1371-6 § A1-4 (Static/voyage 6 min interval)
- ITU-R M.1371-6 § A2-4.3.1.1 (3 min speed-reduction delay)
- ITU-R M.1371-6 § A2-4.3.1.2 (Course change >5 deg vs 30 s mean, >20 s recovery)
- ITU-R M.1371-6 § A2-4.3.1.3 (Navigational status & anchor dragging)
- ITU-R M.1371-6 § A6-3.5.2 (Class B "CS" intervals)
"""

from __future__ import annotations

import math
from collections import deque

from vdes_sim.core.constants import (
    AIS_CLASS_A_REPORTING_INTERVALS_S,
    AIS_CLASS_B_CS_REPORTING_INTERVALS_S,
    AIS_CLASS_B_SO_REPORTING_INTERVALS_S,
)
from vdes_sim.core.entities import NavStatus, VesselClass

# Normative timing & hysteresis parameters (ITU-R M.1371-6)
SPEED_REDUCTION_DELAY_S: float = 180.0  # § A2-4.3.1.1 (3 min)
COURSE_CHANGE_THRESHOLD_DEG: float = 5.0  # § A2-4.3.1.2 (> 5 deg vs 30 s mean)
COURSE_CHANGE_MEAN_WINDOW_S: float = 30.0  # § A2-4.3.1.2 (30 s rolling window)
COURSE_CHANGE_RECOVERY_HOLD_S: float = 20.0  # § A2-4.3.1.2 (> 20 s below 5 deg)
CLASS_B_SO_CONGESTION_FREE_THRESHOLD: float = 0.50  # Table 2 Note 3 (< 50% Free)
CLASS_B_SO_RECOVERY_FREE_THRESHOLD: float = 0.65  # Table 2 Note 3 (>= 65% Free)
CLASS_B_SO_HYSTERESIS_FRAMES: int = 4  # Table 2 Note 3 (4 consecutive frames)
AIS_STATIC_INFO_INTERVAL_S: float = 360.0  # § A1-4 (6 min for Msg 5 / Msg 24)
AIS_BASE_STATION_DEFAULT_RI_S: float = 10.0  # Table 2
AIS_BASE_STATION_SEMAPHORE_RI_S: float = 10.0 / 3.0  # Table 2 Note 1 (3 1/3 s)


def angular_diff_deg(a_deg: float, b_deg: float) -> float:
    """Return shortest unsigned angular difference in degrees in [0, 180]."""
    diff = (a_deg - b_deg + 180.0) % 360.0 - 180.0
    return abs(diff)


def is_anchor_dragging(
    nav_status: NavStatus,
    sog_knots: float,
    cog_deg: float,
    heading_deg: float,
    delta_cog_deg: float = 0.0,
) -> bool:
    """Detect Class A anchor dragging condition (ITU-R M.1371-6 Table 1 row 2).

    Condition: AT_ANCHOR, 0.2 < SOG <= 3 knots, -10° <= delta_COG <= +10°,
    and 90° < |COG - HDG| < 270° (averaged over 10 s window).
    """
    if nav_status != NavStatus.AT_ANCHOR:
        return False
    if not (0.2 < sog_knots <= 3.0):
        return False
    if abs(delta_cog_deg) > 10.0:
        return False
    cog_hdg_diff = abs((cog_deg - heading_deg) % 360.0)
    return 90.0 < cog_hdg_diff < 270.0


def nominal_class_a_interval_s(
    sog_knots: float | None,
    nav_status: NavStatus,
    *,
    changing_course: bool = False,
    anchor_dragging: bool = False,
) -> float:
    """Compute nominal Class A reporting interval in seconds (ITU-R M.1371-6 Table 1)."""
    if nav_status in (NavStatus.AT_ANCHOR, NavStatus.MOORED):
        if sog_knots is None or sog_knots <= 3.0:
            if anchor_dragging and nav_status == NavStatus.AT_ANCHOR:
                return AIS_CLASS_A_REPORTING_INTERVALS_S["anchored_gt_3kn"]
            return AIS_CLASS_A_REPORTING_INTERVALS_S["anchored_le_3kn"]
        return AIS_CLASS_A_REPORTING_INTERVALS_S["anchored_gt_3kn"]

    if sog_knots is None or sog_knots <= 14.0:
        if changing_course and sog_knots is not None:
            return AIS_CLASS_A_REPORTING_INTERVALS_S["0_to_14kn_changing_course"]
        return AIS_CLASS_A_REPORTING_INTERVALS_S["0_to_14kn"]

    if sog_knots <= 23.0:
        if changing_course:
            return AIS_CLASS_A_REPORTING_INTERVALS_S["14_to_23kn_changing_course"]
        return AIS_CLASS_A_REPORTING_INTERVALS_S["14_to_23kn"]

    return AIS_CLASS_A_REPORTING_INTERVALS_S["gt_23kn"]


def nominal_class_b_so_interval_s(
    sog_knots: float | None,
    *,
    changing_course: bool = False,
    congested: bool = False,
) -> float:
    """Compute Class B 'SO' reporting interval in seconds (ITU-R M.1371-6 Table 2)."""
    idx = 1 if congested else 0
    if sog_knots is None or sog_knots <= 2.0:
        return AIS_CLASS_B_SO_REPORTING_INTERVALS_S["le_2kn"][idx]
    if sog_knots <= 14.0:
        return AIS_CLASS_B_SO_REPORTING_INTERVALS_S["2_to_14kn"][idx]
    if sog_knots <= 23.0:
        if changing_course:
            return AIS_CLASS_B_SO_REPORTING_INTERVALS_S["14_to_23kn_changing_course"][idx]
        return AIS_CLASS_B_SO_REPORTING_INTERVALS_S["14_to_23kn"][idx]
    return AIS_CLASS_B_SO_REPORTING_INTERVALS_S["gt_23kn"][idx]


def nominal_class_b_cs_interval_s(sog_knots: float | None) -> float:
    """Compute Class B 'CS' reporting interval in seconds (ITU-R M.1371-6 Table 2 & § A6-3.5.2)."""
    if sog_knots is None or sog_knots <= 2.0:
        return AIS_CLASS_B_CS_REPORTING_INTERVALS_S["le_2kn"]
    if sog_knots <= 14.0:
        return AIS_CLASS_B_CS_REPORTING_INTERVALS_S["2_to_14kn"]
    return AIS_CLASS_B_CS_REPORTING_INTERVALS_S["gt_14kn"]


class ClassBSoCongestionController:
    """4-frame <50% / >=65% free-slot congestion hysteresis (ITU-R M.1371-6 Table 2 Note 3)."""

    def __init__(self) -> None:
        self._is_congested: bool = False
        self._low_free_streak: int = 0
        self._high_free_streak: int = 0

    @property
    def is_congested(self) -> bool:
        return self._is_congested

    def record_frame(self, free_slot_ratio: float) -> bool:
        """Update hysteresis state with a completed frame's free-slot fraction in [0, 1]."""
        if not (0.0 <= free_slot_ratio <= 1.0):
            raise ValueError(f"free_slot_ratio must be in [0, 1], got {free_slot_ratio}")

        if not self._is_congested:
            if free_slot_ratio < CLASS_B_SO_CONGESTION_FREE_THRESHOLD:
                self._low_free_streak += 1
                if self._low_free_streak >= CLASS_B_SO_HYSTERESIS_FRAMES:
                    self._is_congested = True
                    self._low_free_streak = 0
                    self._high_free_streak = 0
            else:
                self._low_free_streak = 0
        else:
            if free_slot_ratio >= CLASS_B_SO_RECOVERY_FREE_THRESHOLD:
                self._high_free_streak += 1
                if self._high_free_streak >= CLASS_B_SO_HYSTERESIS_FRAMES:
                    self._is_congested = False
                    self._high_free_streak = 0
                    self._low_free_streak = 0
            else:
                self._high_free_streak = 0

        return self._is_congested


class CourseChangeDetector:
    """Rolling 30 s heading/COG course-change detector (ITU-R M.1371-6 § A2-4.3.1.2)."""

    def __init__(self) -> None:
        self._samples: deque[tuple[float, float]] = deque()
        self._changing_course: bool = False
        self._below_threshold_since_s: float | None = None

    @property
    def is_changing_course(self) -> bool:
        return self._changing_course

    def update(
        self,
        time_s: float,
        heading_deg: float | None,
        cog_deg: float | None,
        sog_knots: float | None,
    ) -> bool:
        """Update course-change status at time_s and return True if changing course."""
        angle = heading_deg
        if angle is None:
            if cog_deg is not None and sog_knots is not None and sog_knots > 2.0:
                angle = cog_deg
            else:
                # § A2-4.3.1.2: If HDG unavailable and SOG <= 2 kn, Rr not affected by course change
                self._changing_course = False
                self._below_threshold_since_s = None
                return False

        # Prune samples older than 30 s
        cutoff = time_s - COURSE_CHANGE_MEAN_WINDOW_S
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

        self._samples.append((time_s, angle % 360.0))

        # Circular mean over the 30 s window
        sin_sum = sum(math.sin(math.radians(a)) for _, a in self._samples)
        cos_sum = sum(math.cos(math.radians(a)) for _, a in self._samples)
        mean_deg = math.degrees(math.atan2(sin_sum, cos_sum)) % 360.0
        diff = angular_diff_deg(angle, mean_deg)

        if diff > COURSE_CHANGE_THRESHOLD_DEG:
            self._changing_course = True
            self._below_threshold_since_s = None
        elif self._changing_course:
            if self._below_threshold_since_s is None:
                self._below_threshold_since_s = time_s
            elif (time_s - self._below_threshold_since_s) > COURSE_CHANGE_RECOVERY_HOLD_S:
                self._changing_course = False
                self._below_threshold_since_s = None

        return self._changing_course


class DynamicReportingController:
    """Stateful dynamic reporting interval controller for Class A, Class B SO, and Class B CS."""

    def __init__(self, vessel_class: VesselClass) -> None:
        self.vessel_class: VesselClass = vessel_class
        self._course_detector = CourseChangeDetector()
        self._congestion = (
            ClassBSoCongestionController() if vessel_class == VesselClass.CLASS_B_SO else None
        )
        # Base speed/nav-status interval before course-change & Class B SO congestion overlay
        self._active_base_interval_s: float | None = None
        self._active_interval_s: float = 10.0 if vessel_class == VesselClass.CLASS_A else 30.0
        self._last_nav_status: NavStatus | None = None
        self._slowdown_since_s: float | None = None

    @property
    def current_interval_s(self) -> float:
        return self._active_interval_s

    @property
    def current_rate_per_min(self) -> float:
        return 60.0 / self._active_interval_s

    @property
    def is_changing_course(self) -> bool:
        return self._course_detector.is_changing_course

    @property
    def is_congested(self) -> bool:
        return self._congestion.is_congested if self._congestion is not None else False

    def record_frame_free_ratio(self, free_slot_ratio: float) -> bool:
        """Feed completed-frame free-slot ratio to Class B 'SO' hysteresis controller."""
        if self._congestion is None:
            return False
        return self._congestion.record_frame(free_slot_ratio)

    def _base_speed_tier_interval_s(
        self,
        sog_knots: float | None,
        nav_status: NavStatus,
        anchor_dragging: bool,
    ) -> float:
        """Compute baseline (non-turning, non-congested) reporting interval for speed-tier tracking."""
        if self.vessel_class == VesselClass.CLASS_A:
            return nominal_class_a_interval_s(
                sog_knots,
                nav_status,
                changing_course=False,
                anchor_dragging=anchor_dragging,
            )
        if self.vessel_class == VesselClass.CLASS_B_SO:
            return nominal_class_b_so_interval_s(
                sog_knots,
                changing_course=False,
                congested=False,
            )
        return nominal_class_b_cs_interval_s(sog_knots)

    def update(
        self,
        time_s: float,
        sog_knots: float | None,
        nav_status: NavStatus,
        heading_deg: float | None = None,
        cog_deg: float | None = None,
        *,
        anchor_dragging: bool = False,
    ) -> float:
        """Evaluate current kinematics/status at time_s and return active reporting interval (s)."""
        if self.vessel_class == VesselClass.CLASS_B_CS:
            self._active_interval_s = nominal_class_b_cs_interval_s(sog_knots)
            return self._active_interval_s

        changing_course = self._course_detector.update(time_s, heading_deg, cog_deg, sog_knots)
        target_base_ri = self._base_speed_tier_interval_s(sog_knots, nav_status, anchor_dragging)

        if self._active_base_interval_s is None:
            self._active_base_interval_s = target_base_ri
        else:
            nav_changed_to_anchored = (
                self.vessel_class == VesselClass.CLASS_A
                and nav_status in (NavStatus.AT_ANCHOR, NavStatus.MOORED)
                and self._last_nav_status not in (NavStatus.AT_ANCHOR, NavStatus.MOORED)
                and (sog_knots is None or sog_knots <= 3.0)
                and not anchor_dragging
            )
            if nav_changed_to_anchored:
                # § A2-4.3.1.3: Navigational status explicitly set to anchored/moored <= 3 kn
                self._active_base_interval_s = target_base_ri
                self._slowdown_since_s = None
            elif target_base_ri < self._active_base_interval_s:
                # § A2-4.3.1.1: Speed increase requiring higher Rr takes effect immediately
                self._active_base_interval_s = target_base_ri
                self._slowdown_since_s = None
            elif target_base_ri > self._active_base_interval_s:
                # § A2-4.3.1.1: Speed decrease requiring lower Rr waits 3 min (180 s)
                if self._slowdown_since_s is None:
                    self._slowdown_since_s = time_s
                elif (time_s - self._slowdown_since_s) >= SPEED_REDUCTION_DELAY_S:
                    self._active_base_interval_s = target_base_ri
                    self._slowdown_since_s = None
            else:
                self._slowdown_since_s = None

        self._last_nav_status = nav_status

        if self.vessel_class == VesselClass.CLASS_A:
            effective_ri = self._active_base_interval_s
            if changing_course and nav_status not in (NavStatus.AT_ANCHOR, NavStatus.MOORED):
                turn_ri = nominal_class_a_interval_s(
                    sog_knots, nav_status, changing_course=True, anchor_dragging=anchor_dragging
                )
                effective_ri = min(effective_ri, turn_ri)
            self._active_interval_s = effective_ri
            return self._active_interval_s

        # Class B "SO": apply Table 2 Normal vs Modified congestion mapping to active speed tier
        congested = self.is_congested
        base_ri = self._active_base_interval_s
        if base_ri <= 5.0:
            effective_ri = 15.0 if congested else 5.0
        elif base_ri <= 15.0:
            if changing_course:
                effective_ri = 15.0 if congested else 5.0
            else:
                effective_ri = 30.0 if congested else 15.0
        else:
            effective_ri = base_ri

        self._active_interval_s = effective_ri
        return self._active_interval_s
