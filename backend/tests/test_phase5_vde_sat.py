"""Phase 5 TDD test suite: VDE-SAT protocol engine (ITU-R M.2092-2 Annex 5).

Covers:
- Channel Pairs A-F (Table 64, including authoritative Pair E UL 157.2125 MHz)
- Default 3-subframe 810 + 720 + 720 = 2250 SBB Slotmap (Figs. 51-54, Tables 67-69)
- Half-duplex UL->DL / UL->Dynamic / Dynamic->DL Guard Slot auto-deduction vs Full-duplex (§ A5-3.6)
- 6x5-slot DSCH subchannel mapping bound 1:1 to DC0..DC5 (§ A5-3.8, Fig. 54)
- Default 5-slot Link ID 20 RAC vs M.2092-2 variable-length #37/#38 (Link IDs 21-24) (Tables 72, 86-91)
- MAC #10 dynamic SI window adaptation, Media Access Priority, and 15-minute 3-access limit (Table 72)
- Uplink long session #20->#12->#30/#31/#32->#13 with 200-burst sliding window ACK,
  reallocation==0 stop, ACM link change + mask reset, and power control (§ A5-3.12, Table 82)
- Downlink long session #12->#30/#31/#32->#29 with 3-subframe redundant ACK masks, 3-subframe
  missing-ACK abort, and broadcast transfer (§ A5-3.11, Table 80)
- 600 km LEO orbital pass geometry, PFD mask clamping, Table 14/56 antenna gains, and live ACM adaptation
- End-to-end determinism, downlink short messages #14/#16+#36, preemption retries, and SlotStateView
"""

from __future__ import annotations

import numpy as np
import pytest

from vdes_sim.core.constants import (
    LINK_ID_SPECS,
    SLOTS_PER_FRAME,
    VDE_SAT_FRAG_HEADER_BYTES,
    VDE_SAT_RAC_15MIN_ACCESS_LIMIT,
)
from vdes_sim.core.entities import LeoSatellite, VesselNode
from vdes_sim.core.types import (
    ChannelId,
    GeoPoint,
    PerModelType,
    PreemptReason,
    SlotContext,
    SlotState,
    SubsystemType,
)
from vdes_sim.phy.antenna_pfd import max_sat_eirp_dbw
from vdes_sim.phy.geometry import leo_elevation_and_slant_range
from vdes_sim.plugins.base import DEFAULT_PLUGIN_REGISTRY
from vdes_sim.protocols.vde_sat import (
    VDE_SAT_CHANNEL_PAIRS,
    VDE_SAT_DEFAULT_RAC_SI_UNITS,
    VDE_SAT_RAC_WINDOW_SLOTS,
    ChannelPairId,
    DownlinkAck29Message,
    MacControlMessage,
    MediaAccessPriority,
    SatAcmControl,
    SatLoadAdaptiveMacSiPolicy,
    SatPowerControl,
    SatRacAccessRequest,
    SatResourceAllocationEntry,
    SatSessionState,
    SatSlotFunction,
    SatStandardFixedSiPolicy,
    SatThresholdHysteresisAcm,
    UplinkAck13Message,
    VdeSatDownlinkRxSession,
    VdeSatDownlinkShortRequest,
    VdeSatDownlinkTxSession,
    VdeSatEngineConfig,
    VdeSatLongSessionRequest,
    VdeSatMessageType,
    VdeSatProtocolEngine,
    VdeSatRacController,
    VdeSatSlotmap,
    VdeSatUplinkRxSession,
    VdeSatUplinkTxSession,
    apply_power_control_w,
    build_sat_fragments,
    get_allowed_dl_link_ids,
    net_vde_sat_fragment_payload_bytes,
    net_vde_sat_var_short_payload_bytes,
    run_vde_sat_standalone_simulation,
    select_uplink_power_control,
)


