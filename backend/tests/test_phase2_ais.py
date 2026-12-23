"""Phase 2 TDD tests: AIS Protocol Engine (ITU-R M.1371-6).

Covers:
1. Class A dynamic reporting intervals, course change & 3 min speed-reduction delay (Table 1, § A2-4.3.1).
2. Class B "SO" 4-frame <50% / >=65% congestion hysteresis (Table 2 Note 3).
3. SOTDMA lifecycle (1 min listen -> ITDMA first frame -> SOTDMA continuous & TMO in [3, 7] reselection).
4. 120 NM 5-level intentional slot reuse, distant-station preference, 1-frame exclusion, base/no-pos/adjacent exclusion.
5. p-persistent RATDMA (SI=150, prob ramp to 100%, 20 slots/frame cap, addressed Msg 6/12 4s retry up to 3x).
6. FATDMA 120 NM reservation with Msg 4 prerequisite.
7. Class B "CS" CSTDMA 10 CP carrier sense, dynamic threshold [-107, -77] dBm, Msg 20 UNAVAILABLE & all-busy abandon.
8. Satellite long-range AIS Msg 27 via MSSA on CH75/76 (3 min alternating, base Msg 4+23 disable & 3 min timeout).
9. Standalone AisProtocolEngine integration, SlotStateView cross-layer export, and deterministic seed reproducibility.
"""

from __future__ import annotations

import numpy as np
import pytest

from vdes_sim.core.clock import SimClock
from vdes_sim.core.constants import SLOTS_PER_FRAME
from vdes_sim.core.entities import NavStatus, ShoreStation, VesselClass, VesselNode
from vdes_sim.core.types import (
    ChannelId,
    GeoPoint,
    PerModelType,
    SlotContext,
    SlotState,
    SubsystemType,
)
from vdes_sim.protocols.ais.access import (
    CSTDMA_MAX_THRESHOLD_DBM,
    CSTDMA_MIN_THRESHOLD_DBM,
    CSTDMA_NUM_CP,
    MSG27_BASE_CONTROL_TIMEOUT_SLOTS,
    MSG27_INTERVAL_SLOTS,
    RATDMA_SI_SLOTS,
    AisAccessScheme,
    CstdmaController,
    FatdmaReservation,
    MssaMsg27Controller,
    RatdmaController,
    RatdmaMessage,
    SotdmaController,
    SotdmaPhase,
)
from vdes_sim.protocols.ais.engine import (
    AisEngineConfig,
    AisProtocolEngine,
    run_ais_standalone_simulation,
)
from vdes_sim.protocols.ais.reporting import (
    ClassBSoCongestionController,
    DynamicReportingController,
    is_anchor_dragging,
    nominal_class_a_interval_s,
    nominal_class_b_cs_interval_s,
    nominal_class_b_so_interval_s,
)
from vdes_sim.protocols.ais.slot_selection import (
    AisFrameMap,
    select_candidate_slots,
)


def _offset_lon(origin: GeoPoint, east_nm: float) -> GeoPoint:
    """Create a GeoPoint east of origin by approximately east_nm nautical miles at equator."""
    # At lat=0, 1 degree longitude ~= 60.0 NM (exact on spherical Earth: 60.04 NM)
    return GeoPoint(lat_deg=origin.lat_deg, lon_deg=origin.lon_deg + east_nm / 60.0)


