"""Phase 3 TDD test suite for the ASM Protocol Engine (ITU-R M.2092-2 Annex 3).

Covers normative requirements from ITU-R M.2092-2:
- Table 7, Table 15–18, Table 24, Tables 26–32: Link IDs 1–7 payload & guard time (Link ID 4 SAT 8 ms)
- § A3-4.3.6, § A3-4.5.3, Fig. 16: 5-level AIS-protection candidate slot selection (SI=235, >=8 slots)
- § A3-4.5.7.4, Table 19, Fig. 17: p-persistent RATDMA (SI=235, max RTPS 12%, RTCSC + RTA >= 8)
- § A3-4.5.7.1–2, § A3-6.4–6.5, Tables 20, 23, 31: MITDMA <=15 blocks, same channel, last-3-block ACK
  announcement, Msg 5 (Link ID 5) ACK/NACK mask, Block 0 forced selective retransmission (<=3 retries)
- § A3-5.3, Table 21: 50 new + 22 retx slots/min per channel & 1x/2x/3x Mandatory Quiet Time
- § A3-7.10, Table 33: ASM Msg 7 (Link ID 5) FATDMA 120 NM reservations
- End-to-end AsmProtocolEngine & standalone deterministic DES + Phase 2 AIS cross-layer view integration
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from vdes_sim.core.constants import (
    ASM_MAX_NEW_SLOTS_PER_MIN,
    ASM_MAX_RETX_SLOTS_PER_MIN,
    ASM_SELECTION_INTERVAL_SLOTS,
    LINK_ID_SPECS,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
)
from vdes_sim.core.entities import GeoPoint, ShoreStation, VesselClass, VesselNode
from vdes_sim.core.types import ChannelId, PerModelType, SlotContext, SlotState, SlotStateView
from vdes_sim.protocols.ais import AisEngineConfig, AisFrameMap, AisProtocolEngine
from vdes_sim.protocols.asm import (
    ASM_ACK_LINK_ID,
    ASM_APPLICATION_DATA_BITS,
    ASM_MAX_RETRANSMISSIONS,
    ASM_MIN_CANDIDATE_SLOTS,
    ASM_MITDMA_MAX_CHAIN_BLOCKS,
    ASM_MITDMA_MAX_SLOT_INCREMENT,
    ASM_MITDMA_MIN_SLOT_INCREMENT,
    ASM_RATDMA_MAX_START_PROB_PCT,
    AsmEngineConfig,
    AsmFatdmaReservation,
    AsmFrameMap,
    AsmMessageRequest,
    AsmMessageType,
    AsmProtocolEngine,
    AsmRateController,
    AsmRatdmaController,
    MitdmaChainSession,
    MitdmaReceiverSession,
    compute_mandatory_quiet_time_s,
    decode_ack_nack_mask,
    encode_ack_nack_mask,
    quiet_time_multiplier,
    run_asm_standalone_simulation,
    segment_payload_into_mitdma_blocks,
    select_asm_candidate_slots,
    select_single_packet_link_id,
)


class TestAsmLinkIdsAndPayload:
    """Normative Link ID 1–7 physical/payload parameters (Tables 7, 18, 24, 26–32)."""

    def test_asm_link_id_1_to_7_payload_and_guard(self) -> None:
        # Table 7: slot count, FEC output bytes, guard time, CRC, C/(N0+I0) threshold
        expected = {
            1: (1, 48, 384, 0.83, 1.0, 50.8),
            2: (2, 112, 896, 0.83, 1.0, 50.8),
            3: (3, 176, 1408, 0.83, 1.0, 50.8),
            4: (3, 119, 952, 8.0, 0.75, 44.3),  # SAT uplink 8 ms guard time
            5: (1, 36, 288, 0.83, 0.75, 45.1),
            6: (2, 84, 672, 0.83, 0.75, 44.8),
            7: (3, 132, 1056, 0.83, 0.75, 44.6),
        }
        for lid, (slots, fec_bytes, fec_bits, guard_ms, fec_rate, cn0_th) in expected.items():
            spec = LINK_ID_SPECS[lid]
            assert spec.burst_slots == slots
            assert spec.fec_output_bytes == fec_bytes
            assert spec.fec_output_bits == fec_bits
            assert spec.crc_bits == 32
            assert spec.guard_time_ms == pytest.approx(guard_ms, abs=0.01)
            assert spec.fec_rate == pytest.approx(fec_rate, abs=1e-6)
            assert spec.c_n0_i0_threshold_db_hz == pytest.approx(cn0_th, abs=0.05)

        # Link ID 4 satellite guard time is 8.0 ms (vs 0.83 ms terrestrial)
        assert LINK_ID_SPECS[4].guard_time_ms == pytest.approx(8.0)
        assert LINK_ID_SPECS[4].direction == "uplink"
        assert ASM_ACK_LINK_ID == 5

        # Tables 27–30 application data bit limits
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.SCHEDULED_BROADCAST][5] == 160
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.SCHEDULED_BROADCAST][7] == 928
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.BROADCAST][5] == 200
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.BROADCAST][7] == 968
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.BROADCAST][4] == 864
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.SCHEDULED_ADDRESSED][5] == 128
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.SCHEDULED_ADDRESSED][7] == 896
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.ADDRESSED][5] == 168
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.ADDRESSED][7] == 936
        assert ASM_APPLICATION_DATA_BITS[AsmMessageType.ADDRESSED][4] == 832

        # Helper selects smallest fitting Link ID (1–3 slots) or Link ID 4 for SAT
        assert select_single_packet_link_id(150, AsmMessageType.BROADCAST, use_fec=True) == 5
        assert select_single_packet_link_id(500, AsmMessageType.BROADCAST, use_fec=True) == 6
        assert select_single_packet_link_id(900, AsmMessageType.BROADCAST, use_fec=True) == 7
        assert select_single_packet_link_id(900, AsmMessageType.BROADCAST, use_fec=False) == 3
        assert select_single_packet_link_id(800, AsmMessageType.BROADCAST, satellite=True) == 4
        assert select_single_packet_link_id(1000, AsmMessageType.BROADCAST, use_fec=True) is None


class TestAsmFiveRuleCandidateSelection:
    """5-level AIS-protection candidate slot selection (§ A3-4.5.3, Fig. 16)."""

    def test_asm_five_rule_candidate_selection(self) -> None:
        assert ASM_SELECTION_INTERVAL_SLOTS == 235
        assert ASM_MIN_CANDIDATE_SLOTS == 8

        fmap = AsmFrameMap()
        si_slots = list(range(100, 100 + ASM_SELECTION_INTERVAL_SLOTS))

        # Populate SI with controlled states across channels:
        # - Slots 100..102 (3 slots): Rule 1 (all channels FREE)
        # - Slots 103..105 (3 slots): Rule 2 (VDE_TER_LOWER ALLOCATED, AIS & ASM FREE)
        # - Slots 106..107 (2 slots): Rule 3 (other ASM2 ALLOCATED, AIS FREE)
        # - Slots 108..109 (2 slots): Rule 4 (AIS1 FREE, AIS2 AVAILABLE)
        # - Slots 110..112 (3 slots): Rule 5 (AIS1 AVAILABLE, AIS2 AVAILABLE)
        # - Slots 113..334: UNAVAILABLE on AIS1 (e.g., SOTDMA timeout=0 or FATDMA <= 120 NM)
        ext_states: dict[ChannelId, dict[int, SlotState]] = {
            ChannelId.AIS1: {},
            ChannelId.AIS2: {},
            ChannelId.VDE_TER_LOWER: {},
        }
        for s in range(103, 106):
            ext_states[ChannelId.VDE_TER_LOWER][s] = SlotState.ALLOCATED
        for s in range(106, 108):
            fmap.mark_external_allocated(ChannelId.ASM2, s, owner_id=200, global_slot=0)
        for s in range(108, 110):
            ext_states[ChannelId.AIS2][s] = SlotState.AVAILABLE
        for s in range(110, 113):
            ext_states[ChannelId.AIS1][s] = SlotState.AVAILABLE
            ext_states[ChannelId.AIS2][s] = SlotState.AVAILABLE
        for s in range(113, 100 + ASM_SELECTION_INTERVAL_SLOTS):
            ext_states[ChannelId.AIS1][s] = SlotState.UNAVAILABLE

        ext_view = SlotStateView(node_id=1, states_by_channel=ext_states)

        # Case 1: Rules 1 (3) + 2 (3) + 3 (2) == 8 -> must stop at Rule 3 and NOT include Rule 4/5!
        res = select_asm_candidate_slots(
            fmap,
            ChannelId.ASM1,
            si_slots,
            external_view=ext_view,
            num_slots=1,
            min_candidates=ASM_MIN_CANDIDATE_SLOTS,
        )
        assert res.sufficient is True
        assert res.highest_rule_used == 3
        assert [c.start_slot for c in res.candidates] == list(range(100, 108))
        assert [c.rule_level for c in res.candidates] == [1, 1, 1, 2, 2, 2, 3, 3]

        # Case 2: Block slot 106 on ASM1 (ALLOCATED) -> Rules 1+2+3 give 7 < 8 -> escalates to Rule 4
        fmap.mark_external_allocated(ChannelId.ASM1, 106, owner_id=201, global_slot=0)
        res2 = select_asm_candidate_slots(
            fmap, ChannelId.ASM1, si_slots, external_view=ext_view, num_slots=1
        )
        assert res2.sufficient is True
        assert res2.highest_rule_used == 4
        assert 106 not in [c.start_slot for c in res2.candidates]
        assert 108 in [c.start_slot for c in res2.candidates]
        assert 109 in [c.start_slot for c in res2.candidates]
        assert 110 not in [c.start_slot for c in res2.candidates]  # stopped before Rule 5

        # Case 3: Block slots 108..109 on ASM1 -> Rules 1..4 give 7 < 8 -> escalates to Rule 5
        fmap.mark_unavailable(ChannelId.ASM1, 108, global_slot=0)
        fmap.mark_unavailable(ChannelId.ASM1, 109, global_slot=0)
        res3 = select_asm_candidate_slots(
            fmap, ChannelId.ASM1, si_slots, external_view=ext_view, num_slots=1
        )
        assert res3.sufficient is True
        assert res3.highest_rule_used == 5
        assert {110, 111, 112}.issubset({c.start_slot for c in res3.candidates})

        # Case 4: Mark slots 110..112 UNAVAILABLE -> only 7 slots total (< 8) -> reschedule required!
        for s in (110, 111, 112):
            fmap.mark_unavailable(ChannelId.ASM1, s, global_slot=0)
        res4 = select_asm_candidate_slots(
            fmap, ChannelId.ASM1, si_slots, external_view=ext_view, num_slots=1
        )
        assert res4.sufficient is False
        assert res4.reschedule_required is True
        assert len(res4.candidates) == 0

        # Case 5: Multi-slot (3-slot) block requires all 3 consecutive slots to satisfy rules
        fmap_ms = AsmFrameMap()
        # Mark every slot outside 200..215 unavailable on ASM1, and poke a hole at 205
        for s in si_slots:
            if not (200 <= s <= 215):
                fmap_ms.mark_unavailable(ChannelId.ASM1, s, global_slot=0)
        fmap_ms.mark_external_allocated(ChannelId.ASM1, 205, owner_id=300, global_slot=0)
        # Eligible 3-slot starts: 200, 201, 202 (3 starts) and 206..213 (8 starts) = 11 >= 8
        res_ms = select_asm_candidate_slots(fmap_ms, ChannelId.ASM1, si_slots, num_slots=3)
        assert res_ms.sufficient is True
        starts = [c.start_slot for c in res_ms.candidates]
        assert starts == [200, 201, 202, 206, 207, 208, 209, 210, 211, 212, 213]
        assert 203 not in starts and 204 not in starts and 205 not in starts


class TestAsmRatdma:
    """p-persistent RATDMA algorithm (Table 19, Fig. 17)."""

    def test_asm_p_persistent_ratdma(self) -> None:
        assert ASM_RATDMA_MAX_START_PROB_PCT == pytest.approx(12.0)

        fmap = AsmFrameMap()
        # Leave exactly 8 free slots in [0, 235) at 10, 20, ..., 80 and 2 spare slots at 150, 160
        free_set = {10, 20, 30, 40, 50, 60, 70, 80}
        spare_set = {150, 160}
        ext_ais = {
            ChannelId.AIS2: {s: SlotState.AVAILABLE for s in spare_set},
            ChannelId.AIS1: {
                s: SlotState.UNAVAILABLE
                for s in range(ASM_SELECTION_INTERVAL_SLOTS)
                if s not in free_set and s not in spare_set
            },
        }
        ext_view = SlotStateView(node_id=1, states_by_channel=ext_ais)

        # Deterministic RNG that returns high values first so we can verify RTPI progression & complement
        class _HighThenLowRng:
            def __init__(self, values: list[float]) -> None:
                self._vals = list(values)
                self._idx = 0

            def uniform(self, low: float = 0.0, high: float = 100.0) -> float:
                v = self._vals[min(self._idx, len(self._vals) - 1)]
                self._idx += 1
                return v

        # Start with 8 Rule-1 candidates: RTCSC = 8, RTPS = min(12, 100/8) = 12.0%
        ctrl = AsmRatdmaController(node_id=1, rng=_HighThenLowRng([99.0, 99.0, 99.0, 5.0]))
        ok = ctrl.begin(
            ChannelId.ASM1,
            num_slots=1,
            current_global_slot=0,
            frame_map=fmap,
            external_view=ext_view,
        )
        assert ok is True
        assert ctrl.rtcsc == 8
        assert ctrl.rta == 0
        assert ctrl.rtes_global == ASM_SELECTION_INTERVAL_SLOTS - 1
        assert ctrl.current_prob_pct == pytest.approx(12.0)
        assert ctrl.current_prob_pct <= ASM_RATDMA_MAX_START_PROB_PCT

        # First candidate (slot 10): RTP1=99 > 12 -> inhibited, RTPI=(100-12)/8=11.0, RTP2=23.0
        dec10 = ctrl.step_slot(10, fmap, external_view=ext_view)
        assert dec10 is not None and dec10.transmitted is False
        assert ctrl.rta == 1
        assert ctrl.rtcsc == 7
        assert ctrl.current_prob_pct == pytest.approx(23.0)

        # Before slot 20, an external station allocates candidate slot 40 -> RTCSC drops 7 -> 6.
        # Now RTCSC + RTA = 6 + 1 = 7 < 8 -> Fig. 17 MUST complement with a new slot (150) within [15, RTES]!
        fmap.mark_external_allocated(ChannelId.ASM1, 40, owner_id=99, global_slot=15)
        ctrl.on_external_slot_allocated(ChannelId.ASM1, 40, current_global_slot=15, frame_map=fmap, external_view=ext_view)
        assert ctrl.rtcsc + ctrl.rta >= 8
        assert 40 not in ctrl.candidate_globals
        assert 150 in ctrl.candidate_globals

        # Slot 20 inhibited (RTP1=99 > 23), slot 30 inhibited, slot 50 succeeds (RTP1=5 <= RTP2)
        dec20 = ctrl.step_slot(20, fmap, external_view=ext_view)
        assert dec20 is not None and dec20.transmitted is False
        dec30 = ctrl.step_slot(30, fmap, external_view=ext_view)
        assert dec30 is not None and dec30.transmitted is False
        dec50 = ctrl.step_slot(50, fmap, external_view=ext_view)
        assert dec50 is not None and dec50.transmitted is True
        assert dec50.global_slot == 50

        # Also verify when all draws are 99.9, transmission is still guaranteed at the last candidate slot
        ctrl_last = AsmRatdmaController(node_id=1, rng=_HighThenLowRng([99.9] * 20))
        fmap2 = AsmFrameMap()
        ok2 = ctrl_last.begin(ChannelId.ASM1, num_slots=1, current_global_slot=0, frame_map=fmap2, external_view=ext_view)
        assert ok2 is True
        fired_slot: int | None = None
        for g in range(ASM_SELECTION_INTERVAL_SLOTS):
            d = ctrl_last.step_slot(g, fmap2, external_view=ext_view)
            if d is not None and d.transmitted:
                fired_slot = d.global_slot
                break
        assert fired_slot == 80


class TestMitdmaAndSelectiveRetransmit:
    """MITDMA chaining (<=15 blocks, same channel, last-3-block ACK) & selective retx (§ A3-6.4–6.5)."""

    def test_mitdma_chain_and_selective_retransmit(self) -> None:
        assert ASM_MITDMA_MAX_CHAIN_BLOCKS == 15
        assert ASM_MAX_RETRANSMISSIONS == 3

        # 1) Segmentation checks (Table 29 Msg 3 addressed with FEC: Block 0 = 128 b, 3-slot = 896 b)
        # 10 blocks: Block 0 (128 b) + 9 * 896 b = 8192 bits
        blocks = segment_payload_into_mitdma_blocks(8192, addressed=True, use_fec=True)
        assert len(blocks) == 10
        assert blocks[0].block_id == 0
        assert blocks[0].num_slots == 1  # Block 0 ALWAYS 1-slot RATDMA (§ A3-4.5.7.2)
        assert blocks[0].link_id == 5
        assert all(b.block_id == idx for idx, b in enumerate(blocks))
        assert all(b.num_slots == 3 and b.link_id == 7 for b in blocks[1:])

        # Exceeding 15-block capacity must raise ValueError (PI NACK per § A3-6.4)
        max_15_bits = 128 + 14 * 896
        assert len(segment_payload_into_mitdma_blocks(max_15_bits, addressed=True, use_fec=True)) == 15
        with pytest.raises(ValueError, match="15"):
            segment_payload_into_mitdma_blocks(max_15_bits + 1, addressed=True, use_fec=True)

        # 2) Execute full 10-block addressed MITDMA chain on a single channel (ASM1)
        tx_fmap = AsmFrameMap()
        rx_fmap = AsmFrameMap()
        rate_ctrl = AsmRateController()
        sender = MitdmaChainSession(
            source_id=10,
            dest_id=20,
            session_id=7,
            channel=ChannelId.ASM1,
            blocks=blocks,
            addressed=True,
            rng=np.random.default_rng(123),
        )
        receiver = MitdmaReceiverSession(
            rx_node_id=20,
            source_id=10,
            session_id=7,
            channel=ChannelId.ASM1,
            total_blocks=len(blocks),
        )

        # Run initial chain, intentionally dropping Block 3 and Block 7!
        dropped_blocks = {3, 7}
        tx_events = []
        ack_events = []
        for g in range(5000):
            ev = sender.step_slot(g, frame_map=tx_fmap, rate_controller=rate_ctrl)
            if ev is not None:
                tx_events.append(ev)
                assert ev.channel == ChannelId.ASM1  # Strict same-channel MITDMA constraint
                if ev.block_id not in dropped_blocks:
                    receiver.on_block_received(
                        block_id=ev.block_id,
                        comm_state=ev.comm_state,
                        global_slot=g,
                        retransmit_flag=ev.retransmit_flag,
                    )
            ack = receiver.step_slot(g)
            if ack is not None:
                ack_events.append(ack)
                sender.on_ack_received(ack.ack_nack_mask, global_slot=g, rate_controller=rate_ctrl)
                break

        # Verify initial transmission had 10 blocks, Block 0 was 1-slot RATDMA
        assert len(tx_events) == 10
        assert tx_events[0].block_id == 0
        assert tx_events[0].num_slots == 1
        assert tx_events[0].is_ratdma_first_block is True
        assert tx_events[0].retransmit_flag is False

        # Verify lookahead increments are in [20, 255] (Table 20)
        for ev in tx_events[:-1]:
            cs = ev.comm_state
            assert ASM_MITDMA_MIN_SLOT_INCREMENT <= cs.slot_increment_1 <= ASM_MITDMA_MAX_SLOT_INCREMENT

        # Verify the last 3 blocks (Block 7, Block 8, Block 9 -> TBC 3, 2, 1) all announce the EXACT same ACK slot!
        last3 = tx_events[-3:]
        assert [e.comm_state.transmit_block_counter for e in last3] == [3, 2, 1]
        announced_ack_slots = []
        for e in last3:
            res_list = e.comm_state.resolve_reservations(e.global_slot)
            # Last entry in reservations for TBC 3, 2, 1 is the 1-slot ACK slot
            ack_slot, ack_n = res_list[-1]
            assert ack_n == 1
            announced_ack_slots.append(ack_slot)
        assert len(set(announced_ack_slots)) == 1
        expected_ack_slot = announced_ack_slots[0]

        # Verify receiver sent Msg 5 ACK at exact announced slot, Link ID 5, same channel, mask has bits 3 & 7
        assert len(ack_events) == 1
        ack0 = ack_events[0]
        assert ack0.global_slot == expected_ack_slot
        assert ack0.link_id == ASM_ACK_LINK_ID == 5
        assert ack0.channel == ChannelId.ASM1
        expected_mask = encode_ack_nack_mask(range(10), [b for b in range(10) if b not in dropped_blocks])
        assert ack0.ack_nack_mask == expected_mask
        assert decode_ack_nack_mask(ack0.ack_nack_mask) == [3, 7]

        # 3) Selective retransmission: MUST retransmit Block 0 (forced!) + Block 3 + Block 7 ONLY!
        #    Test up to max 3 retries by failing Block 7 on retx #1 and #2, succeeding on retx #3.
        retx_rounds: list[list[int]] = []
        current_round: list[int] = []
        retx_count_seen = 0
        start_g = expected_ack_slot + 1
        for g in range(start_g, start_g + 12000):
            ev = sender.step_slot(g, frame_map=tx_fmap, rate_controller=rate_ctrl)
            if ev is not None:
                assert ev.retransmit_flag is True
                assert ev.session_id == 7
                assert ev.channel == ChannelId.ASM1
                current_round.append(ev.block_id)
                # Drop Block 7 on retx #1 and retx #2; deliver all on retx #3
                drop_now = (retx_count_seen < 2) and (ev.block_id == 7)
                if not drop_now:
                    receiver.on_block_received(
                        block_id=ev.block_id,
                        comm_state=ev.comm_state,
                        global_slot=g,
                        retransmit_flag=ev.retransmit_flag,
                    )
            ack = receiver.step_slot(g)
            if ack is not None:
                retx_rounds.append(current_round)
                current_round = []
                retx_count_seen += 1
                sender.on_ack_received(ack.ack_nack_mask, global_slot=g, rate_controller=rate_ctrl)
                if sender.is_complete:
                    break

        assert sender.is_complete is True
        assert sender.succeeded is True
        assert sender.retransmissions_done == 3
        # Round 1: Block 0 + Block 3 + Block 7 (3 blocks); Round 2: Block 0 + Block 7; Round 3: Block 0 + Block 7
        assert retx_rounds == [[0, 3, 7], [0, 7], [0, 7]]
        assert receiver.is_complete is True

        # 4) Verify exceeding 3 retransmissions terminates as failed (§ A3-5.3)
        sender_fail = MitdmaChainSession(
            source_id=10,
            dest_id=20,
            session_id=9,
            channel=ChannelId.ASM2,
            blocks=blocks[:4],
            addressed=True,
            rng=np.random.default_rng(77),
        )
        rc2 = AsmRateController()
        fmap_fail = AsmFrameMap()
        # Drive initial chain + 3 failed retx ACK rounds -> 4th NACK must fail the session
        fail_mask = 1 << 2  # Block 2 always fails
        for attempt in range(4):
            last_ev = None
            for g in range(attempt * 2500, (attempt + 1) * 2500):
                ev = sender_fail.step_slot(g, frame_map=fmap_fail, rate_controller=rc2)
                if ev is not None:
                    last_ev = ev
                if sender_fail.awaiting_ack and last_ev is not None:
                    sender_fail.on_ack_received(fail_mask, global_slot=g + 25, rate_controller=rc2)
                    break
        assert sender_fail.is_complete is True
        assert sender_fail.succeeded is False
        assert sender_fail.retransmissions_done == 3


class TestAsmRateLimitAndQuietTime:
    """50 new + 22 retx slots/min rate limit (§ A3-5.3, § A3-6.5.2) & Table 21 Quiet Time."""

    def test_asm_rate_limit_50_plus_22(self) -> None:
        assert ASM_MAX_NEW_SLOTS_PER_MIN == 50
        assert ASM_MAX_RETX_SLOTS_PER_MIN == 22

        rc = AsmRateController()

        # Consume exactly 50 new slots on ASM1 within frame 0
        for i in range(16):
            assert rc.can_transmit_new(ChannelId.ASM1, 3, global_slot=i * 50) is True
            rc.record_new_tx(ChannelId.ASM1, 3, global_slot=i * 50)
        # 48 slots used -> 2 more allowed, 3 rejected
        assert rc.new_slots_used_last_minute(ChannelId.ASM1, global_slot=900) == 48
        assert rc.can_transmit_new(ChannelId.ASM1, 3, global_slot=900) is False
        assert rc.can_transmit_new(ChannelId.ASM1, 2, global_slot=900) is True
        rc.record_new_tx(ChannelId.ASM1, 2, global_slot=900)
        assert rc.new_slots_used_last_minute(ChannelId.ASM1, global_slot=950) == 50
        assert rc.can_transmit_new(ChannelId.ASM1, 1, global_slot=950) is False

        # Independent per-channel quota: ASM2 still has full 50 slots available!
        assert rc.can_transmit_new(ChannelId.ASM2, 3, global_slot=950) is True

        # Independent 22-slot retransmission quota on ASM1 works even when 50 new slots are exhausted!
        assert rc.can_transmit_retransmit(ChannelId.ASM1, 10, global_slot=950) is True
        rc.record_retx_tx(ChannelId.ASM1, 10, global_slot=950)
        assert rc.can_transmit_retransmit(ChannelId.ASM1, 12, global_slot=1000) is True
        rc.record_retx_tx(ChannelId.ASM1, 12, global_slot=1000)
        assert rc.retx_slots_used_last_minute(ChannelId.ASM1, global_slot=1050) == 22
        assert rc.can_transmit_retransmit(ChannelId.ASM1, 1, global_slot=1050) is False

        # Single selective retx exceeding 22 slots must be refused even on a fresh channel (§ A3-6.5.2)
        assert rc.can_transmit_retransmit(ChannelId.ASM2, 23, global_slot=1050) is False

        # Sliding 1-minute (2250-slot) window expires old transmissions cleanly
        assert rc.new_slots_used_last_minute(ChannelId.ASM1, global_slot=2250 + 900) == 0
        assert rc.can_transmit_new(ChannelId.ASM1, 3, global_slot=2250 + 900) is True

        # Verify MitdmaChainSession refuses selective retransmit when failed slots > 22 (§ A3-6.5.2)
        blocks_10 = segment_payload_into_mitdma_blocks(8192, addressed=True, use_fec=True)
        sess = MitdmaChainSession(
            source_id=1,
            dest_id=2,
            session_id=3,
            channel=ChannelId.ASM1,
            blocks=blocks_10,
            addressed=True,
            rng=np.random.default_rng(5),
        )
        rc_fresh = AsmRateController()
        fmap = AsmFrameMap()
        for g in range(4000):
            sess.step_slot(g, frame_map=fmap, rate_controller=rc_fresh)
            if sess.awaiting_ack:
                # 8 failed 3-slot blocks + Block 0 (1 slot) = 25 slots > 22 -> MUST abort selective retx!
                big_fail_mask = sum(1 << b for b in range(1, 9))
                sess.on_ack_received(big_fail_mask, global_slot=g + 30, rate_controller=rc_fresh)
                break
        assert sess.is_complete is True
        assert sess.succeeded is False
        assert sess.aborted_due_to_retx_limit is True

    def test_asm_mandatory_quiet_time_multipliers(self) -> None:
        # Table 21: <10% -> 1x, 10%-30% -> 2x, >30% -> 3x
        assert quiet_time_multiplier(0.05) == 1
        assert quiet_time_multiplier(0.0999) == 1
        assert quiet_time_multiplier(0.10) == 2
        assert quiet_time_multiplier(0.20) == 2
        assert quiet_time_multiplier(0.30) == 2
        assert quiet_time_multiplier(0.3001) == 3
        assert quiet_time_multiplier(0.35) == 3

        # Singular 3-slot Non-MITDMA burst: 3 s (5%), 6 s (20%), 9 s (35%)
        assert compute_mandatory_quiet_time_s(3, 0.05) == pytest.approx(3.0)
        assert compute_mandatory_quiet_time_s(3, 0.20) == pytest.approx(6.0)
        assert compute_mandatory_quiet_time_s(3, 0.35) == pytest.approx(9.0)

        # Complete MITDMA chain of 10 total slots: 10 s (5%), 20 s (20%), 30 s (35%)
        assert compute_mandatory_quiet_time_s(10, 0.05) == pytest.approx(10.0)
        assert compute_mandatory_quiet_time_s(10, 0.20) == pytest.approx(20.0)
        assert compute_mandatory_quiet_time_s(10, 0.35) == pytest.approx(30.0)

        # Verify AsmRateController enforces quiet window after completion before next SI starts
        for load_ratio, mult in ((0.05, 1), (0.20, 2), (0.35, 3)):
            rc = AsmRateController()
            completion_slot = 500
            tx_slots = 4
            expected_s = tx_slots * mult
            expected_slots = math.ceil(expected_s / SLOT_DURATION_S)
            rc.start_quiet_time(
                tx_slots=tx_slots,
                channel_load_ratio=load_ratio,
                completion_global_slot=completion_slot,
            )
            assert rc.last_quiet_duration_s == pytest.approx(expected_s)
            assert rc.is_in_quiet_time(completion_slot) is True
            assert rc.is_in_quiet_time(completion_slot + expected_slots - 1) is True
            assert rc.is_in_quiet_time(completion_slot + expected_slots) is False


class TestAsmEngineIntegrationAndCrossLayer:
    """End-to-end AsmProtocolEngine, FATDMA Msg 7, channel alternation & AIS cross-layer view."""

    def test_asm_channel_alternation_and_fatdma_msg7(self) -> None:
        # 1) FATDMA Msg 7 (Table 33): within 120 NM marks UNAVAILABLE; beyond 120 NM remains FREE
        fmap = AsmFrameMap()
        shore_pos = GeoPoint(lat_deg=30.0, lon_deg=120.0)
        near_pos = GeoPoint(lat_deg=30.5, lon_deg=120.0)  # ~30 NM
        far_pos = GeoPoint(lat_deg=33.0, lon_deg=120.0)  # ~180 NM > 120 NM

        # Without shore Msg 4 position, Msg 7 must be ignored (Table 33 footnote 8)
        res = AsmFatdmaReservation(
            base_node_id=900,
            channel=ChannelId.ASM1,
            offset=10,
            num_slots=5,
            timeout_minutes=3,
            increment=450,
        )
        assert fmap.apply_fatdma_msg7(res, rx_global_slot=100, own_position=near_pos) is False

        fmap.register_shore_position(900, shore_pos, global_slot=50)
        assert fmap.apply_fatdma_msg7(res, rx_global_slot=100, own_position=near_pos) is True
        # Slots 110..114 and 110+450=560..564 must be UNAVAILABLE
        assert fmap.get_slot_state(ChannelId.ASM1, 110, 100) == SlotState.UNAVAILABLE
        assert fmap.get_slot_state(ChannelId.ASM1, 114, 100) == SlotState.UNAVAILABLE
        assert fmap.get_slot_state(ChannelId.ASM1, 560, 100) == SlotState.UNAVAILABLE

        # Beyond 120 NM -> reservation ignored (remains FREE)
        fmap_far = AsmFrameMap()
        fmap_far.register_shore_position(900, shore_pos, global_slot=50)
        assert fmap_far.apply_fatdma_msg7(res, rx_global_slot=100, own_position=far_pos) is False
        assert fmap_far.get_slot_state(ChannelId.ASM1, 110, 100) == SlotState.FREE

        # 2) Independent Non-MITDMA messages alternate ASM1 <-> ASM2 (§ A3-3.1.3)
        v1 = VesselNode(node_id=1, mmsi=412000001, position=GeoPoint(31.0, 121.0))
        engine = AsmProtocolEngine([v1], config=AsmEngineConfig(seed=11, skip_init_listen=True))
        for k in range(4):
            engine.enqueue_message(
                1,
                AsmMessageRequest(
                    msg_type=AsmMessageType.BROADCAST,
                    payload_bits=180,
                    created_global_slot=0,
                    priority=2,
                ),
            )
        tx_channels: list[ChannelId] = []
        for g in range(1800):
            ctx = SlotContext(frame=g // SLOTS_PER_FRAME, slot=g % SLOTS_PER_FRAME, global_slot=g, time_s=g * SLOT_DURATION_S)
            props = engine.on_slot_start(ctx)
            for p in props:
                engine.on_tx_granted(p, ctx)
                tx_channels.append(p.channel)
            engine.on_slot_end(ctx)
            if len(tx_channels) == 4:
                break
        assert tx_channels == [ChannelId.ASM1, ChannelId.ASM2, ChannelId.ASM1, ChannelId.ASM2]

    def test_asm_engine_standalone_determinism_and_addressed_ack(self) -> None:
        vessels = [
            VesselNode(node_id=i, mmsi=412100000 + i, position=GeoPoint(31.0 + i * 0.01, 121.5 + i * 0.01))
            for i in range(1, 9)
        ]
        shore = ShoreStation(node_id=100, mmsi=412000100, position=GeoPoint(31.05, 121.55))

        def _build_requests() -> list[tuple[int, AsmMessageRequest]]:
            reqs: list[tuple[int, AsmMessageRequest]] = []
            # Broadcast Msg 2 (1-slot & 3-slot)
            reqs.append((1, AsmMessageRequest(AsmMessageType.BROADCAST, payload_bits=180, created_global_slot=10)))
            reqs.append((2, AsmMessageRequest(AsmMessageType.BROADCAST, payload_bits=900, created_global_slot=20)))
            # Addressed Msg 4 (expects Msg 5 Link ID 5 ACK on same channel)
            reqs.append((3, AsmMessageRequest(AsmMessageType.ADDRESSED, payload_bits=150, created_global_slot=30, dest_node_id=4)))
            # Long addressed Msg 3 MITDMA chain (4 blocks: 128 + 3*896 = 2816 bits)
            reqs.append((5, AsmMessageRequest(AsmMessageType.SCHEDULED_ADDRESSED, payload_bits=2500, created_global_slot=40, dest_node_id=6)))
            # Satellite uplink Link ID 4 burst (8 ms guard)
            reqs.append((7, AsmMessageRequest(AsmMessageType.BROADCAST, payload_bits=800, created_global_slot=50, satellite=True)))
            return reqs

        cfg = AsmEngineConfig(seed=2026, skip_init_listen=True, per_model=PerModelType.SIGMOID)
        s1 = run_asm_standalone_simulation(
            vessels, shore_stations=[shore], initial_messages=_build_requests(), duration_frames=2, config=cfg
        )
        s2 = run_asm_standalone_simulation(
            vessels, shore_stations=[shore], initial_messages=_build_requests(), duration_frames=2, config=cfg
        )

        # Strict deterministic reproducibility
        assert s1 == s2
        assert s1.total_tx_bursts >= 8
        assert s1.mitdma_tx_bursts >= 4
        assert s1.ack_tx_count >= 2  # Msg 4 ACK + Msg 3 MITDMA ACK
        assert s1.link_id_4_sat_tx_count == 1
        assert s1.addressed_messages_acked >= 2
        assert s1.pdr > 0.85

    def test_asm_ais_cross_layer_slot_protection(self) -> None:
        """Verify ASM slot selection seamlessly consumes Phase 2 AisProtocolEngine SlotStateView."""
        v1 = VesselNode(node_id=1, mmsi=412200001, position=GeoPoint(31.0, 121.0), vessel_class=VesselClass.CLASS_A)
        ais_engine = AisProtocolEngine([v1], config=AisEngineConfig(seed=42, skip_init_listen=True))

        # Mark AIS1 slots 0..226 UNAVAILABLE via internal AIS frame map (e.g., nearby base station FATDMA)
        ais_fmap = AisFrameMap()
        base_pos = GeoPoint(31.1, 121.0)
        ais_fmap.register_base_station_msg4(999, base_pos, global_slot=0)
        for start in range(0, 225, 5):
            ais_fmap.apply_fatdma_msg20(
                ChannelId.AIS1,
                base_id=999,
                start_slot=start,
                increment=0,
                block_size=5,
                timeout_frames=5,
                global_slot=0,
            )
        ais_view = ais_fmap.to_slot_state_view(node_id=1, global_slot=0, own_position=v1.position)

        asm_engine = AsmProtocolEngine(
            [v1],
            config=AsmEngineConfig(seed=99, skip_init_listen=True),
            external_slot_view_provider=lambda nid: ais_view if nid == 1 else ais_engine.get_slot_occupancy_view(nid),
        )
        asm_engine.enqueue_message(
            1,
            AsmMessageRequest(AsmMessageType.BROADCAST, payload_bits=180, created_global_slot=0),
        )

        chosen_slot: int | None = None
        for g in range(ASM_SELECTION_INTERVAL_SLOTS):
            ctx = SlotContext(frame=0, slot=g, global_slot=g, time_s=g * SLOT_DURATION_S)
            props = asm_engine.on_slot_start(ctx)
            if props:
                chosen_slot = props[0].start_global_slot
                asm_engine.on_tx_granted(props[0], ctx)
                break
            asm_engine.on_slot_end(ctx)

        # Slots 0..224 are AIS1 UNAVAILABLE, so ASM MUST pick from 225..234 (10 >= 8 FREE slots)!
        assert chosen_slot is not None
        assert 225 <= chosen_slot < ASM_SELECTION_INTERVAL_SLOTS

    def test_asm_edge_cases_broadcast_mitdma_ack_timeout_msg7_and_dense_load(self) -> None:
        """Cover Msg 1 broadcast MITDMA, Msg 4/3 ACK timeout retries, RATDMA reschedule, Msg 7 & dense load."""
        from vdes_sim.core.types import PreemptReason, RxBurstEvent, SubsystemType, TxPriority, TxProposal
        from vdes_sim.protocols.asm import (
            compute_mandatory_quiet_time_slots,
            opposite_asm_channel,
            validate_asm_link_id,
        )

        # 1) Validation & helper edge cases
        assert opposite_asm_channel(ChannelId.ASM1) == ChannelId.ASM2
        assert opposite_asm_channel(ChannelId.ASM2) == ChannelId.ASM1
        with pytest.raises(ValueError):
            opposite_asm_channel(ChannelId.AIS1)
        validate_asm_link_id(4)
        with pytest.raises(ValueError):
            validate_asm_link_id(8)
        with pytest.raises(ValueError):
            select_single_packet_link_id(0, AsmMessageType.BROADCAST)
        with pytest.raises(ValueError):
            select_single_packet_link_id(100, AsmMessageType.ACK)
        assert select_single_packet_link_id(900, AsmMessageType.BROADCAST, satellite=True) is None
        with pytest.raises(ValueError):
            AsmFatdmaReservation(base_node_id=1, channel=ChannelId.ASM1, offset=0, num_slots=16, timeout_minutes=1)
        with pytest.raises(ValueError):
            AsmFatdmaReservation(base_node_id=1, channel=ChannelId.ASM1, offset=0, num_slots=2, timeout_minutes=1, increment=99)
        with pytest.raises(ValueError):
            AsmFatdmaReservation(base_node_id=1, channel=ChannelId.ASM1, offset=0, num_slots=2, timeout_minutes=20)
        with pytest.raises(ValueError):
            quiet_time_multiplier(-0.1)
        with pytest.raises(ValueError):
            compute_mandatory_quiet_time_s(-1, 0.05)
        assert compute_mandatory_quiet_time_slots(0, 0.05) == 0

        # 2) FrameMap expiry, release_internal, to_slot_state_view & rolling load pruning
        fmap = AsmFrameMap()
        fmap.mark_internal(ChannelId.ASM1, 10, owner_id=1, global_slot=0, num_slots=2, duration_slots=10)
        assert fmap.get_slot_state(ChannelId.ASM1, 10, 0) == SlotState.INTERNAL_TX
        view = fmap.to_slot_state_view(1, global_slot=0)
        assert view.get_state(ChannelId.ASM1, 10) == SlotState.INTERNAL_TX
        fmap.release_internal(ChannelId.ASM1, 10, num_slots=2)
        assert fmap.get_slot_state(ChannelId.ASM1, 10, 0) == SlotState.FREE
        fmap.record_detected_activity(ChannelId.ASM1, 0, num_slots=10)
        assert fmap.channel_load_ratio(ChannelId.ASM1, 10) == pytest.approx(10 / SLOTS_PER_FRAME)
        assert fmap.channel_load_ratio(ChannelId.ASM1, SLOTS_PER_FRAME + 20) == 0.0
        assert fmap.channel_load_ratio(ChannelId.AIS1, 0) == 0.0

        with pytest.raises(ValueError):
            select_asm_candidate_slots(fmap, ChannelId.ASM1, [0, 1, 2], num_slots=4)

        # 3) RATDMA insufficient candidates on begin, mid-SI invalidation & SI expiration reschedule
        fmap_full = AsmFrameMap()
        for s in range(ASM_SELECTION_INTERVAL_SLOTS):
            fmap_full.mark_unavailable(ChannelId.ASM1, s, global_slot=0)
        rat = AsmRatdmaController(node_id=1, rng=np.random.default_rng(7))
        assert rat.begin(ChannelId.ASM1, num_slots=1, current_global_slot=0, frame_map=fmap_full) is False
        assert rat.is_active is False

        # Start with 8 free slots, then mark all of them unavailable before they arrive -> reschedule_required
        fmap_inv = AsmFrameMap()
        free_slots = {10, 20, 30, 40, 50, 60, 70, 80}
        for s in range(ASM_SELECTION_INTERVAL_SLOTS):
            if s not in free_slots:
                fmap_inv.mark_unavailable(ChannelId.ASM1, s, global_slot=0)
        assert rat.begin(ChannelId.ASM1, num_slots=1, current_global_slot=0, frame_map=fmap_inv) is True
        assert rat.is_active is True and rat.channel == ChannelId.ASM1 and rat.num_slots == 1
        for s in free_slots:
            fmap_inv.mark_unavailable(ChannelId.ASM1, s, global_slot=5)
        resched_seen = False
        for g in range(ASM_SELECTION_INTERVAL_SLOTS + 1):
            d = rat.step_slot(g, fmap_inv)
            if d is not None and d.reschedule_required:
                resched_seen = True
                break
        assert resched_seen is True
        rat.reset()

        # 4) MITDMA segmentation tail sizes (1-slot & 2-slot tails, no-FEC), broadcast chain & ACK timeout
        b_1tail = segment_payload_into_mitdma_blocks(128 + 100, addressed=True, use_fec=True)
        assert [b.num_slots for b in b_1tail] == [1, 1]
        b_2tail = segment_payload_into_mitdma_blocks(128 + 400, addressed=True, use_fec=True)
        assert [b.num_slots for b in b_2tail] == [1, 2]
        b_nofec = segment_payload_into_mitdma_blocks(256 + 1280, addressed=False, use_fec=False)
        assert [b.link_id for b in b_nofec] == [1, 3]
        with pytest.raises(ValueError):
            segment_payload_into_mitdma_blocks(0, addressed=True)
        with pytest.raises(ValueError):
            encode_ack_nack_mask([15], [])
        with pytest.raises(ValueError):
            MitdmaChainSession(source_id=1, dest_id=2, session_id=1, channel=ChannelId.ASM1, blocks=[])
        with pytest.raises(ValueError):
            MitdmaChainSession(source_id=1, dest_id=2, session_id=1, channel=ChannelId.ASM1, blocks=b_1tail[1:])

        # Broadcast MITDMA (Msg 1) completes without ACK and starts quiet time
        bc_sess = MitdmaChainSession(
            source_id=1, dest_id=None, session_id=2, channel=ChannelId.ASM1,
            blocks=b_nofec, addressed=False, rng=np.random.default_rng(10),
        )
        rc_bc = AsmRateController()
        fmap_bc = AsmFrameMap()
        bc_events = []
        for g in range(1500):
            ev = bc_sess.step_slot(g, frame_map=fmap_bc, rate_controller=rc_bc)
            if ev is not None:
                bc_events.append(ev)
            if bc_sess.is_complete:
                break
        assert len(bc_events) == 2 and bc_sess.succeeded is True
        assert rc_bc.quiet_trigger_count == 1
        assert rc_bc.last_quiet_duration_s == pytest.approx(4.0)  # 1+3 slots * 1x

        # Addressed MITDMA with lost Msg 5 ACK times out and triggers retransmission automatically
        to_sess = MitdmaChainSession(
            source_id=1, dest_id=2, session_id=3, channel=ChannelId.ASM1,
            blocks=b_1tail, addressed=True, max_retransmissions=1, rng=np.random.default_rng(20),
        )
        rc_to = AsmRateController()
        fmap_to = AsmFrameMap()
        for g in range(3000):
            to_sess.step_slot(g, frame_map=fmap_to, rate_controller=rc_to)
            if to_sess.is_complete:
                break
        assert to_sess.is_complete is True
        assert to_sess.succeeded is False
        assert to_sess.retransmissions_done == 1

        # 5) Engine Msg 4 ACK timeout retries (3 retries -> failed), Msg 7 shore broadcast, preemption & shared_ledger
        v1 = VesselNode(node_id=1, mmsi=412300001, position=GeoPoint(31.0, 121.0))
        shore = ShoreStation(node_id=99, mmsi=412300099, position=GeoPoint(31.05, 121.05))
        eng = AsmProtocolEngine([v1], [shore], config=AsmEngineConfig(seed=55, skip_init_listen=True))
        eng.add_fatdma_reservation(
            AsmFatdmaReservation(base_node_id=99, channel=ChannelId.ASM1, offset=20, num_slots=4, timeout_minutes=2, increment=0)
        )
        with pytest.raises(KeyError):
            eng.add_fatdma_reservation(
                AsmFatdmaReservation(base_node_id=888, channel=ChannelId.ASM1, offset=20, num_slots=4, timeout_minutes=2, increment=0)
            )
        assert eng.enqueue_message(9999, AsmMessageRequest(AsmMessageType.BROADCAST, 100, 0)) is False
        # Queue addressed Msg 4 to non-existent dest 2 -> will time out and fail after 3 retries (4 total TX)
        eng.enqueue_message(1, AsmMessageRequest(AsmMessageType.ADDRESSED, 150, created_global_slot=0, dest_node_id=2))
        # Queue Msg 1 scheduled broadcast MITDMA
        eng.enqueue_message(1, AsmMessageRequest(AsmMessageType.SCHEDULED_BROADCAST, 600, created_global_slot=10))

        class _DummyLedger:
            def get_view(self, node_id: int) -> SlotStateView:
                return SlotStateView(node_id=node_id)

        ledger = _DummyLedger()
        msg4_tx_count = 0
        msg7_seen = False
        for g in range(3500):
            ctx = SlotContext(frame=g // SLOTS_PER_FRAME, slot=g % SLOTS_PER_FRAME, global_slot=g, time_s=g * SLOT_DURATION_S, shared_ledger=ledger)
            for p in eng.on_slot_start(ctx):
                eng.on_tx_granted(p, ctx)
                if p.payload_meta.get("msg_type") == int(AsmMessageType.ADDRESSED):
                    msg4_tx_count += 1
                if p.payload_meta.get("msg_type") == int(AsmMessageType.DLM):
                    msg7_seen = True
                    # Deliver shore Msg 7 to vessel 1
                    eng.on_rx_burst(
                        RxBurstEvent(
                            rx_node_id=1, tx_node_id=99, subsystem=SubsystemType.ASM,
                            channel=p.channel, global_slot=g, rx_power_dbm=-85.0,
                            sinr_db=20.0, c_n0_i0_db_hz=60.0, cqi=120, per=0.0,
                            decoded_ok=True, link_id=5, payload_meta=p.payload_meta,
                        ),
                        ctx,
                    )
            eng.on_slot_end(ctx)

        assert msg4_tx_count == 4  # 1 initial + 3 retries (§ A3-5.3)
        assert eng.addressed_messages_failed == 1
        assert msg7_seen is True
        # Vessel 1 frame map must now show shore Msg 7 reserved slot UNAVAILABLE
        v1_view = eng.get_slot_occupancy_view(1)
        assert v1_view.get_state(ChannelId.ASM1, (120 + 20) % SLOTS_PER_FRAME) == SlotState.UNAVAILABLE
        assert eng.get_slot_occupancy_view(9999).states_by_channel == {}
        eng.on_tx_preempted(
            TxProposal(1, SubsystemType.ASM, ChannelId.ASM1, 0, 1, 12.5, TxPriority.ASM),
            PreemptReason.HIGHER_PRIORITY_TX,
            SlotContext(0, 0, 0, 0.0),
        )
        assert eng.preempted_count == 1

        # 6) Dense 50-vessel ASM standalone run verifying collisions, quiet time & fast execution
        dense_vessels = [
            VesselNode(
                node_id=i,
                mmsi=412500000 + i,
                position=GeoPoint(31.0 + (i % 10) * 0.015, 121.0 + (i // 10) * 0.015),
            )
            for i in range(1, 51)
        ]
        dense_msgs = [
            (
                i,
                AsmMessageRequest(
                    msg_type=AsmMessageType.BROADCAST,
                    payload_bits=900,  # 3-slot Link ID 7
                    created_global_slot=(i * 17) % 1500 + m * 300,
                ),
            )
            for i in range(1, 51)
            for m in range(4)
        ]
        dense_summary = run_asm_standalone_simulation(
            dense_vessels,
            initial_messages=dense_msgs,
            duration_frames=2,
            config=AsmEngineConfig(seed=303, skip_init_listen=True),
        )
        assert dense_summary.total_tx_bursts >= 150
        assert dense_summary.quiet_time_triggers >= 150
        assert dense_summary.channel_load_asm1 > 0.0 and dense_summary.channel_load_asm2 > 0.0

