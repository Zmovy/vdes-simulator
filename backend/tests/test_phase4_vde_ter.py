"""Phase 4 TDD test suite: ITU-R M.2092-2 Annex 4 VDE-TER Protocol Engine.

Covers:
1. Default 2250-slot Lower/Upper Leg TDMA slotmap (25 frames x 6 channels x 15 slots, Figs. 27-28)
2. 5-level AIS/ASM-protection RAC candidate slot selection (§ A4-4.21.1) & cross-layer SlotStateView
3. Logical channel use map 3-frame idle release (§ A4-4.24) & current-frame-only idle LC borrowing (§ A4-4.25)
4. Short data messages #92 (ACK + max 3 retries) & #93 (no ACK / broadcast) (§ A4-4.20-4.22)
5. Long data session handshake #90 -> #4 (delay >= 1) -> #74/#75/#76 (<= 14 frags) -> #13 (3-frame redundant masks, max 3 retries, 3-frame loss abort) (§ A4-4.17-4.18)
6. CQI/ACM same-bandwidth rate adaptation (19 -> 18 -> 17 -> 18 -> 19) & re-fragmentation (§ A4-4.7)
7. Single-vessel 1-LC cap (§ A4-4.19.1), AIS conflict fragment reduction, and inside-vs-outside service area S2S (§ A4-4.3, § A4-4.26)
8. Idle LC borrowing toggle (`enable_idle_lc_borrowing`) capacity/PDR gain under concurrent RAC load
9. Duplex/Simplex operation, pluggable schedulers/backoff ABCs, and deterministic reproducibility
"""

from __future__ import annotations

import numpy as np
import pytest

from vdes_sim.core.constants import SLOTS_PER_FRAME
from vdes_sim.core.entities import ShoreStation, VesselNode
from vdes_sim.core.types import (
    ChannelId,
    GeoPoint,
    PerModelType,
    PreemptReason,
    SlotContext,
    SlotState,
    SlotStateView,
    SubsystemType,
    TxPriority,
    TxProposal,
)
from vdes_sim.phy.link_budget import sinr_to_cqi
from vdes_sim.plugins.base import (
    DEFAULT_PLUGIN_REGISTRY,
    BaseAcmPolicy,
    BaseRacBackoffPolicy,
    BaseResourceScheduler,
)
from vdes_sim.protocols.vde_ter.acm import (
    AcmOrEdnCommand,
    FixedLinkIdAcm,
    FifoScheduler,
    LoadAdaptiveMacSiPolicy,
    PriorityWeightedScheduler,
    ShortestJobFirstScheduler,
    StandardFixedSiPolicy,
    ThresholdHysteresisAcm,
    get_allowed_link_ids_for_bandwidth,
    net_fragment_payload_bytes,
    refragment_remaining_bytes,
)
from vdes_sim.protocols.vde_ter.engine import (
    VdeTerEngineConfig,
    VdeTerLongSessionRequest,
    VdeTerProtocolEngine,
    VdeTerShortMessageRequest,
    run_vde_ter_standalone_simulation,
)
from vdes_sim.protocols.vde_ter.session import (
    AckNackMessage,
    ResourceAllocationMessage,
    SessionState,
    VdeTerRxSession,
    VdeTerTxSession,
)
from vdes_sim.protocols.vde_ter.slotmap import (
    VDE_TER_BBSC_LINK_ID,
    VDE_TER_DEFAULT_RAC_SI_SLOTS,
    VDE_TER_LC_IDLE_RELEASE_FRAMES,
    LogicalChannelUseMap,
    SlotFunction,
    VdeTerMessageType,
    VdeTerSlotmap,
    select_vde_ter_rac_candidates,
    slot_to_tdma_coords,
    tdma_coords_to_slot,
)