class TestReportingIntervals:
    """ITU-R M.1371-6 Tables 1–2, § A2-4.3.1 reporting interval and hysteresis tests."""

    def test_class_a_dynamic_reporting_intervals(self) -> None:
        # Pure Table 1 nominal checks
        assert nominal_class_a_interval_s(0.0, NavStatus.AT_ANCHOR) == pytest.approx(180.0)
        assert nominal_class_a_interval_s(3.0, NavStatus.MOORED) == pytest.approx(180.0)
        assert nominal_class_a_interval_s(3.5, NavStatus.AT_ANCHOR) == pytest.approx(10.0)
        assert is_anchor_dragging(
            NavStatus.AT_ANCHOR, sog_knots=1.0, cog_deg=180.0, heading_deg=0.0, delta_cog_deg=2.0
        )
        assert nominal_class_a_interval_s(
            1.0, NavStatus.AT_ANCHOR, anchor_dragging=True
        ) == pytest.approx(10.0)
        assert nominal_class_a_interval_s(10.0, NavStatus.UNDER_WAY) == pytest.approx(10.0)
        assert nominal_class_a_interval_s(
            10.0, NavStatus.UNDER_WAY, changing_course=True
        ) == pytest.approx(10.0 / 3.0)
        assert nominal_class_a_interval_s(18.0, NavStatus.UNDER_WAY) == pytest.approx(6.0)
        assert nominal_class_a_interval_s(
            18.0, NavStatus.UNDER_WAY, changing_course=True
        ) == pytest.approx(2.0)
        assert nominal_class_a_interval_s(25.0, NavStatus.UNDER_WAY) == pytest.approx(2.0)

        # Stateful controller: immediate speed-up, course change (>5 deg, >20 s recovery),
        # and 3-minute (180 s) speed-reduction hold-off (§ A2-4.3.1.1 & § A2-4.3.1.2).
        ctrl = DynamicReportingController(VesselClass.CLASS_A)

        # Start anchored <= 3 kn -> 3 min (180 s)
        assert ctrl.update(0.0, sog_knots=0.0, nav_status=NavStatus.AT_ANCHOR, heading_deg=90.0) == pytest.approx(180.0)

        # Under way 10 kn -> immediately increases Rr to 10 s interval
        assert ctrl.update(10.0, sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=90.0) == pytest.approx(10.0)
        # Steady heading for 30 s to establish 30s mean at 90 deg
        for t in range(15, 45, 5):
            assert ctrl.update(float(t), sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=90.0) == pytest.approx(10.0)

        # Turn > 5 deg relative to 30 s mean -> immediately drops to 3 1/3 s
        assert ctrl.update(45.0, sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=105.0) == pytest.approx(10.0 / 3.0)
        assert ctrl.is_changing_course is True

        # Straighten back to 105 deg steadily; mean catches up, then must hold < 5 deg for > 20 s
        for t in range(50, 95, 5):
            ctrl.update(float(t), sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=105.0)
        # After 30s window is all 105 deg + >20s steady hold, course-change returns to False -> 10 s
        assert ctrl.update(120.0, sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=105.0) == pytest.approx(10.0)
        assert ctrl.is_changing_course is False

        # Accelerate > 23 kn -> immediately drops to 2 s
        assert ctrl.update(130.0, sog_knots=25.0, nav_status=NavStatus.UNDER_WAY, heading_deg=105.0) == pytest.approx(2.0)

        # Decelerate to 10 kn (target 10 s): must NOT reduce Rr before 3 min (180 s) has persisted
        assert ctrl.update(140.0, sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=105.0) == pytest.approx(2.0)
        assert ctrl.update(250.0, sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=105.0) == pytest.approx(2.0)
        assert ctrl.update(319.0, sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=105.0) == pytest.approx(2.0)
        # At t = 140 + 180 = 320 s -> 3 min persisted -> reduces to 10 s
        assert ctrl.update(320.0, sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=105.0) == pytest.approx(10.0)

    def test_class_b_so_congestion_hysteresis(self) -> None:
        # Table 2 nominal vs modified intervals
        assert nominal_class_b_so_interval_s(1.5, congested=False) == pytest.approx(180.0)
        assert nominal_class_b_so_interval_s(10.0, congested=False) == pytest.approx(30.0)
        assert nominal_class_b_so_interval_s(18.0, congested=False) == pytest.approx(15.0)
        assert nominal_class_b_so_interval_s(18.0, congested=True) == pytest.approx(30.0)
        assert nominal_class_b_so_interval_s(25.0, congested=False) == pytest.approx(5.0)
        assert nominal_class_b_so_interval_s(25.0, congested=True) == pytest.approx(15.0)

        # Hysteresis controller (Table 2 Note 3):
        # < 50% free for 4 consecutive frames -> congested
        # >= 65% free for 4 consecutive frames -> recover
        hyst = ClassBSoCongestionController()
        assert hyst.is_congested is False

        # 3 frames < 50%, then 1 frame at 55% -> resets streak, still not congested
        for ratio in [0.45, 0.40, 0.49, 0.55]:
            assert hyst.record_frame(ratio) is False

        # 4 consecutive frames < 50% -> enters congested mode on 4th frame
        assert hyst.record_frame(0.49) is False
        assert hyst.record_frame(0.42) is False
        assert hyst.record_frame(0.35) is False
        assert hyst.record_frame(0.48) is True
        assert hyst.is_congested is True

        # Single frame >= 65% must NOT recover
        assert hyst.record_frame(0.75) is True
        # Drop below 65% resets recovery streak
        assert hyst.record_frame(0.64) is True
        # 3 consecutive frames >= 65% still congested
        assert hyst.record_frame(0.65) is True
        assert hyst.record_frame(0.70) is True
        assert hyst.record_frame(0.80) is True
        # 4th consecutive frame >= 65% recovers to normal mode
        assert hyst.record_frame(0.66) is False
        assert hyst.is_congested is False

        # Integration with DynamicReportingController for Class B SO at 18 kn
        ctrl = DynamicReportingController(VesselClass.CLASS_B_SO)
        assert ctrl.update(0.0, sog_knots=18.0, nav_status=NavStatus.UNDER_WAY, heading_deg=0.0) == pytest.approx(15.0)
        for _ in range(4):
            ctrl.record_frame_free_ratio(0.40)
        assert ctrl.update(240.0, sog_knots=18.0, nav_status=NavStatus.UNDER_WAY, heading_deg=0.0) == pytest.approx(30.0)
        # Single >=65% frame keeps 30 s
        ctrl.record_frame_free_ratio(0.80)
        assert ctrl.update(300.0, sog_knots=18.0, nav_status=NavStatus.UNDER_WAY, heading_deg=0.0) == pytest.approx(30.0)
        # 3 more >=65% frames (total 4 consecutive) -> back to 15 s
        for _ in range(3):
            ctrl.record_frame_free_ratio(0.70)
        assert ctrl.update(480.0, sog_knots=18.0, nav_status=NavStatus.UNDER_WAY, heading_deg=0.0) == pytest.approx(15.0)

        # Also verify Class B CS Table 2 intervals
        assert nominal_class_b_cs_interval_s(2.0) == pytest.approx(180.0)
        assert nominal_class_b_cs_interval_s(10.0) == pytest.approx(30.0)
        assert nominal_class_b_cs_interval_s(15.0) == pytest.approx(15.0)