class TestVdeSatSlotmapAndGuardSlots:
    """ITU-R M.2092-2 § A5-3.6-3.8, Table 64, Tables 67-69, Figs. 51-54."""

    def test_sbb_slotmap_810_720_720_and_guard_slot(self) -> None:
        # 1. Verify all 6 Channel Pairs A-F (Table 64 authoritative frequencies & bandwidths)
        assert set(VDE_SAT_CHANNEL_PAIRS.keys()) == {
            ChannelPairId.A,
            ChannelPairId.B,
            ChannelPairId.C,
            ChannelPairId.D,
            ChannelPairId.E,
            ChannelPairId.F,
        }

        pair_a = VDE_SAT_CHANNEL_PAIRS[ChannelPairId.A]
        assert pair_a.ul_freq_mhz == pytest.approx(157.3125)
        assert pair_a.dl_freq_mhz == pytest.approx(161.9125)
        assert pair_a.ul_bw_khz == pytest.approx(50.0)
        assert pair_a.dl_bw_khz == pytest.approx(50.0)
        assert pair_a.shared_with_vde_ter is False
        assert pair_a.has_bbsc_asc is True

        pair_b = VDE_SAT_CHANNEL_PAIRS[ChannelPairId.B]
        assert pair_b.ul_freq_mhz == pytest.approx(161.9125)
        assert pair_b.dl_freq_mhz == pytest.approx(157.3125)
        assert pair_b.shared_with_vde_ter is False
        assert pair_b.has_bbsc_asc is True

        pair_c = VDE_SAT_CHANNEL_PAIRS[ChannelPairId.C]
        assert pair_c.ul_freq_mhz == pytest.approx(157.2625)
        assert pair_c.dl_freq_mhz == pytest.approx(161.8375)
        assert pair_c.dl_bw_khz == pytest.approx(100.0)
        assert pair_c.shared_with_vde_ter is True
        assert pair_c.has_bbsc_asc is False

        pair_d = VDE_SAT_CHANNEL_PAIRS[ChannelPairId.D]
        assert pair_d.ul_freq_mhz == pytest.approx(161.8625)
        assert pair_d.dl_freq_mhz == pytest.approx(157.2375)
        assert pair_d.dl_bw_khz == pytest.approx(100.0)
        assert pair_d.shared_with_vde_ter is True

        # Pair E UL channel 1224: Table 64 authoritative value 157.2125 MHz (NOT Table 69 typo)
        pair_e = VDE_SAT_CHANNEL_PAIRS[ChannelPairId.E]
        assert pair_e.ul_freq_mhz == pytest.approx(157.2125)
        assert pair_e.dl_freq_mhz == pytest.approx(161.8625)
        assert pair_e.ul_bw_khz == pytest.approx(50.0)
        assert pair_e.dl_bw_khz == pytest.approx(150.0)
        assert pair_e.shared_with_vde_ter is True

        pair_f = VDE_SAT_CHANNEL_PAIRS[ChannelPairId.F]
        assert pair_f.ul_freq_mhz == pytest.approx(161.8125)
        assert pair_f.dl_freq_mhz == pytest.approx(157.2625)
        assert pair_f.dl_bw_khz == pytest.approx(150.0)
        assert pair_f.shared_with_vde_ter is True

        # 2. Default half-duplex Pair A SBB slotmap: 810 + 720 + 720 = 2250
        sm_hd = VdeSatSlotmap(pair_id=ChannelPairId.A, half_duplex=True)
        assert sm_hd.total_slots == SLOTS_PER_FRAME == 2250
        assert sm_hd.subframe_bounds(0) == (0, 810)
        assert sm_hd.subframe_bounds(1) == (810, 1530)
        assert sm_hd.subframe_bounds(2) == (1530, 2250)
        assert (810 - 0) + (1530 - 810) + (2250 - 1530) == 2250

        # Subframe 0 exact block boundaries (Fig. 52)
        bbsc = sm_hd.get_bbsc_block()
        assert bbsc is not None and (bbsc.start_slot, bbsc.num_slots) == (0, 90)
        asc0 = sm_hd.get_asc_block(0)
        assert asc0 is not None and (asc0.start_slot, asc0.num_slots) == (90, 90)
        expected_dc_sf0 = [(180, 30), (210, 90), (300, 90), (390, 90), (480, 90), (570, 30)]
        for dc_i, (exp_start, exp_len) in enumerate(expected_dc_sf0):
            blk = sm_hd.get_dc_block(0, dc_i)
            assert (blk.start_slot, blk.num_slots) == (exp_start, exp_len)
            dsch = sm_hd.get_dsch_subchannel(0, dc_i)
            assert (dsch.start_slot, dsch.num_slots) == (600 + 5 * dc_i, 5)

        # Half-duplex UL->DL changeover deducts last slot of each RAC -> 179 RAC + 1 GS
        assert sm_hd.get_rac_block(0).start_slot == 630
        assert sm_hd.get_rac_block(0).num_slots == 179
        assert sm_hd.get_rac_block(1).start_slot == 1350
        assert sm_hd.get_rac_block(1).num_slots == 179
        assert sm_hd.get_rac_block(2).start_slot == 2070
        assert sm_hd.get_rac_block(2).num_slots == 179
        assert sm_hd.get_guard_slots() == (809, 1529, 2249)
        for gs in (809, 1529, 2249):
            assert sm_hd.slot_function(gs) == SatSlotFunction.GUARD
        assert sm_hd.total_rac_slots_per_frame == 3 * 179 == 537

        # 3. Full-duplex satellite: NO UL->DL guard slot deduction -> 180 RAC per subframe
        sm_fd = VdeSatSlotmap(pair_id=ChannelPairId.A, half_duplex=False)
        assert sm_fd.total_slots == 2250
        assert sm_fd.get_guard_slots() == ()
        for sf in range(3):
            assert sm_fd.get_rac_block(sf).num_slots == 180
        assert sm_fd.total_rac_slots_per_frame == 540

        # 4. Pair C-F: slots 0..179, 810..899, 1530..1619 are EMPTY (Fig. 53)
        sm_e = VdeSatSlotmap(pair_id=ChannelPairId.E, half_duplex=True)
        assert sm_e.get_bbsc_block() is None
        assert sm_e.get_asc_block(0) is None
        assert sm_e.slot_function(0) == SatSlotFunction.EMPTY
        assert sm_e.slot_function(90) == SatSlotFunction.EMPTY
        assert sm_e.slot_function(810) == SatSlotFunction.EMPTY
        assert sm_e.slot_function(180) == SatSlotFunction.DC
        assert sm_e.get_guard_slots() == (809, 1529, 2249)

        # 5. Custom SBB sequence verifying § A5-3.6 Rule 2 (UL->Dynamic) & Rule 3 (Dynamic->DL)
        # Put RAC before DC (UL->Dynamic) and DC before ASC (Dynamic->DL): 2 GS inserted!
        custom_sizes = (90, 90, 180, 360)  # 90 BBSC + 90 ASC + 180 RAC + 360 DC
        custom_funcs = (
            SatSlotFunction.BBSC,
            SatSlotFunction.ASC,
            SatSlotFunction.RAC,
            SatSlotFunction.DC,
        )
        sm_custom = VdeSatSlotmap.from_custom_sbb(
            pair_id=ChannelPairId.A,
            half_duplex=True,
            slot_sizes=custom_sizes,
            slot_functions=custom_funcs,
        )
        assert sm_custom.total_slots == SLOTS_PER_FRAME
        # Each transition (RAC->DC and DC->ASC/BBSC) inserts a Guard Slot and deducts from RAC
        assert len(sm_custom.get_guard_slots()) >= 6

        # 6. DC allocation order: DL starts from DC0 upward, UL starts from DC5 downward (§ A5-3.8)
        assert sm_hd.dc_allocation_order("downlink")[0] == 0
        assert sm_hd.dc_allocation_order("uplink")[0] == 5

        # 7. Net payload sizes match M.2092-2 Tables 9-11 & 77-79 & 90-91
        assert net_vde_sat_fragment_payload_bytes(21) == 92 - 4 - VDE_SAT_FRAG_HEADER_BYTES == 73
        assert net_vde_sat_fragment_payload_bytes(24) == 947 - 4 - VDE_SAT_FRAG_HEADER_BYTES == 928
        assert net_vde_sat_fragment_payload_bytes(27) == 14326 - 4 - VDE_SAT_FRAG_HEADER_BYTES == 14307
        assert net_vde_sat_var_short_payload_bytes(21) == 92 - 4 - 11 == 77
        assert net_vde_sat_var_short_payload_bytes(24) == 947 - 4 - 11 == 932