class TestVdeTerSlotmapAndRacSelection:
    """Tests for default Lower/Upper Leg slotmap, LC use map, and 5-level RAC selection."""

    def test_vde_ter_default_slotmap_2250(self) -> None:
        """Verify 25 TDMA frames x 6 channels x 15 slots = 2250 and exact Figs. 27-28 LCs."""
        slotmap = VdeTerSlotmap.default()

        # Verify bijective coordinate conversion across all 2250 slots in frame 0 & frame 1
        for gslot in range(0, SLOTS_PER_FRAME * 2):
            c = slot_to_tdma_coords(gslot)
            assert 0 <= c.tdma_frame < 25
            assert 0 <= c.tdma_channel < 6
            assert 0 <= c.tdma_slot < 15
            assert tdma_coords_to_slot(c.frame, c.tdma_frame, c.tdma_channel, c.tdma_slot) == gslot

        # Lower Leg (PC0, Fig. 27): 25 frames * (3 BBSC + 12 RAC + 5*14 DC + 5*1 DSCH) = 2250
        lower_counts = slotmap.summary_counts(ChannelId.VDE_TER_LOWER)
        assert sum(lower_counts.values()) == SLOTS_PER_FRAME
        assert lower_counts[SlotFunction.BBSC] == 25 * 3
        assert lower_counts[SlotFunction.RAC] == 25 * 12
        assert lower_counts[SlotFunction.ASC] == 0
        assert lower_counts[SlotFunction.DC] == 25 * 5 * 14
        assert lower_counts[SlotFunction.DSCH] == 25 * 5 * 1

        # Verify Lower Leg exact LC IDs in TDMA frame 0 (Fig. 27)
        for tdma_slot in range(3):
            entry = slotmap.get_entry(ChannelId.VDE_TER_LOWER, tdma_slot * 6 + 0)
            assert entry.function == SlotFunction.BBSC
            assert entry.lc_id == 0
        for tdma_slot in range(3, 15):
            entry = slotmap.get_entry(ChannelId.VDE_TER_LOWER, tdma_slot * 6 + 0)
            assert entry.function == SlotFunction.RAC
            assert entry.lc_id == 1
        for tdma_ch in range(1, 6):
            expected_dc_lc = 2 * tdma_ch
            expected_dsch_lc = 2 * tdma_ch + 1
            for tdma_slot in range(14):
                e = slotmap.get_entry(ChannelId.VDE_TER_LOWER, tdma_slot * 6 + tdma_ch)
                assert e.function == SlotFunction.DC
                assert e.lc_id == expected_dc_lc
            e_dsch = slotmap.get_entry(ChannelId.VDE_TER_LOWER, 14 * 6 + tdma_ch)
            assert e_dsch.function == SlotFunction.DSCH
            assert e_dsch.lc_id == expected_dsch_lc

        # Upper Leg (PC1, Fig. 28): 25 frames * (3 BBSC + 6 RAC + 6 ASC + 5*14 DC + 5*1 DSCH) = 2250
        upper_counts = slotmap.summary_counts(ChannelId.VDE_TER_UPPER)
        assert sum(upper_counts.values()) == SLOTS_PER_FRAME
        assert upper_counts[SlotFunction.BBSC] == 25 * 3
        assert upper_counts[SlotFunction.RAC] == 25 * 6
        assert upper_counts[SlotFunction.ASC] == 25 * 6
        assert upper_counts[SlotFunction.DC] == 25 * 5 * 14
        assert upper_counts[SlotFunction.DSCH] == 25 * 5 * 1

        # Verify Upper Leg TDMA 0 alternating RAC (LC 13: slots 18,30,42,54,66,78) & ASC (LC 14: 24,36,48,60,72,84)
        for tdma_slot in range(3):
            e = slotmap.get_entry(ChannelId.VDE_TER_UPPER, tdma_slot * 6 + 0)
            assert e.function == SlotFunction.BBSC and e.lc_id == 12
        for tdma_slot in range(3, 15):
            e = slotmap.get_entry(ChannelId.VDE_TER_UPPER, tdma_slot * 6 + 0)
            if (tdma_slot - 3) % 2 == 0:
                assert e.function == SlotFunction.RAC and e.lc_id == 13
            else:
                assert e.function == SlotFunction.ASC and e.lc_id == 14
        for tdma_ch in range(1, 6):
            assert slotmap.get_entry(ChannelId.VDE_TER_UPPER, tdma_ch).lc_id == 13 + 2 * tdma_ch
            assert slotmap.get_entry(ChannelId.VDE_TER_UPPER, 14 * 6 + tdma_ch).lc_id == 14 + 2 * tdma_ch

        assert VDE_TER_BBSC_LINK_ID == 11

    def test_logical_channel_use_map_3frame_idle_release_and_borrow_scope(self) -> None:
        """Verify § A4-4.24 3-frame idle LC release and § A4-4.25 current-TDMA-frame-only borrowing."""
        slotmap = VdeTerSlotmap.default()
        lc_map = LogicalChannelUseMap(slotmap)

        # Initially all data LCs are free
        assert lc_map.is_lc_free(2, current_tdma_frame=0)
        assert lc_map.is_lc_free(15, current_tdma_frame=0)

        # External #4 received at TDMA frame 0 with delay=1 -> active in frame 1
        lc_map.mark_external_assigned(lc_id=2, rx_tdma_frame=0, delay=1, owner_node_id=101)
        # Reserved during frames 1, 2, 3 (3 consecutive TDMA frames without renewed #4)
        assert not lc_map.is_lc_free(2, current_tdma_frame=1)
        assert not lc_map.is_lc_free(2, current_tdma_frame=2)
        assert not lc_map.is_lc_free(2, current_tdma_frame=3)
        # Released to FREE at frame 1 + 3 = 4
        assert VDE_TER_LC_IDLE_RELEASE_FRAMES == 3
        assert lc_map.is_lc_free(2, current_tdma_frame=4)

        # Internal assignment holds current TDMA frame + following 3 TDMA frames (§ A4-4.24)
        lc_map.mark_internal_assigned(lc_id=4, tdma_frame=5)
        for f in (5, 6, 7, 8):
            assert not lc_map.is_lc_free(4, current_tdma_frame=f)
        assert lc_map.is_lc_free(4, current_tdma_frame=9)

        # § A4-4.25: idle LC borrowing MUST ONLY include remaining DC slots of FREE LCs in the
        # CURRENT TDMA frame (frame 0: slots 0..89), NEVER next TDMA frame (slots >= 90)
        sel_off = select_vde_ter_rac_candidates(
            slotmap,
            ChannelId.VDE_TER_LOWER,
            current_global_slot=0,
            si_slots=VDE_TER_DEFAULT_RAC_SI_SLOTS,
            lc_use_map=lc_map,
            enable_idle_lc_borrowing=False,
        )
        sel_on = select_vde_ter_rac_candidates(
            slotmap,
            ChannelId.VDE_TER_LOWER,
            current_global_slot=0,
            si_slots=VDE_TER_DEFAULT_RAC_SI_SLOTS,
            lc_use_map=lc_map,
            enable_idle_lc_borrowing=True,
        )
        assert sel_off.sufficient and sel_on.sufficient
        borrowed = [c for c in sel_on.candidates if c.is_borrowed_lc]
        assert len(borrowed) > 0
        # Every borrowed slot must strictly belong to current TDMA frame 0 (global_slot < 90)
        assert all(0 <= c.global_slot < 90 for c in borrowed)
        # All 5 Lower Leg LCs are free in frame 0 -> 5 * 14 = 70 borrowed slots
        assert len(borrowed) == 5 * 14

        # In frame 1, LC 2 is externally reserved -> only 4 free LCs -> 4 * 14 = 56 borrowed slots
        sel_f1 = select_vde_ter_rac_candidates(
            slotmap,
            ChannelId.VDE_TER_LOWER,
            current_global_slot=90,
            si_slots=VDE_TER_DEFAULT_RAC_SI_SLOTS,
            lc_use_map=lc_map,
            enable_idle_lc_borrowing=True,
        )
        borrowed_f1 = [c for c in sel_f1.candidates if c.is_borrowed_lc]
        assert len(borrowed_f1) == 4 * 14
        assert all(90 <= c.global_slot < 180 for c in borrowed_f1)
        assert all(
            slotmap.get_entry(ChannelId.VDE_TER_LOWER, c.global_slot % SLOTS_PER_FRAME).lc_id != 2
            for c in borrowed_f1
        )

    def test_rac_five_level_ais_asm_protection_and_cross_layer(self) -> None:
        """Verify § A4-4.21.1 Rules 1->5 progressive accumulation, >=8 threshold, and reschedule."""
        slotmap = VdeTerSlotmap.default()
        # Native Lower Leg RAC slots in [0, 90): 12 slots -> global slots 18,24,30,36,42,48,54,60,66,72,78,84
        rac_slots = [18, 24, 30, 36, 42, 48, 54, 60, 66, 72, 78, 84]

        # Build external SlotStateView across AIS1/AIS2/ASM1/ASM2:
        # 2 slots Rule 1 (all free), 2 slots Rule 2 (1 ASM alloc), 2 slots Rule 3 (2 ASM alloc),
        # 2 slots Rule 4 (1 AIS avail), 2 slots Rule 5 (2 AIS avail), 2 slots UNAVAILABLE (AIS TX)
        ais1: dict[int, SlotState] = {}
        ais2: dict[int, SlotState] = {}
        asm1: dict[int, SlotState] = {}
        asm2: dict[int, SlotState] = {}

        # Rule 1: 18, 24 (all free)
        # Rule 2: 30, 36 (ASM1 allocated)
        for s in (30, 36):
            asm1[s] = SlotState.ALLOCATED
        # Rule 3: 42, 48 (both ASM1 & ASM2 allocated)
        for s in (42, 48):
            asm1[s] = SlotState.ALLOCATED
            asm2[s] = SlotState.ALLOCATED
        # Rule 4: 54, 60 (AIS1 available, AIS2 free, ASM1 allocated)
        for s in (54, 60):
            ais1[s] = SlotState.AVAILABLE
            asm1[s] = SlotState.ALLOCATED
        # Rule 5: 66, 72 (both AIS1 & AIS2 available)
        for s in (66, 72):
            ais1[s] = SlotState.AVAILABLE
            ais2[s] = SlotState.AVAILABLE
        # Excluded: 78, 84 (AIS1 UNAVAILABLE / INTERNAL_TX)
        ais1[78] = SlotState.UNAVAILABLE
        ais1[84] = SlotState.INTERNAL_TX

        ext_view = SlotStateView(
            node_id=1,
            states_by_channel={
                ChannelId.AIS1: ais1,
                ChannelId.AIS2: ais2,
                ChannelId.ASM1: asm1,
                ChannelId.ASM2: asm2,
            },
        )

        # Within SI=90, Rules 1+2+3+4 yield exactly 2+2+2+2 = 8 candidates -> MUST stop at Rule 4!
        sel = select_vde_ter_rac_candidates(
            slotmap,
            ChannelId.VDE_TER_LOWER,
            current_global_slot=0,
            si_slots=90,
            external_view=ext_view,
            min_candidates=8,
        )
        assert sel.sufficient
        assert sel.highest_rule_used == 4
        selected_gslots = [c.global_slot for c in sel.candidates]
        assert selected_gslots == [18, 24, 30, 36, 42, 48, 54, 60]
        # Rule 5 slots (66, 72) and UNAVAILABLE slots (78, 84) must NOT be included
        assert 66 not in selected_gslots and 78 not in selected_gslots

        # If we also mark 54, 60, 66 UNAVAILABLE -> only 7 eligible across all 5 rules -> reschedule!
        ais1[54] = SlotState.UNAVAILABLE
        ais1[60] = SlotState.UNAVAILABLE
        ais1[66] = SlotState.UNAVAILABLE
        sel_short = select_vde_ter_rac_candidates(
            slotmap,
            ChannelId.VDE_TER_LOWER,
            current_global_slot=0,
            si_slots=90,
            external_view=ext_view,
            min_candidates=8,
        )
        assert not sel_short.sufficient
        assert sel_short.reschedule_required
        assert sel_short.found_count == 7