class TestSlotSelectionAndReuse:
    """ITU-R M.1371-6 § A2-4.4.1, Fig. 20–21: 120 NM 5-level intentional slot reuse."""

    def test_120nm_five_level_slot_reuse(self) -> None:
        origin = GeoPoint(lat_deg=0.0, lon_deg=0.0)
        fmap = AisFrameMap()
        global_slot = 5000

        # Build an SI of 12 slots [100..111] on AIS1 (selection channel) with controlled occupancy:
        # 100: INTERNAL on AIS2 -> MUST BE EXCLUDED (opposite channel rule, Fig. 20 No. 10)
        # 101: adjacent (+1) to INTERNAL on AIS2 -> MUST BE EXCLUDED (adjacent slot rule, No. 9/11)
        # 109: adjacent (-1) to INTERNAL at 110 on AIS2 -> MUST BE EXCLUDED
        # 110: INTERNAL on AIS2 -> MUST BE EXCLUDED
        # 111: adjacent (+1) to INTERNAL at 110 on AIS2 -> MUST BE EXCLUDED
        fmap.mark_internal(ChannelId.AIS2, 100, timeout_frames=5, owner_id=1, global_slot=global_slot)
        fmap.mark_internal(ChannelId.AIS2, 110, timeout_frames=5, owner_id=1, global_slot=global_slot)

        # Slot 102: AIS1 FREE, AIS2 AVAILABLE (mobile at 50 NM) -> Rule 1
        fmap.mark_external(
            ChannelId.AIS2, 102, owner_id=202, owner_position=_offset_lon(origin, 50.0),
            timeout_frames=4, global_slot=global_slot,
        )

        # Slot 103: AIS1 AVAILABLE (mobile at 90 NM), AIS2 FREE -> Rule 2 (farther)
        fmap.mark_external(
            ChannelId.AIS1, 103, owner_id=203, owner_position=_offset_lon(origin, 90.0),
            timeout_frames=4, global_slot=global_slot,
        )

        # Slot 104: AIS1 AVAILABLE (mobile at 30 NM), AIS2 FREE -> Rule 2 (closer)
        fmap.mark_external(
            ChannelId.AIS1, 104, owner_id=204, owner_position=_offset_lon(origin, 30.0),
            timeout_frames=4, global_slot=global_slot,
        )

        # Slot 105: AIS1 AVAILABLE (mobile at 80 NM), AIS2 AVAILABLE (mobile at 40 NM) -> Rule 3
        fmap.mark_external(
            ChannelId.AIS1, 105, owner_id=205, owner_position=_offset_lon(origin, 80.0),
            timeout_frames=4, global_slot=global_slot,
        )
        fmap.mark_external(
            ChannelId.AIS2, 105, owner_id=215, owner_position=_offset_lon(origin, 40.0),
            timeout_frames=4, global_slot=global_slot,
        )

        # Slot 106: AIS1 FREE, AIS2 UNAVAILABLE (base station at 20 NM) -> Rule 4
        fmap.mark_external(
            ChannelId.AIS2, 106, owner_id=901, owner_position=_offset_lon(origin, 20.0),
            timeout_frames=5, global_slot=global_slot, is_base_station=True,
        )

        # Slot 107: AIS1 AVAILABLE (mobile at 70 NM), AIS2 UNAVAILABLE (no-pos mobile) -> Rule 5
        fmap.mark_external(
            ChannelId.AIS1, 107, owner_id=207, owner_position=_offset_lon(origin, 70.0),
            timeout_frames=4, global_slot=global_slot,
        )
        fmap.mark_external(
            ChannelId.AIS2, 107, owner_id=217, owner_position=None,
            timeout_frames=4, global_slot=global_slot,
        )

        # Slot 108: AIS1 UNAVAILABLE (base station at 40 NM <= 120 NM) -> MUST NEVER BE SELECTED
        fmap.mark_external(
            ChannelId.AIS1, 108, owner_id=902, owner_position=_offset_lon(origin, 40.0),
            timeout_frames=5, global_slot=global_slot, is_base_station=True,
        )

        # 1) Select 4 candidates from [100..111] -> must pick strictly Rule 1 (102),
        #    then Rule 2 farthest-first (103 at 90 NM, 104 at 30 NM), then Rule 3 (105).
        si = list(range(100, 112))
        cands = select_candidate_slots(
            fmap, ChannelId.AIS1, si, own_position=origin, global_slot=global_slot, min_candidates=4
        )
        chosen_slots = [c.start_slot for c in cands]
        assert chosen_slots == [102, 103, 104, 105]
        assert [c.rule_level for c in cands] == [1, 2, 2, 3]
        # Excluded slots must never appear
        for forbidden in (100, 101, 108, 109, 110, 111):
            assert forbidden not in chosen_slots

        # 2) Record intentional reuse of owner 203 (slot 103): excluded for 1 full frame (2250 slots)
        fmap.record_intentional_reuse(203, global_slot)
        cands_after_excl = select_candidate_slots(
            fmap, ChannelId.AIS1, si, own_position=origin, global_slot=global_slot + 100, min_candidates=4
        )
        slots_after_excl = [c.start_slot for c in cands_after_excl]
        assert 103 not in slots_after_excl
        # Now 4th slot escalates to Rule 4 (slot 106: AIS1 FREE, AIS2 UNAVAILABLE)
        assert slots_after_excl == [102, 104, 105, 106]
        assert [c.rule_level for c in cands_after_excl] == [1, 2, 3, 4]

        # 3) Also exclude owner 204 and 205 -> escalates all the way to Rule 5 (slot 107)
        fmap.record_intentional_reuse(204, global_slot)
        fmap.record_intentional_reuse(205, global_slot)
        cands_rule5 = select_candidate_slots(
            fmap, ChannelId.AIS1, si, own_position=origin, global_slot=global_slot + 100, min_candidates=4
        )
        assert [c.start_slot for c in cands_rule5] == [102, 106, 107]
        assert [c.rule_level for c in cands_rule5] == [1, 4, 5]

        # 4) After 1 frame (>= 2250 slots), owner 203 exclusion expires and slot 103 is eligible again
        assert not fmap.is_owner_excluded_from_reuse(203, global_slot + SLOTS_PER_FRAME)

        # 5) Base station BEYOND 120 NM (e.g. 130 NM) is treated as FREE (§ A2-4.4.1, § A2-3.3.4.3.1)
        fmap2 = AisFrameMap()
        fmap2.mark_external(
            ChannelId.AIS1, 200, owner_id=999, owner_position=_offset_lon(origin, 130.0),
            timeout_frames=5, global_slot=global_slot, is_base_station=True,
        )
        cands_far_bs = select_candidate_slots(
            fmap2, ChannelId.AIS1, [200], own_position=origin, global_slot=global_slot, min_candidates=4
        )
        assert len(cands_far_bs) == 1
        assert cands_far_bs[0].start_slot == 200
        assert cands_far_bs[0].rule_level == 0  # Pure FREE

        # 6) Mobile station with NO position on selection channel is UNAVAILABLE (never reused)
        fmap3 = AisFrameMap()
        fmap3.mark_external(
            ChannelId.AIS1, 300, owner_id=555, owner_position=None,
            timeout_frames=5, global_slot=global_slot, is_base_station=False,
        )
        cands_nopos = select_candidate_slots(
            fmap3, ChannelId.AIS1, [300], own_position=origin, global_slot=global_slot, min_candidates=4
        )
        assert cands_nopos == []