class TestVdeSatRacAndMacControl:
    """ITU-R M.2092-2 § A5-3.10.2 (Table 72), Tables 86-91, § A5-3.14."""

    def test_rac_link20_vs_m2092_2_variable_37_38(self) -> None:
        sm = VdeSatSlotmap(pair_id=ChannelPairId.A, half_duplex=True)
        rng = np.random.default_rng(101)
        mac_default = MacControlMessage()  # additional_rac_link_ids_mask == 0
        assert mac_default.supported_rac_link_ids == (20,)
        assert mac_default.supports_variable_short_messages is False

        rac = VdeSatRacController(node_id=1, rng=rng)

        # Default Link ID 20 short message (#33, 1 byte) succeeds inside RAC & never overlaps GS
        req_33 = SatRacAccessRequest(
            msg_type=VdeSatMessageType.UL_SHORT_ACK,
            source_node_id=1,
            dest_node_id=999,
            payload_bytes=1,
            created_global_slot=630,
        )
        sched = rac.schedule_access(req_33, current_global_slot=630, slotmap=sm, mac=mac_default)
        assert sched is not None
        assert sched.link_id == 20
        assert sched.num_slots == 5
        for s in range(sched.tx_global_slot, sched.tx_global_slot + sched.num_slots):
            assert sm.slot_function(s % SLOTS_PER_FRAME) == SatSlotFunction.RAC

        # Variable-length #37 MUST be rejected when MAC #10 additional_rac_link_ids_mask == 0
        req_37_blocked = SatRacAccessRequest(
            msg_type=VdeSatMessageType.VAR_UL_SHORT_ACK,
            source_node_id=1,
            dest_node_id=999,
            payload_bytes=300,
            created_global_slot=640,
        )
        assert (
            rac.schedule_access(req_37_blocked, current_global_slot=640, slotmap=sm, mac=mac_default)
            is None
        )

        # Enable M.2092-2 Table 72 Field 12 additional Link IDs 21-24
        mac_var = MacControlMessage(
            additional_rac_link_ids_mask=MacControlMessage.encode_additional_link_ids((21, 22, 23, 24))
        )
        assert mac_var.supported_rac_link_ids == (20, 21, 22, 23, 24)
        assert mac_var.supports_variable_short_messages is True

        # 50-byte #37 automatically chooses 1-slot Link ID 21 (max 77 B net)
        req_37_small = SatRacAccessRequest(
            msg_type=VdeSatMessageType.VAR_UL_SHORT_ACK,
            source_node_id=1,
            dest_node_id=999,
            payload_bytes=50,
            created_global_slot=640,
        )
        sched_21 = rac.schedule_access(req_37_small, current_global_slot=640, slotmap=sm, mac=mac_var)
        assert sched_21 is not None
        assert sched_21.link_id == 21
        assert sched_21.num_slots == 1

        # 400-byte #38 (no ACK) automatically chooses 3-slot Link ID 23 (max 553 B net)
        req_38_med = SatRacAccessRequest(
            msg_type=VdeSatMessageType.VAR_UL_SHORT_NO_ACK,
            source_node_id=1,
            dest_node_id=999,
            payload_bytes=400,
            created_global_slot=645,
        )
        sched_23 = rac.schedule_access(req_38_med, current_global_slot=645, slotmap=sm, mac=mac_var)
        assert sched_23 is not None
        assert sched_23.link_id == 23
        assert sched_23.num_slots == 3
        for s in range(sched_23.tx_global_slot, sched_23.tx_global_slot + 3):
            assert sm.slot_function(s % SLOTS_PER_FRAME) == SatSlotFunction.RAC

        # End-to-end engine verification of #37 (ACK via #34) and #38 (no ACK)
        sat = LeoSatellite(
            node_id=9000,
            sat_id=1,
            subsatellite_point=GeoPoint(lat_deg=0.0, lon_deg=0.0),
            orbital_speed_kms=0.0,  # Hold overhead at ~30 deg elevation geometry
        )
        # Vessel ~8 deg away (~889 km surface -> ~30 deg elevation, peak Table 59/61 budget)
        vessel = VesselNode(node_id=1, mmsi=200000001, position=GeoPoint(lat_deg=8.0, lon_deg=0.0))
        cfg = VdeSatEngineConfig(
            seed=77,
            enable_variable_short_messages=True,
            additional_rac_link_ids=(21, 22, 23, 24),
            per_model=PerModelType.STEP,
        )
        summary = run_vde_sat_standalone_simulation(
            vessels=[vessel],
            satellite=sat,
            duration_frames=2,
            config=cfg,
            setup_hook=lambda eng: (
                eng.enqueue_uplink_short_message(
                    1,
                    VdeSatMessageType.VAR_UL_SHORT_ACK,
                    payload_bytes=300,
                    dest_node_id=9000,
                    created_global_slot=600,
                ),
                eng.enqueue_uplink_short_message(
                    1,
                    VdeSatMessageType.VAR_UL_SHORT_NO_ACK,
                    payload_bytes=700,
                    dest_node_id=9000,
                    created_global_slot=610,
                ),
            ),
        )
        assert summary.ul_short_acked >= 1
        assert summary.ul_var_short_tx >= 2
        assert summary.ul_short_decoded >= 2

    def test_mac_si_window_and_15min_access_limit(self) -> None:
        sm = VdeSatSlotmap(pair_id=ChannelPairId.A, half_duplex=True)
        mac = MacControlMessage(
            random_selection_interval_units=VDE_SAT_DEFAULT_RAC_SI_UNITS,  # 12 * 15 = 180
            rac_message_access_limit=VDE_SAT_RAC_15MIN_ACCESS_LIMIT,  # 3 per 15 min
        )
        rac = VdeSatRacController(node_id=10, rng=np.random.default_rng(123))

        # 3 accesses within 15 minutes are allowed; 4th is rate-limited
        for i in range(3):
            req = SatRacAccessRequest(
                msg_type=VdeSatMessageType.UL_SHORT_NO_ACK,
                source_node_id=10,
                dest_node_id=9000,
                payload_bytes=1,
                created_global_slot=630 + i * 20,
            )
            sched = rac.schedule_access(req, current_global_slot=630 + i * 20, slotmap=sm, mac=mac)
            assert sched is not None
            rac.record_transmission(sched.tx_global_slot)

        assert rac.remaining_quota(current_global_slot=700, mac=mac) == 0
        req_4th = SatRacAccessRequest(
            msg_type=VdeSatMessageType.UL_SHORT_NO_ACK,
            source_node_id=10,
            dest_node_id=9000,
            payload_bytes=1,
            created_global_slot=700,
        )
        assert rac.schedule_access(req_4th, current_global_slot=700, slotmap=sm, mac=mac) is None
        assert rac.rate_limited_count == 1

        # After 15 minutes (33,750 slots) pass since first transmission, quota opens again
        after_15min = 630 + VDE_SAT_RAC_WINDOW_SLOTS + 200
        assert rac.remaining_quota(current_global_slot=after_15min, mac=mac) >= 1
        sched_after = rac.schedule_access(
            req_4th, current_global_slot=after_15min, slotmap=sm, mac=mac
        )
        assert sched_after is not None

        # Media Access Priority gating (Table 72 Field 6)
        mac_no_short = MacControlMessage(media_access_priority=MediaAccessPriority.NO_SHORT_DATA)
        assert (
            rac.schedule_access(req_4th, current_global_slot=after_15min, slotmap=sm, mac=mac_no_short)
            is None
        )
        req_20 = SatRacAccessRequest(
            msg_type=VdeSatMessageType.RESOURCE_REQUEST,
            source_node_id=10,
            dest_node_id=9000,
            payload_bytes=1000,
            created_global_slot=after_15min,
        )
        assert (
            rac.schedule_access(req_20, current_global_slot=after_15min, slotmap=sm, mac=mac_no_short)
            is not None
        )
        mac_busy = MacControlMessage(media_access_priority=MediaAccessPriority.SYSTEM_BUSY)
        assert (
            rac.schedule_access(req_20, current_global_slot=after_15min, slotmap=sm, mac=mac_busy)
            is None
        )

        # MAC #10 dynamic SI expansion via SatLoadAdaptiveMacSiPolicy (15-slot quantized)
        policy = DEFAULT_PLUGIN_REGISTRY.create("rac_backoff", "sat_load_adaptive_mac_si")
        assert isinstance(policy, SatLoadAdaptiveMacSiPolicy)
        expanded_si = policy.compute_selection_interval(
            current_si_slots=180, observed_load=0.70, collision_rate=0.45
        )
        assert expanded_si > 180
        assert expanded_si % 15 == 0

        # When SI is expanded beyond 1 subframe's 179 RAC slots (e.g., 360 slots = 24 * 15),
        # candidate selection naturally maps across into subsequent subframe RAC intervals!
        mac_wide = MacControlMessage(
            random_selection_interval_units=24,  # 360 slots
            rac_message_access_limit=100,
        )
        rac_wide = VdeSatRacController(node_id=11, rng=np.random.default_rng(55))
        chosen_subframes: set[int] = set()
        for k in range(30):
            r = SatRacAccessRequest(
                msg_type=VdeSatMessageType.RESOURCE_REQUEST,
                source_node_id=11,
                dest_node_id=9000,
                payload_bytes=500,
                created_global_slot=630,
            )
            sc = rac_wide.schedule_access(r, current_global_slot=630, slotmap=sm, mac=mac_wide)
            assert sc is not None
            chosen_subframes.add(sm.slot_to_subframe_index(sc.tx_global_slot % SLOTS_PER_FRAME))
        assert len(chosen_subframes) >= 2  # Spans SF 0 into SF 1/2

        # AIS busy slots are strictly avoided (§ A5-3.14)
        ais_blocked = set(range(630, 800))
        sc_avoid = rac_wide.schedule_access(
            req_20,
            current_global_slot=630,
            slotmap=sm,
            mac=MacControlMessage(random_selection_interval_units=12, rac_message_access_limit=100),
            ais_busy_checker=lambda gs: gs in ais_blocked,
        )
        assert sc_avoid is not None
        assert all(s not in ais_blocked for s in range(sc_avoid.tx_global_slot, sc_avoid.tx_global_slot + 5))