class TestVdeTerAcmAndSessionStateMachine:
    """Tests for ACM rate adaptation, re-fragmentation, and long-session 3-frame redundant ARQ."""

    def test_acm_rate_adaptation_and_refragmentation(self) -> None:
        """Verify 100 kHz ACM drops 19->18->17 on SNR degradation and re-fragments unacked bytes."""
        allowed = get_allowed_link_ids_for_bandwidth(100)
        assert allowed == (17, 18, 19)
        assert net_fragment_payload_bytes(17) == 216
        assert net_fragment_payload_bytes(18) == 486
        assert net_fragment_payload_bytes(19) == 684

        acm = ThresholdHysteresisAcm(upgrade_margin_db=2.0, downgrade_margin_db=0.5)
        assert isinstance(acm, BaseAcmPolicy)
        assert DEFAULT_PLUGIN_REGISTRY.get("acm", "threshold_hysteresis") is ThresholdHysteresisAcm
        assert DEFAULT_PLUGIN_REGISTRY.get("acm", "fixed_link_id") is FixedLinkIdAcm

        # Table 38 Field 10: MUST NOT change Link ID when all_acked is False (NACK mask != 0)
        low_cqi = sinr_to_cqi(5.0)
        assert acm.select_link_id(19, low_cqi, allowed, all_acked=False) == 19

        # When all_acked=True and SINR drops to 8.5 dB (< 10.2 + 0.5 for Link 19), drop 19 -> 18
        mid_cqi = sinr_to_cqi(8.5)
        lid_step1 = acm.select_link_id(19, mid_cqi, allowed, all_acked=True)
        assert lid_step1 == 18

        # Further SINR drop to 5.0 dB (< 7.9 + 0.5 for Link 18), drop 18 -> 17
        lid_step2 = acm.select_link_id(18, low_cqi, allowed, all_acked=True)
        assert lid_step2 == 17

        # Recovery to high SINR 13.0 dB steps back up 17 -> 18 -> 19 (never leaves 100 kHz tier)
        high_cqi = sinr_to_cqi(13.0)
        assert acm.select_link_id(17, high_cqi, allowed, all_acked=True) == 18
        assert acm.select_link_id(18, high_cqi, allowed, all_acked=True) == 19

        # Test exact byte-preserving re-fragmentation during a live TxSession (10 000 bytes)
        tx_sess = VdeTerTxSession(
            session_id=1,
            source_id=10,
            dest_id=1,
            total_payload_bytes=10_000,
            initial_link_id=19,
            bandwidth_khz=100,
            created_global_slot=0,
        )
        alloc = ResourceAllocationMessage(
            source_id=1, dest_id=10, lc_tx=2, lc_rx=16, link_id=19, tdma_frame_delay=1
        )
        tx_sess.on_resource_allocated(alloc, current_tdma_frame=0)

        # Frame 1: transmit 14 fragments at Link ID 19 (684 B/frag -> 9576 B)
        frags_f1 = tx_sess.prepare_frame_fragments(tdma_frame=1)
        assert len(frags_f1) == 14
        assert frags_f1[0].msg_type == VdeTerMessageType.START_FRAGMENT
        assert frags_f1[-1].msg_type == VdeTerMessageType.END_FRAGMENT
        assert frags_f1[-1].continue_resource_usage is True
        assert sum(f.byte_end - f.byte_start for f in frags_f1) == 14 * 684

        # Receive ACK #13 for frame 1 (all ACKed, mask_2=0) with DECREASE_LINK_ID (19 -> 18)
        cont_alloc = ResourceAllocationMessage(
            source_id=1, dest_id=10, lc_tx=2, lc_rx=16, link_id=18, tdma_frame_delay=1
        )
        tx_sess.on_ack_nack(
            AckNackMessage(
                source_id=1,
                dest_id=10,
                session_id=1,
                mask_0=0,
                mask_1=0,
                mask_2=0,
                cqi=mid_cqi,
                acm_or_edn=AcmOrEdnCommand.DECREASE_LINK_ID,
                tdma_frame=1,
            ),
            current_tdma_frame=1,
            continuation_alloc=cont_alloc,
        )
        assert tx_sess.current_link_id == 18

        # Remaining bytes = 10000 - 9576 = 424 bytes -> fits in 1 fragment at Link ID 18 (486 B)
        # Let's also verify refragment_remaining_bytes directly across Link ID 18 -> 17
        re_frags_17 = refragment_remaining_bytes(
            total_bytes=10_000, acked_bytes=9_576, new_link_id=17, start_frag_num=14
        )
        assert len(re_frags_17) == 2  # ceil(424 / 216) = 2
        assert re_frags_17[0].byte_start == 9_576 and re_frags_17[0].byte_end == 9_792
        assert re_frags_17[1].byte_start == 9_792 and re_frags_17[1].byte_end == 10_000

        frags_f2 = tx_sess.prepare_frame_fragments(tdma_frame=2)
        assert len(frags_f2) == 1
        assert frags_f2[0].msg_type == VdeTerMessageType.START_FRAGMENT  # 1-frag rule § A4-4.17
        assert frags_f2[0].link_id == 18
        assert frags_f2[0].byte_start == 9_576 and frags_f2[0].byte_end == 10_000

    def test_long_session_handshake_and_3frame_redundant_ack(self) -> None:
        """Verify #90->#4(delay>=1)->14 frags->#13, single #13 loss recovery, and 3-frame loss abort."""
        # Reject invalid delay == 0 (§ A4-4.23, Table 37)
        with pytest.raises(ValueError, match="tdma_frame_delay"):
            ResourceAllocationMessage(
                source_id=1, dest_id=10, lc_tx=2, lc_rx=16, link_id=17, tdma_frame_delay=0
            )

        # Scenario A: Single #13 ACK lost in frame 1, recovered via mask_1 in frame 2!
        total_bytes = 216 * 20  # 20 fragments at Link ID 17 -> 14 in frame 1, 6 in frame 2
        tx = VdeTerTxSession(
            session_id=7,
            source_id=10,
            dest_id=1,
            total_payload_bytes=total_bytes,
            initial_link_id=17,
            bandwidth_khz=100,
            created_global_slot=18,
        )
        rx = VdeTerRxSession(
            session_id=7,
            source_id=10,
            dest_id=1,
            link_id=17,
            bandwidth_khz=100,
            acm_policy=FixedLinkIdAcm(),
        )
        tx.on_resource_request_sent(global_slot=18)
        assert tx.state == SessionState.WAIT_ALLOCATION

        alloc = ResourceAllocationMessage(
            source_id=1, dest_id=10, lc_tx=2, lc_rx=16, link_id=17, tdma_frame_delay=1, session_id=7
        )
        tx.on_resource_allocated(alloc, current_tdma_frame=0)
        assert tx.state == SessionState.SCHEDULED
        assert tx.next_tx_tdma_frame == 1

        # Frame 1: send 14 fragments, drop fragment index 9 (0x0200 per Table 38 example!)
        f1_batch = tx.prepare_frame_fragments(tdma_frame=1)
        assert len(f1_batch) == 14
        for idx, frag in enumerate(f1_batch):
            if idx != 9:
                rx.on_fragment_received(frag, tdma_frame=1, cqi=100)
        ack_f1 = rx.build_ack_nack(tdma_frame=1)
        assert ack_f1.mask_2 == (1 << 9)  # 0x0200 exactly as in Table 38!

        # Simulate #13 from frame 1 LOST on DSCH -> transmitter assumes OK and continues in frame 2
        tx.on_ack_missed(tdma_frame=1)
        assert tx.state == SessionState.TRANSMITTING
        assert tx.consecutive_missed_acks == 1

        # Frame 2: send remaining 6 new fragments (all received OK by rx)
        f2_batch = tx.prepare_frame_fragments(tdma_frame=2)
        assert len(f2_batch) == 6
        for frag in f2_batch:
            rx.on_fragment_received(frag, tdma_frame=2, cqi=100)
        ack_f2 = rx.build_ack_nack(tdma_frame=2)
        assert ack_f2.mask_2 == 0
        assert ack_f2.mask_1 == (1 << 9)  # Redundant mask for frame 1!

        # Transmitter receives ack_f2 -> recovers NACK for frame 1 fragment index 9 via mask_1!
        cont_alloc = ResourceAllocationMessage(
            source_id=1, dest_id=10, lc_tx=2, lc_rx=16, link_id=17, tdma_frame_delay=1, session_id=7
        )
        tx.on_ack_nack(ack_f2, current_tdma_frame=2, continuation_alloc=cont_alloc)
        assert tx.consecutive_missed_acks == 0
        assert tx.state == SessionState.TRANSMITTING
        assert len(tx.pending_retransmits) == 1
        assert tx.pending_retransmits[0].frag_num == f1_batch[9].frag_num

        # Frame 3: retransmit only the 1 lost fragment -> receiver ACKs -> session COMPLETED!
        f3_batch = tx.prepare_frame_fragments(tdma_frame=3)
        assert len(f3_batch) == 1
        assert f3_batch[0].frag_num == f1_batch[9].frag_num
        rx.on_fragment_received(f3_batch[0], tdma_frame=3, cqi=100)
        ack_f3 = rx.build_ack_nack(tdma_frame=3)
        assert ack_f3.mask_2 == 0
        tx.on_ack_nack(ack_f3, current_tdma_frame=3)
        assert tx.state == SessionState.COMPLETED
        assert tx.acked_bytes == total_bytes
        assert rx.unique_received_bytes == total_bytes

        # Scenario B: 3 consecutive TDMA frames without #13 -> immediate session abort (§ A4-4.18)
        tx_abort = VdeTerTxSession(
            session_id=8,
            source_id=10,
            dest_id=1,
            total_payload_bytes=216 * 50,
            initial_link_id=17,
            bandwidth_khz=100,
            created_global_slot=0,
        )
        tx_abort.on_resource_allocated(alloc, current_tdma_frame=0)
        for f in (1, 2, 3):
            tx_abort.prepare_frame_fragments(tdma_frame=f)
            tx_abort.on_ack_missed(tdma_frame=f)
        assert tx_abort.state == SessionState.FAILED
        assert tx_abort.failure_reason == "aborted_no_ack"