class TestAccessSchemes:
    """Tests for SOTDMA, ITDMA, RATDMA, FATDMA, CSTDMA, and MSSA Msg 27."""

    def test_sotdma_lifecycle_and_timeout_reselection(self) -> None:
        rng = np.random.default_rng(12345)
        origin = GeoPoint(lat_deg=1.25, lon_deg=103.85)
        fmap = AisFrameMap()
        # 10 s reporting interval -> Rr = 6 reports/min (3 per channel on AIS1 & AIS2)
        sotdma = SotdmaController(node_id=10, start_global_slot=0, rng=rng)
        assert sotdma.phase == SotdmaPhase.INITIALIZATION

        init_txs: list[dict[str, object]] = []
        first_frame_txs: list[dict[str, object]] = []
        continuous_txs: list[dict[str, object]] = []

        # Run 12 full frames (12 min) so TMO in [3, 7] is guaranteed to hit 0 and reselect
        for gslot in range(12 * SLOTS_PER_FRAME):
            frame, slot = divmod(gslot, SLOTS_PER_FRAME)
            if slot == 0 and frame > 0:
                fmap.advance_frame(gslot)
            tx = sotdma.step_slot(
                global_slot=gslot,
                reporting_interval_s=10.0,
                frame_map=fmap,
                own_position=origin,
            )
            if tx is not None:
                if gslot < SLOTS_PER_FRAME:
                    init_txs.append(tx)
                elif tx["access_scheme"] == AisAccessScheme.ITDMA:
                    first_frame_txs.append(tx)
                else:
                    continuous_txs.append(tx)

        # 1) No transmissions during 1-minute initialization monitoring (§ A2-3.3.5.1)
        assert len(init_txs) == 0

        # 2) First frame uses ITDMA Message 3 with keep_flag=True, last increment == 0 (§ A2-3.3.5.3)
        assert len(first_frame_txs) == 6  # 6 reports in 1 minute (10 s interval)
        assert all(tx["msg_type"] == 3 for tx in first_frame_txs)
        assert all(tx["keep_flag"] is True for tx in first_frame_txs)
        assert first_frame_txs[-1]["slot_increment"] == 0

        # 3) Continuous operation uses SOTDMA Message 1 alternating AIS1 / AIS2 (§ A2-3.3.5.4)
        assert sotdma.phase == SotdmaPhase.CONTINUOUS
        assert len(continuous_txs) >= 50
        assert all(tx["msg_type"] == 1 for tx in continuous_txs)
        channels = [tx["channel"] for tx in continuous_txs]
        assert ChannelId.AIS1 in channels and ChannelId.AIS2 in channels

        # 4) Verify TMO in [3, 7] reaches 0 and triggers slot reselection with valid slot_offset
        reselect_events = [tx for tx in continuous_txs if tx["slot_timeout"] == 0]
        assert len(reselect_events) >= 6
        for ev in reselect_events:
            assert ev["slot_offset"] > 0
            assert ev["new_slot"] is not None
            assert 3 <= int(ev["new_timeout"]) <= 7

    def test_ratdma_p_persistent_and_20_slot_cap(self) -> None:
        rng = np.random.default_rng(77)
        origin = GeoPoint(lat_deg=31.2, lon_deg=121.5)
        fmap = AisFrameMap()
        ctrl = RatdmaController(node_id=20, rng=rng, is_class_b_so=False)

        # 1) Verify p-persistent probability ramp: start prob = 100/RTCSC (<= 25%), reaches 100% by last slot
        msg = RatdmaMessage(msg_type=8, num_slots=1, payload_bits=136, created_global_slot=0)
        accepted = ctrl.enqueue(msg, frame_map=fmap, own_position=origin, current_global_slot=0)
        assert accepted is True
        assert ctrl.active_candidate_count >= 4
        assert ctrl.current_prob_pct == pytest.approx(100.0 / ctrl.active_candidate_count)
        assert ctrl.current_prob_pct <= 25.0

        # Advance across SI = 150 slots: message MUST transmit within SI
        tx_event = None
        prob_history: list[float] = [ctrl.current_prob_pct]
        for gslot in range(RATDMA_SI_SLOTS + 5):
            ev = ctrl.step_slot(gslot, frame_map=fmap, own_position=origin)
            if ev is not None:
                tx_event = ev
                break
            if ctrl.current_prob_pct > prob_history[-1]:
                prob_history.append(ctrl.current_prob_pct)
        assert tx_event is not None
        assert tx_event["access_scheme"] == AisAccessScheme.RATDMA
        assert tx_event["msg_type"] == 8
        assert 0 <= tx_event["global_slot"] <= RATDMA_SI_SLOTS

        # 2) Verify deterministic probability ramp reaches 100% when draws always fail until last candidate
        # Construct an SI with exactly 4 candidate slots by marking all other slots in [0..149] as base station
        fmap_tight = AisFrameMap()
        for s in range(RATDMA_SI_SLOTS):
            if s not in (10, 20, 30, 40):
                fmap_tight.mark_external(
                    ChannelId.AIS1, s, owner_id=900, owner_position=origin,
                    timeout_frames=5, global_slot=0, is_base_station=True,
                )
        # Force high RNG draws (99.9) so it defers on slots 10, 20, 30 and MUST fire at slot 40 with p=100%
        class _HighRng:
            def uniform(self, low: float, high: float) -> float:
                return 99.9

            def choice(self, seq: object) -> object:
                return list(seq)[0]  # type: ignore[arg-type]

        ctrl_ramp = RatdmaController(node_id=21, rng=_HighRng(), is_class_b_so=False)  # type: ignore[arg-type]
        m_tight = RatdmaMessage(msg_type=14, num_slots=1, payload_bits=100, created_global_slot=0, channel=ChannelId.AIS1)
        assert ctrl_ramp.enqueue(m_tight, frame_map=fmap_tight, own_position=origin, current_global_slot=0) is True
        assert ctrl_ramp.current_prob_pct == pytest.approx(25.0)
        fired_slot = None
        for gslot in range(50):
            ev = ctrl_ramp.step_slot(gslot, frame_map=fmap_tight, own_position=origin)
            if ev is not None:
                fired_slot = gslot
                break
        assert fired_slot == 40  # 4th and final candidate slot with probability reaching 100%

        # 3) Verify 20 slots/frame single-frame cap on Messages 6, 8, 12, 14 (§ A2-5.2.1)
        ctrl_cap = RatdmaController(node_id=22, rng=np.random.default_rng(99), is_class_b_so=False)
        # Non-FATDMA > 3 slots must be rejected immediately (§ A2-5.2.1)
        assert ctrl_cap.enqueue(
            RatdmaMessage(msg_type=8, num_slots=4, payload_bits=700, created_global_slot=0),
            frame_map=fmap, own_position=origin, current_global_slot=0,
        ) is False

        # Send 10 x 2-slot Msg 8 = 20 slots in frame 0 -> all accepted & transmitted
        for i in range(10):
            g_start = i * 160
            ok = ctrl_cap.enqueue(
                RatdmaMessage(msg_type=8, num_slots=2, payload_bits=300, created_global_slot=g_start),
                frame_map=fmap, own_position=origin, current_global_slot=g_start,
            )
            assert ok is True
            sent = False
            for s in range(g_start, g_start + RATDMA_SI_SLOTS + 2):
                if ctrl_cap.step_slot(s, frame_map=fmap, own_position=origin) is not None:
                    sent = True
                    break
            assert sent is True
        assert ctrl_cap.slots_used_in_frame == 20

        # 11th message (even 1 slot) in same frame 0 exceeds 20 slots -> REJECTED!
        assert ctrl_cap.enqueue(
            RatdmaMessage(msg_type=6, num_slots=1, payload_bits=100, dest_node_id=99, created_global_slot=1700),
            frame_map=fmap, own_position=origin, current_global_slot=1700,
        ) is False
        assert ctrl_cap.rejected_cap_count >= 1

        # Next frame (frame 1, global_slot=2250): counter resets and message is accepted!
        assert ctrl_cap.enqueue(
            RatdmaMessage(msg_type=6, num_slots=1, payload_bits=100, dest_node_id=99, seq_num=1, created_global_slot=2250),
            frame_map=fmap, own_position=origin, current_global_slot=2250,
        ) is True

        # 4) Addressed Msg 6 retry: 4 s (150 slots) timeout, up to 3 retries (total 4 TX) when no ACK
        tx_times: list[int] = []
        for s in range(2250, 2250 + 1600):
            ev = ctrl_cap.step_slot(s, frame_map=fmap, own_position=origin)
            if ev is not None and ev["msg_type"] == 6:
                tx_times.append(s)
        assert len(tx_times) == 4  # 1 initial + 3 retries (§ A2-5.3.1)
        for t_prev, t_next in zip(tx_times, tx_times[1:]):
            assert t_next - t_prev >= RATDMA_SI_SLOTS

    def test_fatdma_120nm_reservation_enforcement(self) -> None:
        origin = GeoPoint(lat_deg=0.0, lon_deg=0.0)
        bs_near = _offset_lon(origin, 25.0)
        bs_far = _offset_lon(origin, 130.0)

        res = FatdmaReservation(
            base_node_id=900, channel=ChannelId.AIS1, start_slot=50, increment=500, block_size=2, timeout_frames=5
        )
        reserved_slots = res.expand_slots()
        assert reserved_slots == [50, 51, 550, 551, 1050, 1051, 1550, 1551, 2050, 2051]

        # Without Msg 4, Msg 20 must be ignored (§ A2-3.3.4.3.1)
        fmap_no_msg4 = AisFrameMap()
        fmap_no_msg4.apply_fatdma_msg20(
            ChannelId.AIS1, base_id=900, start_slot=50, increment=0, block_size=2, timeout_frames=5, global_slot=0
        )
        cands = select_candidate_slots(fmap_no_msg4, ChannelId.AIS1, [50, 51], origin, global_slot=0)
        assert [c.start_slot for c in cands] == [50, 51]

        # With Msg 4 from near base station (25 NM <= 120 NM), Msg 20 blocks slots 50 & 51
        fmap_near = AisFrameMap()
        fmap_near.register_base_station_msg4(base_id=900, position=bs_near, global_slot=0)
        fmap_near.apply_fatdma_msg20(
            ChannelId.AIS1, base_id=900, start_slot=50, increment=0, block_size=2, timeout_frames=5, global_slot=0
        )
        cands_near = select_candidate_slots(fmap_near, ChannelId.AIS1, [50, 51], origin, global_slot=0)
        assert cands_near == []

        # With Msg 4 from far base station (130 NM > 120 NM), slots treated as FREE (§ A2-3.3.4.3.1)
        fmap_far = AisFrameMap()
        fmap_far.register_base_station_msg4(base_id=901, position=bs_far, global_slot=0)
        fmap_far.apply_fatdma_msg20(
            ChannelId.AIS1, base_id=901, start_slot=50, increment=0, block_size=2, timeout_frames=5, global_slot=0
        )
        cands_far = select_candidate_slots(fmap_far, ChannelId.AIS1, [50, 51], origin, global_slot=0)
        assert [c.start_slot for c in cands_far] == [50, 51]

    def test_class_b_cs_cstdma_10_cp(self) -> None:
        rng = np.random.default_rng(2026)
        cstdma = CstdmaController(node_id=30, start_global_slot=0, rng=rng)

        # 1) Dynamic CS threshold clamping [-107, -77] dBm (§ A6-4.3.1.3)
        cstdma.record_background_noise(ChannelId.AIS1, -130.0, global_slot=0)
        assert cstdma.cs_threshold_dbm(ChannelId.AIS1) == pytest.approx(CSTDMA_MIN_THRESHOLD_DBM)  # -107 dBm

        cstdma.record_background_noise(ChannelId.AIS2, -98.0, global_slot=0)
        assert cstdma.cs_threshold_dbm(ChannelId.AIS2) == pytest.approx(-88.0)  # -98 + 10

        cstdma.record_background_noise(ChannelId.AIS2, -80.0, global_slot=2250)  # older -98 expired (>60s)
        assert cstdma.cs_threshold_dbm(ChannelId.AIS2) == pytest.approx(CSTDMA_MAX_THRESHOLD_DBM)  # -77 dBm

        # 2) Schedule a 30 s RI report -> TI = min(30/3, 10) = 10 s (375 slots), 10 distinct CPs
        cstdma2 = CstdmaController(node_id=31, start_global_slot=0, rng=np.random.default_rng(7))
        cstdma2.record_background_noise(ChannelId.AIS1, -115.0, global_slot=0)  # threshold = -105 dBm
        cstdma2.record_background_noise(ChannelId.AIS2, -115.0, global_slot=0)
        fmap = AisFrameMap()
        # Mark one slot UNAVAILABLE via Msg 20 (Class B CS respects Msg 20 regardless of range, § A6-4.3.1.5)
        fmap.apply_fatdma_msg20(
            ChannelId.AIS1, base_id=900, start_slot=500, increment=0, block_size=1,
            timeout_frames=5, global_slot=0, is_class_b_cs=True,
        )
        cstdma2.schedule_next_report(ntt_global_slot=600, reporting_interval_s=30.0, frame_map=fmap)
        cps = list(cstdma2.current_candidate_periods)
        assert len(cps) == CSTDMA_NUM_CP
        assert 500 not in cps
        assert cps == sorted(cps)
        assert len(set(cps)) == CSTDMA_NUM_CP

        # Make first 3 CPs busy (-90 dBm > -105 dBm), 4th CP free (-112 dBm <= -105 dBm)
        tx_slot = None
        for cp_idx, cp in enumerate(cps):
            sensed = -90.0 if cp_idx < 3 else -112.0
            ev = cstdma2.evaluate_slot(cp, sensed_power_dbm=sensed, frame_map=fmap)
            if ev is not None:
                tx_slot = cp
                assert ev["msg_type"] == 18
                assert ev["access_scheme"] == AisAccessScheme.CSTDMA
                assert ev["power_w"] == pytest.approx(2.0)
                break
        assert tx_slot == cps[3]

        # 3) All 10 CPs busy -> report abandoned (Table 41 rule 3)
        cstdma2.schedule_next_report(ntt_global_slot=1800, reporting_interval_s=30.0, frame_map=fmap)
        cps_busy = list(cstdma2.current_candidate_periods)
        assert len(cps_busy) == CSTDMA_NUM_CP
        abandoned_before = cstdma2.abandoned_count
        for cp in cps_busy:
            ev = cstdma2.evaluate_slot(cp, sensed_power_dbm=-85.0, frame_map=fmap)
            assert ev is None
        assert cstdma2.abandoned_count == abandoned_before + 1

    def test_msg27_mssa_ch75_ch76(self) -> None:
        origin = GeoPoint(lat_deg=10.0, lon_deg=20.0)
        rng = np.random.default_rng(42)
        fmap = AisFrameMap()

        # Class B CS must NOT support Msg 27 (§ A3-2.2)
        with pytest.raises(ValueError):
            MssaMsg27Controller(node_id=40, vessel_class=VesselClass.CLASS_B_CS, rng=rng)

        # Class A supports Msg 27 on CH75/CH76 alternating every 3 min (6750 slots)
        mssa = MssaMsg27Controller(node_id=41, vessel_class=VesselClass.CLASS_A, rng=rng, start_global_slot=0)

        # Occupy slots 0..9 on AIS1 so MSSA MUST avoid them when selecting a CH75/76 slot (§ A3-2.3.2)
        for s in range(10):
            fmap.mark_external(
                ChannelId.AIS1, s, owner_id=300 + s, owner_position=_offset_lon(origin, 5.0),
                timeout_frames=5, global_slot=0,
            )

        events: list[dict[str, object]] = []
        # Run 10 minutes (22500 slots): expect 3–4 Msg 27 alternating CH75, CH76, CH75, ...
        for gslot in range(10 * SLOTS_PER_FRAME):
            ev = mssa.step_slot(global_slot=gslot, frame_map=fmap, own_position=origin, power_w=12.5)
            if ev is not None:
                events.append(ev)

        assert len(events) >= 3
        assert [ev["channel"] for ev in events[:3]] == [ChannelId.CH75, ChannelId.CH76, ChannelId.CH75]
        # Verify MSSA avoided busy AIS1 slots 0..9
        assert int(events[0]["slot"]) not in range(10)
        # Verify ~3 min (6750 slots) interval between consecutive Msg 27 and ~6 min per channel
        delta_01 = int(events[1]["global_slot"]) - int(events[0]["global_slot"])
        delta_02 = int(events[2]["global_slot"]) - int(events[0]["global_slot"])
        assert abs(delta_01 - MSG27_INTERVAL_SLOTS) <= 150
        assert abs(delta_02 - 2 * MSG27_INTERVAL_SLOTS) <= 150
        assert events[0]["data_bits"] == 96
        assert events[0]["access_scheme"] == AisAccessScheme.MSSA

        # Base station control (§ A3-2.3.3): requires BOTH Msg 4 (disable) AND Msg 23 (area)
        mssa2 = MssaMsg27Controller(node_id=42, vessel_class=VesselClass.CLASS_B_SO, rng=np.random.default_rng(5), start_global_slot=0)
        # Only Msg 4 without Msg 23 -> still active
        mssa2.on_base_msg4(base_id=900, disable_msg27=True, global_slot=100)
        assert mssa2.is_disabled_by_base(own_position=origin, global_slot=100) is False

        # Add Msg 23 defining control area covering origin -> now disabled!
        mssa2.on_base_msg23_area(
            base_id=900, sw_corner=GeoPoint(9.0, 19.0), ne_corner=GeoPoint(11.0, 21.0), global_slot=100
        )
        assert mssa2.is_disabled_by_base(own_position=origin, global_slot=100) is True
        # Outside control area -> still active!
        assert mssa2.is_disabled_by_base(own_position=GeoPoint(15.0, 25.0), global_slot=100) is False
        # Still disabled before 3 min timeout
        assert mssa2.is_disabled_by_base(own_position=origin, global_slot=100 + MSG27_BASE_CONTROL_TIMEOUT_SLOTS - 1) is True
        # Reverts to active after 3 min (6750 slots) without fresh Msg 4!
        assert mssa2.is_disabled_by_base(own_position=origin, global_slot=100 + MSG27_BASE_CONTROL_TIMEOUT_SLOTS) is False