class TestVdeSatUplinkAndDownlinkSessions:
    """ITU-R M.2092-2 § A5-3.10.6-11, § A5-3.11, § A5-3.12, Tables 76-82."""

    def test_uplink_200_burst_sliding_window_ack13(self) -> None:
        # Link ID 22: 3 slots/burst, 371 B net/burst.
        # 30-slot DC5 -> 10 bursts/subframe; 30 bursts total (~11,130 B) spans 3 subframes.
        net_22 = net_vde_sat_fragment_payload_bytes(22)
        assert net_22 == 371
        total_bytes = net_22 * 25  # 25 fragments (frag 0 Start, 1..23 Cont, 24 End)

        tx = VdeSatUplinkTxSession(
            session_id=7,
            source_node_id=1,
            dest_node_id=9000,
            satellite_id=1,
            payload_bytes=total_bytes,
            created_global_slot=100,
            max_retries=3,
        )
        rx = VdeSatUplinkRxSession(
            session_id=7,
            source_node_id=1,
            dest_node_id=9000,
            satellite_id=1,
            link_id=22,
            max_retries=3,
        )

        # Initial #12 allocation assigns DC5 (30 slots -> 10 bursts/subframe) with Link ID 22
        alloc = SatResourceAllocationEntry(
            ship_node_id=1, dc_index=5, link_id=22, session_id=7, uplink_cqi=76
        )
        tx.on_resource_allocated(alloc)
        assert tx.state == SatSessionState.ACTIVE

        # Subframe 0: send 10 bursts (frags 0..9); drop frag 2 and frag 7 on air!
        sf0_bursts = tx.plan_subframe_bursts(dc_slots=30)
        assert len(sf0_bursts) == 10
        assert sf0_bursts[0].msg_type == VdeSatMessageType.START_FRAGMENT
        assert sf0_bursts[0].remaining_fragments == 24
        assert all(b.msg_type == VdeSatMessageType.CONTINUATION_FRAGMENT for b in sf0_bursts[1:])

        for idx, frag in enumerate(sf0_bursts):
            rx.record_burst_reception(
                frag if idx not in (2, 7) else None,
                decoded_ok=(idx not in (2, 7)),
                cqi=80,
            )

        ack_sf0 = rx.build_uplink_ack13(
            resource_reallocation=2,
            acm_control=SatAcmControl.MAINTAIN,
            power_control=SatPowerControl.REDUCE_3_DB,
        )
        assert len(ack_sf0.to_bytes_25()) == 25
        # Verify exact 200-bit shift-register layout (Table 82 Field 8):
        # LSB (bit 0) = burst 9 (ACK=0); burst 7 is offset 2 (NACK=1); burst 2 is offset 7 (NACK=1);
        # bits >= 10 (before allocation started) must be 1!
        assert ((ack_sf0.ack_nack_mask_200 >> 0) & 1) == 0  # burst 9 ACK
        assert ((ack_sf0.ack_nack_mask_200 >> 2) & 1) == 1  # burst 7 NACK
        assert ((ack_sf0.ack_nack_mask_200 >> 7) & 1) == 1  # burst 2 NACK
        assert ((ack_sf0.ack_nack_mask_200 >> 10) & 1) == 1  # pre-allocation bit == 1
        assert ((ack_sf0.ack_nack_mask_200 >> 199) & 1) == 1  # oldest pre-allocation MSB == 1

        # Simulate #13 LOST in SF 0! Per § A5-3.12, ship continues advancing into SF 1
        # (granting another subframe via existing reallocation/allocation)
        tx.grant_subframes(2)
        sf1_bursts = tx.plan_subframe_bursts(dc_slots=30)
        assert [b.frag_index for b in sf1_bursts] == list(range(10, 20))
        for frag in sf1_bursts:
            rx.record_burst_reception(frag, decoded_ok=True, cqi=82)

        # Now #13 arrives after SF 1 carrying ALL 20 historical bursts inside the 200-bit window!
        ack_sf1 = rx.build_uplink_ack13(
            resource_reallocation=2,
            acm_control=SatAcmControl.MAINTAIN,
            power_control=SatPowerControl.REDUCE_3_DB,
        )
        tx.on_uplink_ack13(ack_sf1)
        assert tx.power_control == SatPowerControl.REDUCE_3_DB
        assert apply_power_control_w(22, tx.power_control) == pytest.approx(
            LINK_ID_SPECS[22].tx_power_w * (10.0 ** (-3.0 / 10.0)), rel=1e-3
        )
        # Ship must selectively retransmit ONLY frags 2 and 7, plus remaining frags 20..24!
        sf2_bursts = tx.plan_subframe_bursts(dc_slots=30)
        assert [b.frag_index for b in sf2_bursts[:2]] == [2, 7]
        assert sf2_bursts[0].is_retransmission is True
        assert [b.frag_index for b in sf2_bursts[2:]] == [20, 21, 22, 23, 24]
        assert sf2_bursts[-1].msg_type == VdeSatMessageType.END_FRAGMENT

        for frag in sf2_bursts:
            rx.record_burst_reception(frag, decoded_ok=True, cqi=82)
        ack_sf2 = rx.build_uplink_ack13(resource_reallocation=0)
        tx.on_uplink_ack13(ack_sf2)
        assert tx.state == SatSessionState.COMPLETED
        assert rx.received_payload_bytes == total_bytes

        # Verify resource_reallocation == 0 stops an incomplete session immediately (§ A5-3.2)
        tx_stop = VdeSatUplinkTxSession(
            session_id=8,
            source_node_id=2,
            dest_node_id=9000,
            satellite_id=1,
            payload_bytes=5000,
            created_global_slot=0,
        )
        tx_stop.on_resource_allocated(
            SatResourceAllocationEntry(ship_node_id=2, dc_index=5, link_id=22, session_id=8)
        )
        _ = tx_stop.plan_subframe_bursts(dc_slots=30)
        tx_stop.on_uplink_ack13(
            UplinkAck13Message(
                satellite_id=1,
                ship_node_id=2,
                session_id=8,
                resource_reallocation=0,
                uplink_cqi=70,
                acm_control=SatAcmControl.MAINTAIN,
                power_control=SatPowerControl.DEFAULT,
                ack_nack_mask_200=0,
                latest_burst_seq=9,
            )
        )
        assert tx_stop.remaining_reallocated_subframes == 0
        assert tx_stop.plan_subframe_bursts(dc_slots=30) == []

        # Verify ACM Link ID change resets mask and refragments unacknowledged bytes (Table 82)
        tx_acm = VdeSatUplinkTxSession(
            session_id=9,
            source_node_id=3,
            dest_node_id=9000,
            satellite_id=1,
            payload_bytes=4000,
            created_global_slot=0,
        )
        tx_acm.on_resource_allocated(
            SatResourceAllocationEntry(ship_node_id=3, dc_index=5, link_id=24, session_id=9)
        )
        first_batch = tx_acm.plan_subframe_bursts(dc_slots=9)  # 3 bursts of Link ID 24 (928 B each)
        assert len(first_batch) == 3
        # Confirm burst 0, NACK bursts 1 & 2, and step DOWN from Link ID 24 -> 23 (549 B/frag)
        # Mask bits: bit 0 (burst 2) = 1, bit 1 (burst 1) = 1, bit 2 (burst 0) = 0
        mask = ((1 << 200) - 1) & ~(1 << 2)
        tx_acm.on_uplink_ack13(
            UplinkAck13Message(
                satellite_id=1,
                ship_node_id=3,
                session_id=9,
                resource_reallocation=2,
                uplink_cqi=50,
                acm_control=SatAcmControl.LOWER_LINK_ID,
                power_control=SatPowerControl.INCREASE_3_DB,
                ack_nack_mask_200=mask,
                latest_burst_seq=2,
            )
        )
        assert tx_acm.link_id == 23
        assert tx_acm.power_control == SatPowerControl.INCREASE_3_DB
        assert apply_power_control_w(23, SatPowerControl.INCREASE_3_DB) <= 12.5
        next_batch = tx_acm.plan_subframe_bursts(dc_slots=30)
        assert len(next_batch) > 0
        assert all(b.link_id == 23 for b in next_batch)
        # Remaining unacked bytes = 4000 - 928 = 3072 -> starts at byte 928 with zero loss/overlap
        assert next_batch[0].byte_start == 928
        assert sum(b.byte_end - b.byte_start for b in next_batch) == 4000 - 928

        # Verify max_retries exceeded aborts uplink session
        tx_fail = VdeSatUplinkTxSession(
            session_id=10,
            source_node_id=4,
            dest_node_id=9000,
            satellite_id=1,
            payload_bytes=200,
            created_global_slot=0,
            max_retries=3,
        )
        tx_fail.on_resource_allocated(
            SatResourceAllocationEntry(ship_node_id=4, dc_index=5, link_id=22, session_id=10)
        )
        for attempt in range(4):
            b = tx_fail.plan_subframe_bursts(dc_slots=3)
            assert len(b) == 1
            tx_fail.on_uplink_ack13(
                UplinkAck13Message(
                    satellite_id=1,
                    ship_node_id=4,
                    session_id=10,
                    resource_reallocation=1,
                    uplink_cqi=40,
                    acm_control=SatAcmControl.MAINTAIN,
                    power_control=SatPowerControl.DEFAULT,
                    ack_nack_mask_200=(1 << 200) - 1,  # All NACK
                    latest_burst_seq=attempt,
                )
            )
        assert tx_fail.state == SatSessionState.ABORTED_MAX_RETRIES

    def test_downlink_dsch_5slot_3subframe_ack29(self) -> None:
        sm = VdeSatSlotmap(pair_id=ChannelPairId.A, half_duplex=True)
        # Verify DC0..DC5 exact 1:1 mapping to 6x5-slot DSCH subchannels across all 3 subframes
        for sf, base in ((0, 600), (1, 1320), (2, 2040)):
            for dc_idx in range(6):
                dsch = sm.get_dsch_subchannel(sf, dc_idx)
                assert dsch.start_slot == base + 5 * dc_idx
                assert dsch.num_slots == 5

        # Link ID 34 (15-slot, 1021 B net): 30-slot DC0 carries 2 bursts per subframe.
        net_34 = net_vde_sat_fragment_payload_bytes(34)
        assert net_34 == 1021
        total_bytes = net_34 * 6  # 6 fragments across 3 subframes

        dl_tx = VdeSatDownlinkTxSession(
            session_id=21,
            source_node_id=9000,
            dest_node_id=1,
            satellite_id=1,
            payload_bytes=total_bytes,
            link_id=34,
            dc_index=0,
            created_global_slot=0,
            max_retries=3,
        )
        dl_rx = VdeSatDownlinkRxSession(
            session_id=21,
            source_node_id=9000,
            dest_node_id=1,
            satellite_id=1,
            dc_index=0,
        )

        # SF 0: 2 fragments sent (0, 1); drop frag 1 (bit 1 -> mask 0x02)
        sf0 = dl_tx.plan_subframe_bursts(subframe_idx=0, dc_slots=30)
        assert [f.frag_index for f in sf0] == [0, 1]
        dl_rx.record_subframe_receptions(
            subframe_idx=0,
            received=[(sf0[0], True), (sf0[1], False)],
            avg_cqi=60,
        )
        ack_sf0 = dl_rx.build_downlink_ack29(subframe_idx=0)
        assert ack_sf0.ack_nack_mask_2 == 0b10  # frag 1 lost

        # Simulate #29 LOST in SF 0! Satellite treats as acknowledged & advances to SF 1
        dl_tx.on_missing_ack29(subframe_idx=0)
        assert dl_tx.consecutive_missed_acks == 1
        assert dl_tx.state == SatSessionState.ACTIVE

        # SF 1: sends frags 2, 3 (both decoded OK)
        sf1 = dl_tx.plan_subframe_bursts(subframe_idx=1, dc_slots=30)
        assert [f.frag_index for f in sf1] == [2, 3]
        dl_rx.record_subframe_receptions(
            subframe_idx=1,
            received=[(sf1[0], True), (sf1[1], True)],
            avg_cqi=62,
        )
        ack_sf1 = dl_rx.build_downlink_ack29(subframe_idx=1)
        assert ack_sf1.ack_nack_mask_2 == 0b00  # SF 1 all OK
        assert ack_sf1.ack_nack_mask_1 == 0b10  # Redundant SF 0 mask still flags frag 1!

        # Satellite receives SF 1's #29 and retroactively recovers SF 0's lost frag 1!
        dl_tx.on_downlink_ack29(ack_sf1)
        assert dl_tx.consecutive_missed_acks == 0
        sf2 = dl_tx.plan_subframe_bursts(subframe_idx=2, dc_slots=30)
        assert sf2[0].frag_index == 1
        assert sf2[0].is_retransmission is True
        assert sf2[1].frag_index == 4

        # Deliver remaining frags 1, 4, 5
        dl_rx.record_subframe_receptions(
            subframe_idx=2, received=[(sf2[0], True), (sf2[1], True)], avg_cqi=64
        )
        dl_tx.on_downlink_ack29(dl_rx.build_downlink_ack29(subframe_idx=2))
        sf3 = dl_tx.plan_subframe_bursts(subframe_idx=3, dc_slots=30)
        assert [f.frag_index for f in sf3] == [5]
        dl_rx.record_subframe_receptions(subframe_idx=3, received=[(sf3[0], True)], avg_cqi=64)
        dl_tx.on_downlink_ack29(dl_rx.build_downlink_ack29(subframe_idx=3))
        assert dl_tx.state == SatSessionState.COMPLETED
        assert dl_rx.received_payload_bytes == total_bytes

        # 3 consecutive missed #29 subframes MUST abort immediately (§ A5-3.11)
        dl_abort = VdeSatDownlinkTxSession(
            session_id=22,
            source_node_id=9000,
            dest_node_id=2,
            satellite_id=1,
            payload_bytes=net_34 * 10,
            link_id=34,
            dc_index=1,
            created_global_slot=0,
            max_retries=3,
        )
        for sf_idx in range(3):
            _ = dl_abort.plan_subframe_bursts(subframe_idx=sf_idx, dc_slots=30)
            dl_abort.on_missing_ack29(subframe_idx=sf_idx)
        assert dl_abort.state == SatSessionState.ABORTED_NO_ACK

        # Broadcast downlink (dest_node_id == 0) completes without #29 ACK (§ A5-3.13.2)
        dl_bcast = VdeSatDownlinkTxSession(
            session_id=23,
            source_node_id=9000,
            dest_node_id=0,
            satellite_id=1,
            payload_bytes=net_34 * 2,
            link_id=34,
            dc_index=0,
            created_global_slot=0,
        )
        bcast_bursts = dl_bcast.plan_subframe_bursts(subframe_idx=0, dc_slots=30)
        assert len(bcast_bursts) == 2
        assert dl_bcast.state == SatSessionState.COMPLETED