class TestVdeTerEngineEndToEnd:
    """End-to-end integration tests for VdeTerProtocolEngine and standalone simulation."""

    def test_short_messages_92_93_and_retry(self) -> None:
        """Verify #92 requires ACK with max 3 retries (4 total TXs) and #93 broadcast has no ACK."""
        shore = ShoreStation(
            node_id=1, mmsi=1000001, position=GeoPoint(31.20, 121.50), coverage_radius_nm=25.0
        )
        vessel_near = VesselNode(
            node_id=10, mmsi=2000010, position=GeoPoint(31.22, 121.52)
        )
        vessel_far = VesselNode(
            node_id=20, mmsi=2000020, position=GeoPoint(33.50, 125.00)  # Far out of RF range -> no ACK
        )

        # Case 1: In-range #92 (with ACK) + #93 (broadcast, no ACK)
        short_reqs = [
            (
                10,
                VdeTerShortMessageRequest(
                    msg_type=VdeTerMessageType.SHORT_DATA_ACK,
                    payload_bytes=40,
                    created_global_slot=10,
                    dest_node_id=1,
                ),
            ),
            (
                10,
                VdeTerShortMessageRequest(
                    msg_type=VdeTerMessageType.SHORT_DATA_NO_ACK,
                    payload_bytes=40,
                    created_global_slot=400,
                    dest_node_id=0,
                ),
            ),
        ]
        summary_ok = run_vde_ter_standalone_simulation(
            vessels=[vessel_near],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(seed=101, per_model=PerModelType.STEP),
            short_messages=short_reqs,
        )
        assert summary_ok.short_msg_92_acked == 1
        assert summary_ok.short_msg_92_failed == 0
        assert summary_ok.short_msg_93_tx == 1
        assert summary_ok.short_msg_93_decoded >= 1

        # Case 2: Out-of-range #92 -> must attempt 1 initial + 3 retries = 4 RAC TXs, then fail
        # And #93 -> must transmit exactly 1 time with 0 retries
        retry_reqs = [
            (
                20,
                VdeTerShortMessageRequest(
                    msg_type=VdeTerMessageType.SHORT_DATA_ACK,
                    payload_bytes=40,
                    created_global_slot=5,
                    dest_node_id=1,
                ),
            ),
        ]
        summary_fail = run_vde_ter_standalone_simulation(
            vessels=[vessel_far],
            shore_stations=[shore],
            duration_frames=2,
            config=VdeTerEngineConfig(seed=102, per_model=PerModelType.STEP),
            short_messages=retry_reqs,
        )
        assert summary_fail.short_msg_92_acked == 0
        assert summary_fail.short_msg_92_failed == 1
        assert summary_fail.rac_tx_count == 4  # 1 initial + 3 retries (§ A4-4.21, § A4-4.27)

        bcast_reqs = [
            (
                20,
                VdeTerShortMessageRequest(
                    msg_type=VdeTerMessageType.SHORT_DATA_NO_ACK,
                    payload_bytes=40,
                    created_global_slot=5,
                    dest_node_id=0,
                ),
            ),
        ]
        summary_bcast = run_vde_ter_standalone_simulation(
            vessels=[vessel_far],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(seed=103, per_model=PerModelType.STEP),
            short_messages=bcast_reqs,
        )
        assert summary_bcast.short_msg_93_tx == 1
        assert summary_bcast.rac_tx_count == 1  # No ACK wait, no retries

    def test_single_lc_cap_and_service_area_s2s(self) -> None:
        """Verify 1-LC per-vessel cap (§ A4-4.19.1) and inside-shore-relay vs outside-direct S2S."""
        shore = ShoreStation(
            node_id=1, mmsi=1000001, position=GeoPoint(31.20, 121.50), coverage_radius_nm=25.0
        )
        # Pair inside service area (~3 NM from shore)
        v_in_a = VesselNode(node_id=10, mmsi=2000010, position=GeoPoint(31.22, 121.52))
        v_in_b = VesselNode(node_id=11, mmsi=2000011, position=GeoPoint(31.23, 121.53))

        # 1) Single vessel submits 2 concurrent long sessions -> must never hold > 1 active LC simultaneously
        engine = VdeTerProtocolEngine(
            vessels=[v_in_a, v_in_b],
            shore_stations=[shore],
            config=VdeTerEngineConfig(seed=201, max_lcs_per_vessel=1, per_model=PerModelType.STEP),
        )
        engine.enqueue_long_session(
            10, VdeTerLongSessionRequest(dest_node_id=1, payload_bytes=8_000, created_global_slot=10)
        )
        engine.enqueue_long_session(
            10, VdeTerLongSessionRequest(dest_node_id=1, payload_bytes=8_000, created_global_slot=15)
        )
        summary_cap = run_vde_ter_standalone_simulation(
            vessels=[v_in_a, v_in_b],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(seed=201, max_lcs_per_vessel=1, per_model=PerModelType.STEP),
            engine=engine,
        )
        assert engine.max_concurrent_lcs_observed(10) <= 1
        assert summary_cap.long_sessions_completed == 2
        assert summary_cap.long_session_payload_bytes_delivered == 16_000

        # 2) Ship-to-Ship INSIDE shore control service area -> MUST relay via shore station (§ A4-4.3)
        summary_s2s_in = run_vde_ter_standalone_simulation(
            vessels=[v_in_a, v_in_b],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(seed=202, per_model=PerModelType.STEP),
            long_sessions=[
                (
                    10,
                    VdeTerLongSessionRequest(
                        dest_node_id=11, payload_bytes=5_000, created_global_slot=10
                    ),
                )
            ],
        )
        assert summary_s2s_in.s2s_shore_relayed_sessions == 1
        assert summary_s2s_in.s2s_direct_sessions == 0
        assert summary_s2s_in.long_sessions_completed == 1
        assert summary_s2s_in.long_session_payload_bytes_delivered == 5_000

        # 3) Ship-to-Ship OUTSIDE shore control service area (~60 NM away) -> direct #90 -> #4 (§ A4-4.26)
        v_out_a = VesselNode(node_id=20, mmsi=2000020, position=GeoPoint(32.20, 121.50))
        v_out_b = VesselNode(node_id=21, mmsi=2000021, position=GeoPoint(32.22, 121.52))
        summary_s2s_out = run_vde_ter_standalone_simulation(
            vessels=[v_out_a, v_out_b],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(seed=203, per_model=PerModelType.STEP),
            long_sessions=[
                (
                    20,
                    VdeTerLongSessionRequest(
                        dest_node_id=21, payload_bytes=5_000, created_global_slot=10
                    ),
                )
            ],
        )
        assert summary_s2s_out.s2s_direct_sessions == 1
        assert summary_s2s_out.s2s_shore_relayed_sessions == 0
        assert summary_s2s_out.long_sessions_completed == 1
        assert summary_s2s_out.long_session_payload_bytes_delivered == 5_000

    def test_idle_lc_borrowing_toggle(self) -> None:
        """Under high concurrent short-message burst, enable_idle_lc_borrowing=True boosts PDR."""
        shore = ShoreStation(
            node_id=1, mmsi=1000001, position=GeoPoint(31.20, 121.50), coverage_radius_nm=25.0
        )
        # 40 vessels equidistant (~3 NM) from shore so equal received power causes true RAC collisions
        vessels: list[VesselNode] = []
        short_msgs: list[tuple[int, VdeTerShortMessageRequest]] = []
        for i in range(40):
            angle = 2.0 * np.pi * i / 40.0
            lat = 31.20 + 0.045 * np.cos(angle)
            lon = 121.50 + 0.045 * np.sin(angle)
            vessels.append(VesselNode(node_id=100 + i, mmsi=3000100 + i, position=GeoPoint(lat, lon)))
            # All 40 vessels generate concurrent #93 short messages in 4 bursts across 1 minute
            for burst in range(4):
                short_msgs.append(
                    (
                        100 + i,
                        VdeTerShortMessageRequest(
                            msg_type=VdeTerMessageType.SHORT_DATA_NO_ACK,
                            payload_bytes=32,
                            created_global_slot=burst * 450 + 2,
                            dest_node_id=1,
                        ),
                    )
                )

        summary_off = run_vde_ter_standalone_simulation(
            vessels=vessels,
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(
                seed=301,
                enable_idle_lc_borrowing=False,
                rac_selection_interval_slots=90,  # Tight 1-TDMA-frame burst window
                per_model=PerModelType.STEP,
            ),
            short_messages=short_msgs,
        )
        summary_on = run_vde_ter_standalone_simulation(
            vessels=vessels,
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(
                seed=301,
                enable_idle_lc_borrowing=True,
                rac_selection_interval_slots=90,
                per_model=PerModelType.STEP,
            ),
            short_messages=short_msgs,
        )

        assert summary_off.borrowed_lc_rac_tx_count == 0
        assert summary_on.borrowed_lc_rac_tx_count > 0
        # Borrowing idle LC slots dramatically lowers RAC collisions and improves short-msg PDR
        assert summary_on.short_msg_93_decoded > summary_off.short_msg_93_decoded
        pdr_off = summary_off.short_msg_93_decoded / max(1, summary_off.short_msg_93_tx)
        pdr_on = summary_on.short_msg_93_decoded / max(1, summary_on.short_msg_93_tx)
        assert pdr_on > pdr_off + 0.15

    def test_duplex_simplex_ais_conflict_avoidance_plugins_and_determinism(self) -> None:
        """Verify Simplex vs Duplex, AIS conflict fragment reduction, plugins, and determinism."""
        # 1) Verify built-in scheduler & RAC backoff plugins match DESIGN.md § 4 ABCs
        fifo = FifoScheduler()
        sjf = ShortestJobFirstScheduler()
        prio = PriorityWeightedScheduler()
        assert isinstance(fifo, BaseResourceScheduler)
        assert isinstance(sjf, BaseResourceScheduler)
        assert isinstance(prio, BaseResourceScheduler)
        reqs = [
            {"id": 1, "created_slot": 10, "payload_bytes": 10000, "priority": 2},
            {"id": 2, "created_slot": 12, "payload_bytes": 1000, "priority": 1},
            {"id": 3, "created_slot": 5, "payload_bytes": 5000, "priority": 3},
        ]
        assert [r["id"] for r in fifo.select_requests(reqs, 2)] == [3, 1]
        assert [r["id"] for r in sjf.select_requests(reqs, 2)] == [2, 3]
        assert [r["id"] for r in prio.select_requests(reqs, 2)] == [2, 1]

        fixed_si = StandardFixedSiPolicy()
        adaptive_si = LoadAdaptiveMacSiPolicy(min_si_slots=90, max_si_slots=450)
        assert isinstance(fixed_si, BaseRacBackoffPolicy)
        assert isinstance(adaptive_si, BaseRacBackoffPolicy)
        assert fixed_si.compute_selection_interval(235, 0.8, 0.5) == 235
        assert adaptive_si.compute_selection_interval(235, 0.8, 0.5) > 235
        assert adaptive_si.compute_selection_interval(235, 0.05, 0.0) < 235

        # 2) AIS conflict fragment reduction (§ A4-4.19.1): 2 own AIS TX slots in TDMA frame 1
        #    on vessel's assigned TDMA channel -> #74 announces 12 fragments instead of 14!
        shore = ShoreStation(
            node_id=1, mmsi=1000001, position=GeoPoint(31.20, 121.50), coverage_radius_nm=25.0
        )
        vessel = VesselNode(node_id=10, mmsi=2000010, position=GeoPoint(31.22, 121.52))
        # Own AIS TX scheduled on TDMA frame 1 (global slots 90..179) at slot 97 (TDMA ch 1) & 103 (TDMA ch 1)
        ais_conflicts = {
            97: SlotState.INTERNAL_TX,
            103: SlotState.INTERNAL_TX,
        }
        ext_view = SlotStateView(node_id=10, states_by_channel={ChannelId.AIS1: ais_conflicts})

        summary_simplex_1 = run_vde_ter_standalone_simulation(
            vessels=[vessel],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(
                seed=404,
                duplex=False,
                bandwidth_khz=50,
                ais_conflict_avoidance=True,
                per_model=PerModelType.STEP,
            ),
            long_sessions=[
                (10, VdeTerLongSessionRequest(dest_node_id=1, payload_bytes=6_000, created_global_slot=5))
            ],
            external_slot_view_provider=lambda nid: ext_view if nid == 10 else None,
        )
        summary_simplex_2 = run_vde_ter_standalone_simulation(
            vessels=[vessel],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(
                seed=404,
                duplex=False,
                bandwidth_khz=50,
                ais_conflict_avoidance=True,
                per_model=PerModelType.STEP,
            ),
            long_sessions=[
                (10, VdeTerLongSessionRequest(dest_node_id=1, payload_bytes=6_000, created_global_slot=5))
            ],
            external_slot_view_provider=lambda nid: ext_view if nid == 10 else None,
        )
        # 100% deterministic reproducibility
        assert summary_simplex_1 == summary_simplex_2
        assert summary_simplex_1.long_sessions_completed == 1
        assert summary_simplex_1.long_session_payload_bytes_delivered == 6_000
        assert summary_simplex_1.effective_throughput_kbps > 0.0

        # Explicitly verify #74 announced 12 fragments (14 - 2 AIS conflicts) on TDMA frame 1
        eng_check = VdeTerProtocolEngine(
            vessels=[vessel],
            shore_stations=[shore],
            config=VdeTerEngineConfig(
                seed=404, duplex=False, bandwidth_khz=50, ais_conflict_avoidance=True
            ),
            external_slot_view_provider=lambda nid: ext_view if nid == 10 else None,
        )
        sess_check = VdeTerTxSession(
            session_id=1,
            source_id=10,
            dest_id=1,
            total_payload_bytes=20_000,
            initial_link_id=16,
            bandwidth_khz=50,
            created_global_slot=0,
        )
        sess_check.on_resource_allocated(
            ResourceAllocationMessage(
                source_id=1, dest_id=10, lc_tx=2, lc_rx=3, link_id=16, tdma_frame_delay=1
            ),
            current_tdma_frame=0,
        )
        plan = eng_check._plan_tx_frame_slots(eng_check._stations[10], sess_check, 1, ext_view)
        assert len(plan) == 12
        assert 97 not in plan and 103 not in plan
        first_frag = next(iter(plan.values()))
        assert first_frag.total_frags_in_frame == 12

    def test_shore_downlink_live_acm_abort_edge_cases_and_occupancy_view(self) -> None:
        """Verify Shore->Ship DL session, shore #92, live edge-range ACM, aborts, and slot view."""
        shore = ShoreStation(
            node_id=1, mmsi=1000001, position=GeoPoint(31.20, 121.50), coverage_radius_nm=35.0
        )
        v_near = VesselNode(node_id=10, mmsi=2000010, position=GeoPoint(31.22, 121.52))
        # Edge vessel ~20 NM north (~37 km) -> lower SINR triggers live ACM 19 -> 18 -> 17!
        v_edge = VesselNode(node_id=12, mmsi=2000012, position=GeoPoint(31.53, 121.50))
        v_oom = VesselNode(node_id=99, mmsi=2000099, position=GeoPoint(35.00, 126.00))

        # 1) Shore->Ship downlink long session (Fig. 35) + Shore-originated #92 (ASC) + Vessel ACK (RAC)
        eng_dl = VdeTerProtocolEngine(
            vessels=[v_near],
            shore_stations=[shore],
            config=VdeTerEngineConfig(seed=501, duplex=True, per_model=PerModelType.STEP),
        )
        summary_dl = run_vde_ter_standalone_simulation(
            vessels=[v_near],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(seed=501, duplex=True, per_model=PerModelType.STEP),
            short_messages=[
                (
                    1,
                    VdeTerShortMessageRequest(
                        msg_type=VdeTerMessageType.SHORT_DATA_ACK,
                        payload_bytes=30,
                        created_global_slot=5,
                        dest_node_id=10,
                    ),
                )
            ],
            long_sessions=[
                (
                    1,
                    VdeTerLongSessionRequest(
                        dest_node_id=10, payload_bytes=12_000, created_global_slot=20
                    ),
                )
            ],
            engine=eng_dl,
        )
        assert summary_dl.short_msg_92_acked == 1
        assert summary_dl.long_sessions_completed == 1
        assert summary_dl.long_session_payload_bytes_delivered == 12_000
        assert summary_dl.bbsc_tx_count == 1
        assert summary_dl.asc_tx_count >= 2

        # Cross-layer slot view & preemption hook
        view_10 = eng_dl.get_slot_occupancy_view(10)
        assert view_10.node_id == 10
        assert eng_dl.get_slot_occupancy_view(9999).states_by_channel == {}
        eng_dl.on_tx_preempted(
            TxProposal(
                node_id=10,
                subsystem=SubsystemType.VDE_TER,
                channel=ChannelId.VDE_TER_LOWER,
                start_global_slot=10,
                num_slots=1,
                power_w=12.5,
                priority=TxPriority.VDE_TER,
                link_id=17,
            ),
            PreemptReason.HIGHER_PRIORITY_TX,
            SlotContext(frame=0, slot=10, global_slot=10, time_s=0.267),
        )
        assert eng_dl.preempted_count == 1

        # 2) Live end-to-end ACM downgrade at edge range (100 kHz, Link ID 19 -> 18)
        summary_acm = run_vde_ter_standalone_simulation(
            vessels=[v_edge],
            shore_stations=[shore],
            duration_frames=1,
            config=VdeTerEngineConfig(
                seed=502,
                bandwidth_khz=100,
                initial_link_id=18,  # Decodable at ~20 NM (~9-10 dB SINR), or triggers ACM step
                per_model=PerModelType.STEP,
            ),
            long_sessions=[
                (
                    12,
                    VdeTerLongSessionRequest(
                        dest_node_id=1, payload_bytes=20_000, created_global_slot=10
                    ),
                )
            ],
        )
        assert summary_acm.long_sessions_completed == 1
        assert summary_acm.long_session_payload_bytes_delivered == 20_000
        assert summary_acm.acm_link_changes >= 1

        # 3) Out-of-range #90 Resource Request times out after 1 initial + 3 retries -> FAILED
        summary_timeout = run_vde_ter_standalone_simulation(
            vessels=[v_oom],
            shore_stations=[shore],
            duration_frames=2,
            config=VdeTerEngineConfig(seed=503, per_model=PerModelType.STEP),
            long_sessions=[
                (
                    99,
                    VdeTerLongSessionRequest(
                        dest_node_id=1, payload_bytes=3_000, created_global_slot=5
                    ),
                )
            ],
        )
        assert summary_timeout.long_sessions_failed == 1
        assert summary_timeout.long_sessions_completed == 0

        # 4) Unit checks for max-3-retries fragment abort & EDN abort (Table 38 Field 10 = 3)
        alloc = ResourceAllocationMessage(
            source_id=1, dest_id=10, lc_tx=2, lc_rx=16, link_id=17, tdma_frame_delay=1
        )
        tx_retry_abort = VdeTerTxSession(
            session_id=50,
            source_id=10,
            dest_id=1,
            total_payload_bytes=200,
            initial_link_id=17,
            bandwidth_khz=100,
        )
        tx_retry_abort.on_resource_allocated(alloc, current_tdma_frame=0)
        for frame_i in (1, 2, 3, 4):
            batch = tx_retry_abort.prepare_frame_fragments(tdma_frame=frame_i)
            assert len(batch) == 1
            tx_retry_abort.on_ack_nack(
                AckNackMessage(
                    source_id=1,
                    dest_id=10,
                    session_id=50,
                    mask_0=0,
                    mask_1=0,
                    mask_2=1,  # NACK fragment 0 four consecutive times (initial + 3 retries)
                    cqi=80,
                    acm_or_edn=AcmOrEdnCommand.MAINTAIN,
                    tdma_frame=frame_i,
                ),
                current_tdma_frame=frame_i,
            )
        assert tx_retry_abort.state == SessionState.FAILED
        assert tx_retry_abort.failure_reason == "aborted_max_retries"

        tx_edn = VdeTerTxSession(
            session_id=51,
            source_id=10,
            dest_id=1,
            total_payload_bytes=5_000,
            initial_link_id=17,
            bandwidth_khz=100,
        )
        tx_edn.on_resource_allocated(alloc, current_tdma_frame=0)
        tx_edn.prepare_frame_fragments(tdma_frame=1)
        tx_edn.on_ack_nack(
            AckNackMessage(
                source_id=1,
                dest_id=10,
                session_id=51,
                mask_0=0,
                mask_1=0,
                mask_2=0,
                cqi=100,
                acm_or_edn=AcmOrEdnCommand.END_DELIVERY_NOTIFICATION,
                tdma_frame=1,
            ),
            current_tdma_frame=1,
        )
        assert tx_edn.state == SessionState.FAILED
        assert tx_edn.failure_reason == "aborted_edn"