class TestAisProtocolEngineIntegration:
    """End-to-end standalone AisProtocolEngine tests: determinism, mixed fleet, SlotStateView."""

    def test_ais_standalone_engine_determinism_and_mixed_fleet(self) -> None:
        base_pos = GeoPoint(lat_deg=1.26, lon_deg=103.82)
        shore = ShoreStation(node_id=1000, mmsi=2190001, position=base_pos, coverage_radius_nm=25.0)

        def _make_fleet() -> list[VesselNode]:
            vessels: list[VesselNode] = []
            for i in range(12):
                pos = GeoPoint(lat_deg=1.26 + (i - 6) * 0.01, lon_deg=103.82 + (i % 4) * 0.01)
                if i < 6:
                    v_class = VesselClass.CLASS_A
                    sog = 12.0
                    power = 12.5
                elif i < 9:
                    v_class = VesselClass.CLASS_B_SO
                    sog = 16.0
                    power = 5.0
                else:
                    v_class = VesselClass.CLASS_B_CS
                    sog = 10.0
                    power = 2.0
                vessels.append(
                    VesselNode(
                        node_id=i + 1,
                        mmsi=219001000 + i,
                        position=pos,
                        sog_knots=sog,
                        cog_deg=90.0,
                        heading_deg=90.0,
                        vessel_class=v_class,
                        tx_power_high_w=power,
                    )
                )
            return vessels

        cfg = AisEngineConfig(
            seed=202602,
            enable_msg27=True,
            enable_static_msg5=False,
            per_model=PerModelType.SIGMOID,
        )

        # Two runs with identical seed must produce 100% identical results
        res1 = run_ais_standalone_simulation(
            _make_fleet(), shore_stations=[shore], duration_frames=4, config=cfg
        )
        res2 = run_ais_standalone_simulation(
            _make_fleet(), shore_stations=[shore], duration_frames=4, config=cfg
        )
        assert res1 == res2

        # Verify meaningful protocol activity across all classes + shore + Msg 27
        assert res1.total_tx_bursts > 100
        assert res1.total_rx_decoded > 0
        assert 0.85 <= res1.pdr <= 1.0  # Lightly loaded 12-vessel fleet should have high PDR
        assert res1.msg27_tx_count > 0
        assert res1.cstdma_tx_count > 0
        assert res1.channel_load_ais1 > 0.0
        assert res1.channel_load_ais2 > 0.0

        # Verify ProtocolEngine interface & SlotStateView export for cross-layer consumers
        engine = AisProtocolEngine(_make_fleet()[:2], shore_stations=[shore], config=cfg)
        assert engine.subsystem == SubsystemType.AIS
        clock = SimClock()
        ctx = SlotContext(frame=0, slot=0, global_slot=0, time_s=0.0)
        proposals = engine.on_slot_start(ctx)
        assert isinstance(proposals, list)
        view = engine.get_slot_occupancy_view(node_id=1)
        assert view.node_id == 1
        assert view.get_state(ChannelId.AIS1, 0) in set(SlotState)
        assert engine.get_slot_occupancy_view(node_id=999999).states_by_channel == {}
        engine.on_slot_end(ctx)
        clock.tick()

    def test_addressed_msg6_ack_shore_msg20_msg23_and_static_msg5(self) -> None:
        origin = GeoPoint(lat_deg=1.26, lon_deg=103.82)
        v1 = VesselNode(
            node_id=1, mmsi=219001001, position=origin, sog_knots=10.0,
            vessel_class=VesselClass.CLASS_A, tx_power_high_w=0.0,  # exercises default power fallback
        )
        v2 = VesselNode(
            node_id=2, mmsi=219001002, position=_offset_lon(origin, 2.0), sog_knots=16.0,
            vessel_class=VesselClass.CLASS_B_SO, tx_power_high_w=0.0,
        )
        v3 = VesselNode(
            node_id=3, mmsi=219001003, position=_offset_lon(origin, 1.5), sog_knots=8.0,
            vessel_class=VesselClass.CLASS_B_CS, tx_power_high_w=0.0,
        )
        shore = ShoreStation(node_id=900, mmsi=219000900, position=_offset_lon(origin, 1.0))

        cfg = AisEngineConfig(
            seed=777, enable_msg27=True, enable_static_msg5=True, skip_init_listen=True
        )
        engine = AisProtocolEngine([v1, v2, v3], shore_stations=[shore], config=cfg)
        engine.add_fatdma_reservation(
            FatdmaReservation(base_node_id=900, channel=ChannelId.AIS1, start_slot=400, increment=0, block_size=2)
        )
        engine.set_shore_msg27_disable_area(
            900, sw_corner=GeoPoint(1.0, 103.0), ne_corner=GeoPoint(1.5, 104.5)
        )
        with pytest.raises(KeyError):
            engine.add_fatdma_reservation(
                FatdmaReservation(base_node_id=999, channel=ChannelId.AIS1, start_slot=10)
            )
        with pytest.raises(KeyError):
            engine.set_shore_msg27_disable_area(999, GeoPoint(0.0, 0.0), GeoPoint(1.0, 1.0))

        # Enqueue addressed Msg 6 from vessel 1 -> vessel 2
        assert engine.enqueue_ratdma_message(
            1,
            RatdmaMessage(
                msg_type=6, num_slots=1, payload_bits=120, created_global_slot=0,
                dest_node_id=2, seq_num=3, channel=ChannelId.AIS1,
            ),
            current_global_slot=0,
        ) is True
        assert engine.enqueue_ratdma_message(
            3, RatdmaMessage(msg_type=6, num_slots=1, payload_bits=80, created_global_slot=0), 0
        ) is False  # Class B CS has no RATDMA

        # Drive 250 slots and deliver all proposals cleanly to other nodes
        from vdes_sim.core.types import PreemptReason, RxBurstEvent

        saw_msg20 = False
        saw_msg23 = False
        saw_msg7 = False
        for gslot in range(400):
            frame, slot = divmod(gslot, SLOTS_PER_FRAME)
            ctx = SlotContext(frame=frame, slot=slot, global_slot=gslot, time_s=gslot * (60.0 / 2250.0))
            props = engine.on_slot_start(ctx)
            for p in props:
                engine.on_tx_granted(p, ctx)
                mtype = p.payload_meta.get("msg_type")
                if mtype == 20:
                    saw_msg20 = True
                elif mtype == 23:
                    saw_msg23 = True
                elif mtype == 7:
                    saw_msg7 = True
                for rx_id in (1, 2, 3):
                    if rx_id == p.node_id:
                        continue
                    engine.on_rx_burst(
                        RxBurstEvent(
                            rx_node_id=rx_id,
                            tx_node_id=p.node_id,
                            subsystem=SubsystemType.AIS,
                            channel=p.channel,
                            global_slot=gslot,
                            rx_power_dbm=-85.0,
                            sinr_db=30.0,
                            c_n0_i0_db_hz=0.0,
                            cqi=0,
                            per=0.0,
                            decoded_ok=True,
                            payload_meta=p.payload_meta,
                        ),
                        ctx,
                    )
            engine.on_slot_end(ctx)

        assert saw_msg20 is True
        assert saw_msg23 is True
        assert saw_msg7 is True  # Vessel 2 automatically sent Msg 7 VDL ACK for Msg 6

        # Test preemption hook and summary
        if props := engine.on_slot_start(SlotContext(frame=0, slot=400, global_slot=400, time_s=10.67)):
            engine.on_tx_preempted(props[0], PreemptReason.TX_LOCKED, SlotContext(0, 400, 400, 10.67))
            assert engine.preempted_count == 1
        summary = engine.build_summary(duration_frames=1)
        assert summary.total_tx_bursts > 0
        assert summary.ratdma_tx_count >= 2

    def test_sotdma_slow_itdma_ri_change_and_edge_cases(self) -> None:
        origin = GeoPoint(lat_deg=0.0, lon_deg=0.0)
        fmap = AisFrameMap()

        # 1) Rr < 2/min (180 s anchored) uses ITDMA Msg 3 (§ A2-4.3, Table 16 Note 2)
        sotdma_slow = SotdmaController(node_id=50, skip_init_listen=True, rng=np.random.default_rng(1))
        slow_txs = []
        for gslot in range(2 * SLOTS_PER_FRAME):
            ev = sotdma_slow.step_slot(gslot, reporting_interval_s=180.0, frame_map=fmap, own_position=origin)
            if ev is not None:
                slow_txs.append(ev)
        assert len(slow_txs) >= 1
        assert all(ev["access_scheme"] == AisAccessScheme.ITDMA and ev["msg_type"] == 3 for ev in slow_txs)

        # 2) Persistent RI change in CONTINUOUS (10 s -> 2 s) triggers rescheduling (§ A2-3.3.5.5)
        sotdma_chg = SotdmaController(node_id=51, skip_init_listen=True, rng=np.random.default_rng(2))
        fmap2 = AisFrameMap()
        tx_before = 0
        tx_after = 0
        for gslot in range(4 * SLOTS_PER_FRAME):
            ri = 10.0 if gslot < 2 * SLOTS_PER_FRAME else 2.0
            ev = sotdma_chg.step_slot(gslot, reporting_interval_s=ri, frame_map=fmap2, own_position=origin)
            if ev is not None:
                if gslot < 2 * SLOTS_PER_FRAME:
                    tx_before += 1
                else:
                    tx_after += 1
        assert tx_before >= 10  # ~6 reports/min over 2 min
        assert tx_after >= 50  # ~30 reports/min over 2 min

        # 3) Reporting edge cases: COG fallback, invalid free ratio, Class B SO turning
        ctrl_a = DynamicReportingController(VesselClass.CLASS_A)
        assert ctrl_a.update(0.0, sog_knots=10.0, nav_status=NavStatus.UNDER_WAY, heading_deg=None, cog_deg=90.0) == pytest.approx(10.0)
        assert ctrl_a.update(10.0, sog_knots=1.0, nav_status=NavStatus.UNDER_WAY, heading_deg=None, cog_deg=120.0) == pytest.approx(10.0)
        assert ctrl_a.is_changing_course is False  # HDG None + SOG <= 2 kn -> no course change
        assert ctrl_a.update(20.0, sog_knots=0.5, nav_status=NavStatus.AT_ANCHOR, heading_deg=90.0) == pytest.approx(180.0)
        assert ctrl_a.current_rate_per_min == pytest.approx(1.0 / 3.0)

        hyst = ClassBSoCongestionController()
        with pytest.raises(ValueError):
            hyst.record_frame(1.5)

        assert nominal_class_b_so_interval_s(18.0, changing_course=True, congested=False) == pytest.approx(5.0)
        assert nominal_class_b_so_interval_s(18.0, changing_course=True, congested=True) == pytest.approx(15.0)
        assert is_anchor_dragging(NavStatus.UNDER_WAY, 1.0, 180.0, 0.0) is False
        assert is_anchor_dragging(NavStatus.AT_ANCHOR, 0.1, 180.0, 0.0) is False
        assert is_anchor_dragging(NavStatus.AT_ANCHOR, 1.0, 180.0, 0.0, delta_cog_deg=15.0) is False

        # 4) Slot selection edge cases: own_position=None, stale >= 3 min station, multi-slot block, Fatdma validation
        fmap3 = AisFrameMap()
        fmap3.mark_external(
            ChannelId.AIS1, 50, owner_id=700, owner_position=_offset_lon(origin, 10.0),
            timeout_frames=5, global_slot=0,
        )
        # After 3 frames (6750 slots) unheard -> classified as FREE (Fig. 20 'T')
        cands_stale = select_candidate_slots(fmap3, ChannelId.AIS1, [50], origin, global_slot=3 * SLOTS_PER_FRAME)
        assert len(cands_stale) == 1 and cands_stale[0].rule_level == 0

        # Own position None -> only Rule 0 and Rule 4 allowed, never intentional mobile reuse
        fmap4 = AisFrameMap()
        fmap4.mark_external(ChannelId.AIS2, 60, owner_id=901, owner_position=origin, timeout_frames=5, global_slot=0, is_base_station=True)
        cands_no_own = select_candidate_slots(fmap4, ChannelId.AIS1, [60], own_position=None, global_slot=0)
        assert len(cands_no_own) == 1 and cands_no_own[0].rule_level == 4

        # FatdmaReservation parameter bounds check
        with pytest.raises(ValueError):
            FatdmaReservation(base_node_id=900, channel=ChannelId.AIS1, start_slot=2250)
        with pytest.raises(ValueError):
            FatdmaReservation(base_node_id=900, channel=ChannelId.AIS1, start_slot=10, increment=2000)
        with pytest.raises(ValueError):
            FatdmaReservation(base_node_id=900, channel=ChannelId.AIS1, start_slot=10, block_size=6)

    def test_dense_120_vessel_ais_load_and_performance(self) -> None:
        """Verify 120-vessel dense AIS standalone simulation runs swiftly with physical load/PDR."""
        rng = np.random.default_rng(314)
        vessels: list[VesselNode] = []
        for i in range(120):
            lat = 1.25 + float(rng.uniform(-0.15, 0.15))
            lon = 103.85 + float(rng.uniform(-0.15, 0.15))
            v_class = VesselClass.CLASS_A if i < 90 else VesselClass.CLASS_B_SO
            vessels.append(
                VesselNode(
                    node_id=i + 1,
                    mmsi=219002000 + i,
                    position=GeoPoint(lat_deg=lat, lon_deg=lon),
                    sog_knots=12.0 if i < 60 else 24.0,  # Mix of 10 s and 2 s reporters
                    vessel_class=v_class,
                    tx_power_high_w=12.5 if v_class == VesselClass.CLASS_A else 5.0,
                )
            )
        cfg = AisEngineConfig(seed=314, skip_init_listen=True, enable_msg27=False)
        res = run_ais_standalone_simulation(vessels, duration_frames=3, config=cfg)
        # 60 vessels @ 6/min + 30 Class A @ 30/min + 30 Class B SO @ 12/min = ~1620 reports/min
        # Across 2 channels (4500 slots/min) -> ~30%–45% channel load
        avg_load = 0.5 * (res.channel_load_ais1 + res.channel_load_ais2)
        assert 0.20 <= avg_load <= 0.60
        assert res.total_tx_bursts >= 3000
        assert 0.50 <= res.pdr <= 1.0