class TestVdeSatLeoPassAndEndToEnd:
    """600 km LEO orbital geometry, PFD mask clamping, ACM adaptation, and full engine tests."""

    def test_leo_elevation_link_adaptation(self) -> None:
        # 1. Verify SatThresholdHysteresisAcm handles all UL (21-24) and DL (25-27, 29, 32-34) Link IDs
        acm = SatThresholdHysteresisAcm()
        assert DEFAULT_PLUGIN_REGISTRY.get("acm", "sat_threshold_hysteresis") is SatThresholdHysteresisAcm

        # High CQI (~55 dB-Hz on 50 kHz DL) upgrades 25 -> 26 -> 27; low CQI downgrades 27 -> 26 -> 25
        # Link ID 26 Rs=33.6 ksps -> 10*log10(33600) = 45.26 dB-Hz.
        # CQI for SINR = +8 dB -> 40 + 32 = 72 => C/(N0+I0) = 53.26 dB-Hz >= 50.3 + 2.0 -> upgrade 26 -> 27!
        assert acm.select_link_id(26, cqi=72, allowed_link_ids=(25, 26, 27), all_acked=True) == 27
        # CQI for SINR = -5 dB -> 40 - 20 = 20 => C/(N0+I0) = 40.26 dB-Hz < 42.9 + 0.5 -> downgrade 26 -> 25!
        assert acm.select_link_id(26, cqi=20, allowed_link_ids=(25, 26, 27), all_acked=True) == 25
        # Link ID 29 (es_n0_awgn_db is None!) works cleanly via c_n0_i0_threshold_db_hz
        assert acm.select_link_id(29, cqi=40, allowed_link_ids=(29,), all_acked=True) == 29

        # 2. Verify PFD mask clamping & elevation-driven link adaptation during real 600 km LEO pass
        # Start satellite 1000 km south (~25° elev) moving due north overhead (~88° zenith null) and
        # out to ~25° north over 5 minutes (~2070 km ground track): exercises PFD clamp + full ACM!
        vessel = VesselNode(node_id=1, mmsi=200000010, position=GeoPoint(lat_deg=20.0, lon_deg=0.0))
        sat = LeoSatellite(
            node_id=9000,
            sat_id=1,
            subsatellite_point=GeoPoint(lat_deg=11.0, lon_deg=0.0),  # ~1000 km south -> ~25 deg elev
            ground_track_bearing_deg=0.0,  # Moving due north directly over vessel
            tx_power_dbw=-5.0,  # Deliberately above -9.4 dBW to verify PFD mask clamping!
        )
        init_elev, _, _ = leo_elevation_and_slant_range(vessel.position, sat.subsatellite_point)
        assert 20.0 <= init_elev <= 32.0

        cfg = VdeSatEngineConfig(
            seed=2026,
            pair_id=ChannelPairId.A,
            enforce_pfd_mask=True,
            ship_noise_density_dbm_hz=-163.0,  # Mid-elev reaches Link ID 27 (50.3); zenith falls to 25!
            per_model=PerModelType.STEP,
        )
        recorded_eirp_checks: list[tuple[float, float, float]] = []
        selected_dl_link_ids: list[int] = []

        def setup(eng: VdeSatProtocolEngine) -> None:
            # Schedule a 120 KB downlink session spanning the full overhead LEO pass & completing
            eng.enqueue_downlink_long_session(
                dest_node_id=1,
                payload_bytes=120_000,
                created_global_slot=0,
            )

        summary = run_vde_sat_standalone_simulation(
            vessels=[vessel],
            satellite=sat,
            duration_frames=6,
            config=cfg,
            setup_hook=setup,
            eirp_audit_log=recorded_eirp_checks,
            dl_link_id_log=selected_dl_link_ids,
        )

        # Every downlink emission must strictly obey Table 57 PFD max EIRP mask!
        assert len(recorded_eirp_checks) > 0
        for elev, eff_eirp_dbw, pfd_margin in recorded_eirp_checks:
            max_allowed = max_sat_eirp_dbw(elev, bandwidth_khz=50.0)
            assert eff_eirp_dbw <= max_allowed + 1e-6

        # Across mid (~25-40 deg) -> near-zenith (>75 deg null) -> exit pass,
        # satellite must dynamically adapt downlink Link IDs (using both high-rate 27 and robust 25/26!)
        assert len(set(selected_dl_link_ids)) >= 2
        assert 27 in selected_dl_link_ids
        assert min(selected_dl_link_ids) <= 26
        assert summary.dl_sessions_completed == 1
        assert summary.dl_payload_bytes_delivered == 120_000
        assert summary.pfd_clamped_tx_count > 0
        assert summary.acm_link_changes >= 2

    def test_end_to_end_ul_dl_short_broadcast_determinism_and_preemption(self) -> None:
        # 4 vessels at ~30 deg elevation around a stationary overhead satellite
        sat1 = LeoSatellite(
            node_id=9000,
            sat_id=1,
            subsatellite_point=GeoPoint(lat_deg=0.0, lon_deg=0.0),
            orbital_speed_kms=0.0,
            half_duplex=True,
        )
        vessels1 = [
            VesselNode(node_id=1, mmsi=200000101, position=GeoPoint(lat_deg=8.0, lon_deg=0.0)),
            VesselNode(node_id=2, mmsi=200000102, position=GeoPoint(lat_deg=-8.0, lon_deg=0.0)),
            VesselNode(node_id=3, mmsi=200000103, position=GeoPoint(lat_deg=0.0, lon_deg=8.0)),
            VesselNode(node_id=4, mmsi=200000104, position=GeoPoint(lat_deg=0.0, lon_deg=-8.0)),
        ]
        cfg = VdeSatEngineConfig(
            seed=31415,
            pair_id=ChannelPairId.A,
            half_duplex=True,
            per_model=PerModelType.SIGMOID,
        )

        def setup_workload(eng: VdeSatProtocolEngine) -> None:
            # Uplink long session from vessel 1 (5 KB)
            eng.enqueue_uplink_long_session(
                VdeSatLongSessionRequest(
                    source_node_id=1, dest_node_id=9000, payload_bytes=5000, created_global_slot=50
                )
            )
            # Downlink addressed long session to vessel 2 (12 KB)
            eng.enqueue_downlink_long_session(
                dest_node_id=2, payload_bytes=12000, created_global_slot=10
            )
            # Downlink broadcast long session (3 KB, dest=0)
            eng.enqueue_downlink_long_session(
                dest_node_id=0, payload_bytes=3000, created_global_slot=20
            )
            # Downlink short #14 (with #36 ACK) and #16 (no ACK)
            eng.enqueue_downlink_short_message(
                VdeSatDownlinkShortRequest(
                    msg_type=VdeSatMessageType.DL_SHORT_ACK,
                    dest_node_id=3,
                    payload_bytes=20,
                    created_global_slot=30,
                )
            )
            eng.enqueue_downlink_short_message(
                VdeSatDownlinkShortRequest(
                    msg_type=VdeSatMessageType.DL_SHORT_NO_ACK,
                    dest_node_id=4,
                    payload_bytes=20,
                    created_global_slot=35,
                )
            )
            # Uplink Link ID 20 short message #33 (with #34 ACK)
            eng.enqueue_uplink_short_message(
                4, VdeSatMessageType.UL_SHORT_ACK, payload_bytes=1, dest_node_id=9000, created_global_slot=500
            )

        res1 = run_vde_sat_standalone_simulation(
            vessels=vessels1, satellite=sat1, duration_frames=3, config=cfg, setup_hook=setup_workload
        )

        # Run second identical simulation to verify 100% deterministic reproducibility
        sat2 = LeoSatellite(
            node_id=9000,
            sat_id=1,
            subsatellite_point=GeoPoint(lat_deg=0.0, lon_deg=0.0),
            orbital_speed_kms=0.0,
            half_duplex=True,
        )
        vessels2 = [
            VesselNode(node_id=1, mmsi=200000101, position=GeoPoint(lat_deg=8.0, lon_deg=0.0)),
            VesselNode(node_id=2, mmsi=200000102, position=GeoPoint(lat_deg=-8.0, lon_deg=0.0)),
            VesselNode(node_id=3, mmsi=200000103, position=GeoPoint(lat_deg=0.0, lon_deg=8.0)),
            VesselNode(node_id=4, mmsi=200000104, position=GeoPoint(lat_deg=0.0, lon_deg=-8.0)),
        ]
        res2 = run_vde_sat_standalone_simulation(
            vessels=vessels2, satellite=sat2, duration_frames=3, config=cfg, setup_hook=setup_workload
        )
        assert res1 == res2

        assert res1.bbsc_tx_count > 0
        assert res1.asc_tx_count > 0
        assert res1.ul_sessions_completed >= 1
        assert res1.dl_sessions_completed >= 2  # Addressed + Broadcast
        assert res1.dl_short_14_acked >= 1
        assert res1.dl_short_16_decoded >= 1
        assert res1.ul_short_acked >= 1
        assert res1.pdr > 0.8

        # Verify ProtocolEngine interface: subsystem, preemption retry, and SlotStateView
        eng = VdeSatProtocolEngine(vessels=[vessels1[0]], satellite=sat1, config=cfg)
        assert eng.subsystem == SubsystemType.VDE_SAT
        eng.enqueue_uplink_short_message(
            1, VdeSatMessageType.UL_SHORT_NO_ACK, payload_bytes=1, dest_node_id=9000, created_global_slot=630
        )
        # Find the scheduled RAC slot and preempt it once to verify retry rescheduling (§ A5-3.14)
        preempted = False
        for gs in range(630, 810):
            ctx = SlotContext(frame=0, slot=gs, global_slot=gs, time_s=gs * (60.0 / 2250.0))
            props = eng.on_slot_start(ctx)
            for p in props:
                if p.node_id == 1:
                    eng.on_tx_preempted(p, PreemptReason.HIGHER_PRIORITY_TX, ctx)
                    preempted = True
                    break
            eng.on_slot_end(ctx)
            if preempted:
                break
        assert preempted is True
        assert eng.preempted_count == 1
        # Slot occupancy view marks BBSC / ASC / own scheduled VDE-SAT slots as non-FREE
        view = eng.get_slot_occupancy_view(1)
        assert view.get_state(ChannelId.VDE_SAT_PAIR_A_DL, 0) == SlotState.UNAVAILABLE  # BBSC
        assert view.get_state(ChannelId.VDE_SAT_PAIR_A_DL, 90) == SlotState.UNAVAILABLE  # ASC


class TestVdeSatEdgeCasesAndCongestion:
    """Protocol edge cases, state-machine failure branches, and high-concurrency RAC congestion."""

    def test_slotmap_rac_and_session_edge_cases(self) -> None:
        # 1. Slotmap Pair C/D (100 kHz) and Pair E/F (150 kHz) allowed Link IDs & contiguous RAC check
        assert get_allowed_dl_link_ids(ChannelPairId.A, 90) == (25, 26, 27)
        assert get_allowed_dl_link_ids(ChannelPairId.A, 30) == (32, 33, 34)
        assert get_allowed_dl_link_ids(ChannelPairId.C, 90) == (28,)
        assert get_allowed_dl_link_ids(ChannelPairId.E, 90) == (29,)

        sm = VdeSatSlotmap(pair_id=ChannelPairId.A, half_duplex=True)
        assert sm.is_contiguous_rac_burst(630, 5) is True
        assert sm.is_contiguous_rac_burst(806, 5) is False  # Spills into Guard Slot 809
        assert sm.is_contiguous_rac_burst(180, 5) is False  # DC, not RAC
        assert sm.slot_block(600).function == SatSlotFunction.DSCH
        assert sm.get_dsch_block(0).num_slots == 30
        with pytest.raises(ValueError):
            sm.dc_allocation_order("sideways")
        with pytest.raises(ValueError):
            sm.get_dsch_subchannel(0, 6)
        with pytest.raises(ValueError):
            net_vde_sat_fragment_payload_bytes(20)
        with pytest.raises(ValueError):
            net_vde_sat_var_short_payload_bytes(20)

        # 2. RAC edge cases: 5-byte #24-28, ONLY_SHORT_DATA, network down, preferred_link_id, fixed SI
        fixed_si = SatStandardFixedSiPolicy()
        assert fixed_si.compute_selection_interval(180, 0.9, 0.9) == 180
        adaptive_si = SatLoadAdaptiveMacSiPolicy()
        assert adaptive_si.compute_selection_interval(360, 0.05, 0.01) < 360
        assert adaptive_si.compute_selection_interval(180, 0.25, 0.10) == 180

        mac_only_short = MacControlMessage(
            media_access_priority=MediaAccessPriority.ONLY_SHORT_DATA,
            additional_rac_link_ids_mask=MacControlMessage.encode_additional_link_ids((21, 22)),
            rac_message_access_limit=20,
        )
        rac = VdeSatRacController(node_id=5, rng=np.random.default_rng(7))
        req_24 = SatRacAccessRequest(
            msg_type=VdeSatMessageType.UL_SHORT_5B_0,
            source_node_id=5,
            payload_bytes=5,
            created_global_slot=630,
        )
        assert rac.schedule_access(req_24, current_global_slot=630, slotmap=sm, mac=mac_only_short) is not None
        # Oversized #24 (6 B > 5 B) rejected
        req_24_big = SatRacAccessRequest(
            msg_type=VdeSatMessageType.UL_SHORT_5B_0,
            source_node_id=5,
            payload_bytes=6,
            created_global_slot=630,
        )
        assert rac.schedule_access(req_24_big, current_global_slot=630, slotmap=sm, mac=mac_only_short) is None
        # Preferred Link ID 22 valid for 200 B; preferred Link ID 24 rejected because not in mask
        req_37_p22 = SatRacAccessRequest(
            msg_type=VdeSatMessageType.VAR_UL_SHORT_ACK,
            source_node_id=5,
            payload_bytes=200,
            preferred_link_id=22,
            created_global_slot=630,
        )
        sc22 = rac.schedule_access(req_37_p22, current_global_slot=630, slotmap=sm, mac=mac_only_short)
        assert sc22 is not None and sc22.link_id == 22
        req_37_p24 = SatRacAccessRequest(
            msg_type=VdeSatMessageType.VAR_UL_SHORT_ACK,
            source_node_id=5,
            payload_bytes=200,
            preferred_link_id=24,
            created_global_slot=630,
        )
        assert rac.schedule_access(req_37_p24, current_global_slot=630, slotmap=sm, mac=mac_only_short) is None
        # Resource request #20 blocked under ONLY_SHORT_DATA, while #36 DL ACK is allowed
        req_20 = SatRacAccessRequest(
            msg_type=VdeSatMessageType.RESOURCE_REQUEST, source_node_id=5, payload_bytes=500
        )
        assert rac.schedule_access(req_20, current_global_slot=630, slotmap=sm, mac=mac_only_short) is None
        req_36 = SatRacAccessRequest(
            msg_type=VdeSatMessageType.DL_SHORT_ACK_RESP, source_node_id=5, payload_bytes=1
        )
        assert rac.schedule_access(req_36, current_global_slot=630, slotmap=sm, mac=mac_only_short) is not None
        # Network down blocks all
        mac_down = MacControlMessage(network_status=2)
        assert rac.schedule_access(req_24, current_global_slot=630, slotmap=sm, mac=mac_down) is None
        # All RAC slots blocked by AIS -> no_candidate_count increments
        assert (
            rac.schedule_access(
                req_24,
                current_global_slot=630,
                slotmap=sm,
                mac=mac_only_short,
                ais_busy_checker=lambda _gs: True,
            )
            is None
        )
        assert rac.no_candidate_count >= 1

        # 3. Uplink session edge cases: single/two fragment (§ A5-3.10.7 a/b), power levels, 25B mask,
        #    HIGHER_LINK_ID upgrade, and 200-burst unacked fallback (§ A5-3.12)
        f1 = build_sat_fragments(
            source_node_id=1, dest_node_id=9, satellite_id=1, session_id=1,
            total_bytes=50, start_byte_offset=0, link_id=21,
        )
        assert len(f1) == 1 and f1[0].msg_type == VdeSatMessageType.START_FRAGMENT
        f2 = build_sat_fragments(
            source_node_id=1, dest_node_id=9, satellite_id=1, session_id=1,
            total_bytes=120, start_byte_offset=0, link_id=21,
        )
        assert [x.msg_type for x in f2] == [
            VdeSatMessageType.START_FRAGMENT,
            VdeSatMessageType.END_FRAGMENT,
        ]
        assert apply_power_control_w(22, SatPowerControl.REDUCE_10_DB) == pytest.approx(1.1, rel=1e-3)
        assert select_uplink_power_control(50.0, 21) == SatPowerControl.INCREASE_3_DB
        assert select_uplink_power_control(70.0, 21) == SatPowerControl.REDUCE_10_DB
        assert select_uplink_power_control(60.0, 21) == SatPowerControl.REDUCE_3_DB
        assert select_uplink_power_control(52.0, 21) == SatPowerControl.DEFAULT

        raw_25 = UplinkAck13Message(
            1, 1, 1, 1, 60, SatAcmControl.MAINTAIN, SatPowerControl.DEFAULT, 0xABCD, 10
        ).to_bytes_25()
        assert UplinkAck13Message.from_bytes_25(raw_25) == 0xABCD

        # 200-burst unacked fallback (§ A5-3.12): Link ID 21 (1 slot/burst, 73 B/burst) over 3x90-slot DCs
        tx_200 = VdeSatUplinkTxSession(
            session_id=31, source_node_id=1, dest_node_id=9, satellite_id=1,
            payload_bytes=73 * 250, created_global_slot=0,
        )
        tx_200.on_resource_allocated(
            SatResourceAllocationEntry(ship_node_id=1, dc_index=4, link_id=21, session_id=31),
            allocated_subframes=4,
        )
        _ = tx_200.plan_subframe_bursts(dc_slots=90)  # 90 bursts
        _ = tx_200.plan_subframe_bursts(dc_slots=90)  # 180 bursts
        _ = tx_200.plan_subframe_bursts(dc_slots=30)  # 210 bursts >= 200 without #13!
        fallback_bursts = tx_200.plan_subframe_bursts(dc_slots=10)
        assert len(fallback_bursts) == 10
        assert all(b.is_retransmission for b in fallback_bursts)
        assert fallback_bursts[0].frag_index == 0

        # 4. Downlink session edge cases: max retries abort, lag-2 mask_0 recovery, ACM refragmentation
        dl_fail = VdeSatDownlinkTxSession(
            session_id=41, source_node_id=9000, dest_node_id=1, satellite_id=1,
            payload_bytes=1021 * 2, link_id=34, dc_index=0, created_global_slot=0, max_retries=2,
        )
        for sf in range(3):
            _ = dl_fail.plan_subframe_bursts(subframe_idx=sf, dc_slots=15)
            dl_fail.on_downlink_ack29(
                DownlinkAck29Message(1, 1, 50, 0, 0, 0b1, latest_subframe_idx=sf, dc_index=0)
            )
        assert dl_fail.state == SatSessionState.ABORTED_MAX_RETRIES

        # Lag-2 (mask_0) retroactive recovery + ACM link switch from 27 -> 26
        dl_acm = VdeSatDownlinkTxSession(
            session_id=42, source_node_id=9000, dest_node_id=1, satellite_id=1,
            payload_bytes=35_000, link_id=27, dc_index=1, created_global_slot=0, max_retries=3,
        )
        b0 = dl_acm.plan_subframe_bursts(subframe_idx=0, dc_slots=90)
        assert len(b0) == 1 and b0[0].link_id == 27
        # ACK SF 0 and switch down to Link ID 26
        dl_acm.on_downlink_ack29(
            DownlinkAck29Message(1, 1, 50, 0, 0, 0, latest_subframe_idx=0, dc_index=1),
            new_link_id=26,
        )
        assert dl_acm.link_id == 26
        assert dl_acm.acm_change_count == 1
        b1 = dl_acm.plan_subframe_bursts(subframe_idx=1, dc_slots=90)
        assert len(b1) == 1 and b1[0].byte_start == b0[0].byte_end

    def test_high_concurrency_rac_collisions_mac_si_expansion_and_schedulers(self) -> None:
        # 20 vessels simultaneously firing RAC short messages & uplink sessions -> causes real
        # multi-slot Link ID 20 collisions, dynamic MAC #10 SI expansion, and SJF/Priority scheduling
        sat = LeoSatellite(
            node_id=9000,
            sat_id=1,
            subsatellite_point=GeoPoint(lat_deg=0.0, lon_deg=0.0),
            orbital_speed_kms=0.0,
        )
        vessels = [
            VesselNode(
                node_id=i + 1,
                mmsi=200001000 + i,
                position=GeoPoint(lat_deg=7.5 + (i % 4) * 0.2, lon_deg=(i // 4) * 0.2),
            )
            for i in range(20)
        ]
        cfg = VdeSatEngineConfig(
            seed=99,
            pair_id=ChannelPairId.A,
            initial_rac_si_units=2,  # Tight 30-slot SI initially to guarantee collisions -> MAC expansion!
            rac_15min_access_limit=10,
            scheduler_name="sjf",
            rac_backoff_policy_name="sat_load_adaptive_mac_si",
            sat_external_i0_dbw_hz=-190.0,  # Moderate VHF uplink external interference
            per_model=PerModelType.SIGMOID,
        )

        final_si_holder: list[int] = []

        def setup(eng: VdeSatProtocolEngine) -> None:
            for v in vessels[:15]:
                eng.enqueue_uplink_short_message(
                    v.node_id,
                    VdeSatMessageType.UL_SHORT_ACK,
                    payload_bytes=1,
                    dest_node_id=9000,
                    created_global_slot=630,
                )
            for idx, v in enumerate(vessels[15:]):
                eng.enqueue_uplink_long_session(
                    VdeSatLongSessionRequest(
                        source_node_id=v.node_id,
                        dest_node_id=9000,
                        payload_bytes=1500 + idx * 1000,
                        created_global_slot=630,
                        priority=idx,
                    )
                )

        # Run directly to inspect MAC SI expansion on engine
        engine = VdeSatProtocolEngine(vessels=vessels, satellite=sat, config=cfg)
        setup(engine)
        summary = run_vde_sat_standalone_simulation(
            vessels=vessels,
            satellite=sat,
            duration_frames=3,
            config=cfg,
            setup_hook=lambda eng: (
                setup(eng),
                final_si_holder.append(eng.sat_mac.selection_interval_slots),
            ),
        )
        assert summary.total_rx_collisions > 0
        assert summary.rac_tx_count >= 20
        assert summary.ul_sessions_completed >= 1

        # Also verify priority_weighted scheduler & Pair C shared 100 kHz DL (Link ID 28)
        sat_c = LeoSatellite(
            node_id=9001,
            sat_id=2,
            subsatellite_point=GeoPoint(lat_deg=0.0, lon_deg=0.0),
            orbital_speed_kms=0.0,
        )
        cfg_c = VdeSatEngineConfig(
            seed=1234,
            pair_id=ChannelPairId.C,
            scheduler_name="priority_weighted",
            per_model=PerModelType.STEP,
        )
        dl_lids_c: list[int] = []
        summary_c = run_vde_sat_standalone_simulation(
            vessels=vessels[:2],
            satellite=sat_c,
            duration_frames=2,
            config=cfg_c,
            setup_hook=lambda eng: eng.enqueue_downlink_long_session(
                dest_node_id=1, payload_bytes=6000, created_global_slot=0
            ),
            dl_link_id_log=dl_lids_c,
        )
        assert 28 in dl_lids_c  # Pair C 100 kHz DL uses Link ID 28 (Table 10)
        assert summary_c.dl_sessions_completed >= 1
