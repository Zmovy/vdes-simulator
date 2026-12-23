"""Phase 6 TDD Suite 1: Full-Stack Coupling Arbiter, SharedSlotLedger & VdesSimulator.

Covers:
- ITU-R M.2092-2 § A1-2.6, § A3-4.3.6, § A4-4.19.1, § A5-3.14, Annex 6 (§ A6-2, § A6-4)
- ITU-R M.1371-6 § A2-2.11.1, § A2-3.3.1.2
- Strict priority arbitration: P1 AIS > P2 ASM > P3 VDE-TER (in TBB) > P4 VDE-SAT
- Single-TX multi-RX & co-located half-duplex self-interference RX blocking
- Shared VDE-SAT/VDE-TER spectrum protection inside shore TBB control area (Pair C-F vs Pair A/B)
- Unified VdesSimulator in Standalone & Coupled modes, 2250-slot waterfall & efficiency attribution
"""

from __future__ import annotations

import pytest

from vdes_sim.core.types import (
    ChannelId,
    PreemptReason,
    SlotState,
    SubsystemType,
    TxPriority,
    TxProposal,
)
from vdes_sim.coupling.arbiter import SharedSlotLedger, TransceiverArbiter
from vdes_sim.coupling.simulator import (
    BurstStormTrafficGenerator,
    LogNormalShadowingWrapper,
    PeriodicTrafficGenerator,
    PoissonTrafficGenerator,
    VdesSimulator,
)
from vdes_sim.scenarios.schema import (
    AisConfig,
    AsmConfig,
    PhyConfig,
    ScenarioConfig,
    ShoreStationSpec,
    SimulationMode,
    TopologyConfig,
    TrafficConfig,
    VdeSatConfig,
    VdeTerConfig,
)


def _make_proposal(
    node_id: int,
    subsystem: SubsystemType,
    channel: ChannelId,
    slot: int,
    *,
    num_slots: int = 1,
    priority: TxPriority | None = None,
    link_id: int | None = None,
    is_uplink: bool = True,
) -> TxProposal:
    default_prio = {
        SubsystemType.AIS: TxPriority.AIS,
        SubsystemType.ASM: TxPriority.ASM,
        SubsystemType.VDE_TER: TxPriority.VDE_TER,
        SubsystemType.VDE_SAT: TxPriority.VDE_SAT,
    }[subsystem]
    return TxProposal(
        node_id=node_id,
        subsystem=subsystem,
        channel=channel,
        start_global_slot=slot,
        num_slots=num_slots,
        power_w=12.5,
        priority=priority if priority is not None else default_prio,
        link_id=link_id,
        is_uplink=is_uplink,
        payload_bits=168,
    )


class TestCoupledPriorityArbitrationAndSelfInterference:
    """Verify P1 > P2 > P3 > P4 arbitration, TX locking, TBB protection & half-duplex blocking."""

    def test_coupled_priority_arbitration_and_self_interference(self) -> None:
        arbiter = TransceiverArbiter(colocated_half_duplex=True)
        arbiter.set_node_service_area(node_id=1, in_vde_ter_service_area=True)

        # Case 1: All 4 subsystems propose on the exact same slot for vessel 1 -> AIS wins
        proposals = [
            _make_proposal(1, SubsystemType.VDE_SAT, ChannelId.VDE_SAT_PAIR_A_UL, 10, link_id=20),
            _make_proposal(1, SubsystemType.VDE_TER, ChannelId.VDE_TER_LOWER, 10, link_id=17),
            _make_proposal(1, SubsystemType.ASM, ChannelId.ASM1, 10, link_id=5),
            _make_proposal(1, SubsystemType.AIS, ChannelId.AIS1, 10),
        ]
        dec = arbiter.arbitrate(proposals, global_slot=10)

        assert len(dec.granted) == 1
        assert dec.granted[0].subsystem == SubsystemType.AIS
        assert len(dec.preempted) == 3
        assert {p.subsystem for p, _ in dec.preempted} == {
            SubsystemType.ASM,
            SubsystemType.VDE_TER,
            SubsystemType.VDE_SAT,
        }
        assert all(reason == PreemptReason.HIGHER_PRIORITY_TX for _, reason in dec.preempted)

        # Co-located half-duplex: vessel 1 is actively transmitting at slot 10 -> RX blocked
        assert 1 in dec.transmitting_nodes
        assert arbiter.is_rx_blocked_by_self_interference(1, global_slot=10) is True
        assert arbiter.is_rx_blocked_by_self_interference(2, global_slot=10) is False

        # Case 2: Next slot 11 -> AIS opposite-channel switching guard blocks AIS2 at slot 11
        ais_switch = [_make_proposal(1, SubsystemType.AIS, ChannelId.AIS2, 11)]
        dec_sw = arbiter.arbitrate(ais_switch, global_slot=11)
        assert len(dec_sw.granted) == 0
        assert len(dec_sw.preempted) == 1
        assert dec_sw.preempted[0][1] == PreemptReason.AIS_ADJACENT_SLOT_GUARD

        # Case 3: ASM vs VDE-TER vs VDE-SAT at slot 15 -> ASM (P2) wins
        dec2 = arbiter.arbitrate(
            [
                _make_proposal(1, SubsystemType.VDE_SAT, ChannelId.VDE_SAT_PAIR_A_UL, 15, link_id=20),
                _make_proposal(1, SubsystemType.VDE_TER, ChannelId.VDE_TER_LOWER, 15, link_id=17),
                _make_proposal(1, SubsystemType.ASM, ChannelId.ASM1, 15, num_slots=3, link_id=7),
            ],
            global_slot=15,
        )
        assert len(dec2.granted) == 1
        assert dec2.granted[0].subsystem == SubsystemType.ASM
        assert arbiter.is_rx_blocked_by_self_interference(1, global_slot=16) is True
        assert arbiter.is_rx_blocked_by_self_interference(1, global_slot=17) is True
        assert arbiter.is_rx_blocked_by_self_interference(1, global_slot=18) is False

        # During multi-slot ASM lock (slot 16), VDE-TER is blocked with TX_LOCKED
        dec_lock = arbiter.arbitrate(
            [_make_proposal(1, SubsystemType.VDE_TER, ChannelId.VDE_TER_LOWER, 16, link_id=17)],
            global_slot=16,
        )
        assert len(dec_lock.granted) == 0
        assert dec_lock.preempted[0][1] == PreemptReason.TX_LOCKED

        # Case 4: VDE-TER (P3) vs VDE-SAT (P4) inside TBB control area at slot 20 -> VDE-TER wins
        dec3 = arbiter.arbitrate(
            [
                _make_proposal(1, SubsystemType.VDE_SAT, ChannelId.VDE_SAT_PAIR_A_UL, 20, link_id=20),
                _make_proposal(1, SubsystemType.VDE_TER, ChannelId.VDE_TER_LOWER, 20, link_id=19),
            ],
            global_slot=20,
        )
        assert len(dec3.granted) == 1
        assert dec3.granted[0].subsystem == SubsystemType.VDE_TER
        assert dec3.preempted[0][0].subsystem == SubsystemType.VDE_SAT

        # Case 5: P1 AIS preempts ongoing multi-slot VDE-SAT burst (M.2092-2 § A4-4.19.1, § A5-3.14)
        dec_sat = arbiter.arbitrate(
            [
                _make_proposal(
                    2, SubsystemType.VDE_SAT, ChannelId.VDE_SAT_PAIR_A_UL, 30, num_slots=5, link_id=20
                )
            ],
            global_slot=30,
        )
        assert len(dec_sat.granted) == 1
        dec_ais_override = arbiter.arbitrate(
            [_make_proposal(2, SubsystemType.AIS, ChannelId.AIS1, 32)],
            global_slot=32,
        )
        assert len(dec_ais_override.granted) == 1
        assert dec_ais_override.granted[0].subsystem == SubsystemType.AIS

    def test_vde_sat_shared_pair_blocked_inside_tbb_service_area(self) -> None:
        """Per M.2092-2 § A6-4, shared Pairs C-F must not interfere with VDE-TER inside TBB area."""
        arbiter = TransceiverArbiter(colocated_half_duplex=True, enforce_tbb_spectrum_sharing=True)
        arbiter.set_node_service_area(node_id=10, in_vde_ter_service_area=True)
        arbiter.set_node_service_area(node_id=11, in_vde_ter_service_area=False)

        # Pair C UL (shared band) inside TBB area -> blocked as CHANNEL_UNAVAILABLE
        dec_shared_in = arbiter.arbitrate(
            [_make_proposal(10, SubsystemType.VDE_SAT, ChannelId.VDE_SAT_PAIR_C_UL, 40, link_id=20)],
            global_slot=40,
        )
        assert len(dec_shared_in.granted) == 0
        assert dec_shared_in.preempted[0][1] == PreemptReason.CHANNEL_UNAVAILABLE

        # Pair A UL (dedicated satellite band) inside TBB area -> allowed when transceiver free
        dec_ded_in = arbiter.arbitrate(
            [_make_proposal(10, SubsystemType.VDE_SAT, ChannelId.VDE_SAT_PAIR_A_UL, 41, link_id=20)],
            global_slot=41,
        )
        assert len(dec_ded_in.granted) == 1

        # Pair C UL outside TBB area -> allowed
        dec_shared_out = arbiter.arbitrate(
            [_make_proposal(11, SubsystemType.VDE_SAT, ChannelId.VDE_SAT_PAIR_C_UL, 40, link_id=20)],
            global_slot=40,
        )
        assert len(dec_shared_out.granted) == 1

    def test_shared_slot_ledger_merges_cross_layer_views(self) -> None:
        ledger = SharedSlotLedger()
        ledger.record_internal_tx(node_id=1, channel=ChannelId.AIS1, global_slot=100, num_slots=1)
        ledger.record_internal_tx(node_id=1, channel=ChannelId.ASM1, global_slot=105, num_slots=3)
        view = ledger.get_view(1)
        assert view.get_state(ChannelId.AIS1, 100) == SlotState.INTERNAL_TX
        assert view.get_state(ChannelId.ASM1, 105) == SlotState.INTERNAL_TX
        assert view.get_state(ChannelId.ASM1, 107) == SlotState.INTERNAL_TX
        assert view.get_state(ChannelId.ASM1, 108) == SlotState.FREE


class TestUnifiedVdesSimulator:
    """Verify VdesSimulator end-to-end in Standalone & Coupled modes with determinism."""

    def _build_small_coupled_scenario(self, mode: SimulationMode = SimulationMode.COUPLED) -> ScenarioConfig:
        return ScenarioConfig(
            id="test_coupled_mini",
            name="Mini Coupled Test",
            mode=mode,
            standalone_subsystem=SubsystemType.AIS if mode == SimulationMode.STANDALONE else None,
            duration_frames=1,
            seed=1234,
            topology=TopologyConfig(
                num_vessels=12,
                area_radius_nm=10.0,
                shore_stations=[
                    ShoreStationSpec(
                        node_id=1000,
                        mmsi=2190001,
                        lat_deg=0.0,
                        lon_deg=0.0,
                        coverage_radius_nm=25.0,
                    )
                ],
                leo_satellites=[],
            ),
            phy=PhyConfig(colocated_half_duplex=True),
            ais=AisConfig(enabled=True, skip_init_listen=True, enable_msg27=False),
            asm=AsmConfig(enabled=True, skip_init_listen=True),
            vde_ter=VdeTerConfig(enabled=True, enable_idle_lc_borrowing=True),
            vde_sat=VdeSatConfig(enabled=False),
            traffic=TrafficConfig(
                generator="poisson",
                asm_short_rate_per_vessel_per_min=2.0,
                vde_ter_short_rate_per_vessel_per_min=3.0,
                vde_ter_long_rate_per_vessel_per_min=0.5,
                vde_ter_long_payload_bytes=2000,
            ),
            capture_waterfall_frames=1,
        )

    def test_coupled_simulation_runs_deterministically_with_waterfall_and_attribution(self) -> None:
        cfg = self._build_small_coupled_scenario(SimulationMode.COUPLED)
        res1 = VdesSimulator(cfg).run()
        res2 = VdesSimulator(cfg).run()

        assert res1.model_dump() == res2.model_dump()
        assert res1.mode == SimulationMode.COUPLED
        assert res1.duration_frames == 1
        assert "ais" in res1.subsystems
        assert "asm" in res1.subsystems
        assert "vde_ter" in res1.subsystems
        assert res1.subsystems["ais"].tx_bursts > 0
        assert res1.subsystems["asm"].tx_bursts > 0
        assert res1.subsystems["vde_ter"].tx_bursts > 0
        assert res1.overall.self_interference_blocked_count >= 0
        assert res1.efficiency_attribution.theoretical_upper_bound_kbps > 0.0
        assert 0.0 <= res1.efficiency_attribution.efficiency_ratio <= 1.05
        assert len(res1.waterfall.events) > 0
        assert res1.waterfall.captured_frames == [0]

    def test_standalone_mode_activates_only_target_subsystem(self) -> None:
        cfg = self._build_small_coupled_scenario(SimulationMode.STANDALONE)
        res = VdesSimulator(cfg).run()

        assert res.mode == SimulationMode.STANDALONE
        assert list(res.subsystems.keys()) == ["ais"]
        assert res.subsystems["ais"].tx_bursts > 0
        assert res.overall.preempted_count == 0

    def test_builtin_traffic_generators(self) -> None:
        import numpy as np

        rng = np.random.default_rng(7)
        node_ids = [1, 2, 3, 4]
        p_gen = PoissonTrafficGenerator(rate_per_node_per_min=60.0)
        per_gen = PeriodicTrafficGenerator(period_slots=10)
        burst_gen = BurstStormTrafficGenerator(start_slot=5, end_slot=15, burst_count_per_node=2)

        poisson_total = sum(len(p_gen.generate_arrivals(s, node_ids, rng)) for s in range(100))
        periodic_at_10 = per_gen.generate_arrivals(10, node_ids, rng)
        burst_total = sum(len(burst_gen.generate_arrivals(s, node_ids, rng)) for s in range(20))

        assert poisson_total > 0
        assert len(periodic_at_10) == 4
        assert burst_total == 8

        # Verify LogNormalShadowingWrapper propagation plugin
        shadow = LogNormalShadowingWrapper(std_db=3.0, seed=7)
        pl_s = shadow.path_loss_db(10.0, 162.0)
        assert pl_s > 60.0
        zero_shadow = LogNormalShadowingWrapper(std_db=0.0, seed=7)
        assert zero_shadow.path_loss_db(10.0, 162.0) > 60.0

    def test_multi_frame_waterfall_captures_all_frames_with_per_frame_quota(self) -> None:
        """3-minute simulation must return all 3 frames [0, 1, 2] without frame 0 starving later frames."""
        from vdes_sim.scenarios.loader import load_preset_scenario

        base_sat = load_preset_scenario("open_ocean_sat")
        assert base_sat.duration_frames == 3
        # Default preset must not artificially truncate waterfall capture to frame 0 only
        assert base_sat.capture_waterfall_frames is None or base_sat.capture_waterfall_frames >= 3

        fast_sat = base_sat.model_copy(
            update={
                "topology": base_sat.topology.model_copy(update={"num_vessels": 20}),
            }
        )
        res = VdesSimulator(fast_sat).run()

        assert res.duration_frames == 3
        assert res.waterfall.total_frames == 3
        assert res.waterfall.captured_frames == [0, 1, 2]
        assert set(res.waterfall.frame_event_counts.keys()) == {0, 1, 2}
        for f_idx in (0, 1, 2):
            ev_in_frame = [ev for ev in res.waterfall.events if ev.frame == f_idx]
            assert len(ev_in_frame) > 0
            assert res.waterfall.frame_event_counts[f_idx] == len(ev_in_frame)

        # Verify tight per-frame event quota caps each frame independently instead of global starvation
        capped_res = VdesSimulator(fast_sat, max_waterfall_events_per_frame=25).run()
        assert capped_res.waterfall.captured_frames == [0, 1, 2]
        for f_idx in (0, 1, 2):
            ev_in_frame = [ev for ev in capped_res.waterfall.events if ev.frame == f_idx]
            assert 0 < len(ev_in_frame) <= 25
            assert capped_res.waterfall.frame_event_counts[f_idx] == len(ev_in_frame)

    def test_multi_frame_waterfall_preserves_empty_frames(self) -> None:
        """Even frames with 0 RF events must remain present in captured_frames and frame_event_counts."""
        silent_cfg = ScenarioConfig(
            id="silent_asm_2min",
            name="Silent 2-min ASM",
            mode=SimulationMode.STANDALONE,
            standalone_subsystem=SubsystemType.ASM,
            duration_frames=2,
            seed=7,
            topology=TopologyConfig(num_vessels=3, area_radius_nm=5.0),
            ais=AisConfig(enabled=False),
            asm=AsmConfig(enabled=True, skip_init_listen=True),
            vde_ter=VdeTerConfig(enabled=False),
            vde_sat=VdeSatConfig(enabled=False),
            traffic=TrafficConfig(asm_short_rate_per_vessel_per_min=0.0),
        )
        res = VdesSimulator(silent_cfg).run()
        assert res.waterfall.total_frames == 2
        assert res.waterfall.captured_frames == [0, 1]
        assert res.waterfall.frame_event_counts == {0: 0, 1: 0}
        assert res.waterfall.events == []

    def test_high_density_open_ocean_ais_goodput_bounded_and_waterfall_untruncated(self) -> None:
        """Reproduce 500–1500 vessel 450 NM open_ocean_sat anomalies (TDD Red -> Green):

        1. AIS single-collision-domain goodput must strictly stay <= 12.6 kbps (AIS1+AIS2 bound),
           efficiency attribution components must all be non-negative and sum to the theoretical
           upper bound, CH 75/76 Msg 27 must be tracked separately, and wide-area multi-cell
           spatial aggregate goodput must be reported as a separate supplementary metric.
        2. High-density waterfall must aggregate per (frame, lane, slot, num_slots) without
           truncating the second half of the frame (slot > 1500 must still contain AIS and
           VDE-SAT subframe 2 events, with priority-merged status and tx_count / collision_count).
        """
        from vdes_sim.scenarios.loader import load_preset_scenario

        base_sat = load_preset_scenario("open_ocean_sat")
        dense_sat = base_sat.model_copy(
            update={
                "duration_frames": 1,
                "topology": base_sat.topology.model_copy(
                    update={"num_vessels": 600, "area_radius_nm": 450.0, "max_distance_nm": 450.0}
                ),
            }
        )
        res = VdesSimulator(dense_sat).run()

        # --- Problem 1 assertions: AIS single-domain bound & conservation ---
        ais_m = res.subsystems["ais"]
        ais_bound = res.theoretical_bounds.ais.ideal_throughput_kbps
        assert ais_bound == pytest.approx(12.6, abs=1e-6)
        assert 0.0 < ais_m.throughput_kbps <= ais_bound

        # Supplementary wide-area terrestrial spatial aggregate goodput is reported separately
        assert ais_m.spatial_aggregate_goodput_kbps is not None
        assert ais_m.spatial_aggregate_goodput_kbps > ais_m.throughput_kbps
        assert ais_m.spatial_reuse_factor is not None
        assert ais_m.spatial_reuse_factor >= 1.0
        assert res.diagnostics.ais_goodput_scope == "satellite_single_receiver"
        assert res.diagnostics.ais_spatial_aggregate_goodput_kbps == pytest.approx(
            ais_m.spatial_aggregate_goodput_kbps, rel=1e-4
        )
        assert res.diagnostics.ais_msg27_goodput_kbps >= 0.0

        # Efficiency loss attribution: strictly non-negative, efficiency <= 1.0, total conserved
        attr = res.efficiency_attribution
        assert 0.0 <= attr.measured_throughput_kbps <= attr.theoretical_upper_bound_kbps
        assert 0.0 <= attr.efficiency_ratio <= 1.0
        assert attr.signaling_overhead_kbps >= 0.0
        assert attr.collision_and_backoff_loss_kbps >= 0.0
        assert attr.phy_error_and_arq_loss_kbps >= 0.0
        assert attr.quiet_and_preemption_loss_kbps >= 0.0
        assert attr.idle_or_underload_gap_kbps >= 0.0
        attributed_sum = (
            attr.measured_throughput_kbps
            + attr.signaling_overhead_kbps
            + attr.collision_and_backoff_loss_kbps
            + attr.phy_error_and_arq_loss_kbps
            + attr.quiet_and_preemption_loss_kbps
            + attr.idle_or_underload_gap_kbps
        )
        assert attributed_sum == pytest.approx(attr.theoretical_upper_bound_kbps, abs=0.01)

        # --- Problem 2 assertions: per-slot waterfall aggregation without tail truncation ---
        wf = res.waterfall
        frame0_events = [ev for ev in wf.events if ev.frame == 0]
        assert wf.frame_raw_event_counts[0] > 4000
        assert wf.frame_event_counts[0] == len(frame0_events)
        assert len(frame0_events) < wf.frame_raw_event_counts[0]

        # Must cover full 0..2249 timeline including second half (slot > 1500)
        ais_late = [ev for ev in frame0_events if ev.lane in ("ais1", "ais2") and ev.slot > 1500]
        sat_sf2 = [
            ev
            for ev in frame0_events
            if ev.lane in ("vde_sat_ul", "vde_sat_dl") and ev.slot >= 1530
        ]
        assert len(ais_late) > 50
        assert len(sat_sf2) > 0

        # Concurrent slots must record tx_count > 1 and collision_count when colliding
        assert any(ev.tx_count > 1 for ev in frame0_events)
        # Keys (frame, lane, slot, num_slots) must be strictly unique after aggregation
        keys = [(ev.frame, ev.lane, ev.slot, ev.num_slots) for ev in frame0_events]
        assert len(keys) == len(set(keys))

    def test_wide_area_terrestrial_only_ais_goodput_never_exceeds_single_cell_bound(self) -> None:
        """Even without a LEO satellite, wide-area 450 NM terrestrial AIS single-cell goodput <= 12.6 kbps."""
        cfg = ScenarioConfig(
            id="wide_terr_ais_600",
            name="Wide Terrestrial AIS 600",
            mode=SimulationMode.STANDALONE,
            standalone_subsystem=SubsystemType.AIS,
            duration_frames=1,
            seed=2026,
            topology=TopologyConfig(
                num_vessels=600,
                area_radius_nm=450.0,
                max_distance_nm=450.0,
                class_a_ratio=1.0,
                class_b_so_ratio=0.0,
                class_b_cs_ratio=0.0,
                speed_min_knots=15.0,
                speed_max_knots=22.0,
                shore_stations=[],
                leo_satellites=[],
            ),
            ais=AisConfig(enabled=True, skip_init_listen=True, enable_msg27=False),
            asm=AsmConfig(enabled=False),
            vde_ter=VdeTerConfig(enabled=False),
            vde_sat=VdeSatConfig(enabled=False),
        )
        res = VdesSimulator(cfg).run()
        ais_m = res.subsystems["ais"]
        assert 0.0 < ais_m.throughput_kbps <= res.theoretical_bounds.ais.ideal_throughput_kbps
        assert ais_m.spatial_aggregate_goodput_kbps is not None
        assert ais_m.spatial_aggregate_goodput_kbps > ais_m.throughput_kbps
        assert res.diagnostics.ais_goodput_scope == "terrestrial_single_cell"
        assert res.efficiency_attribution.efficiency_ratio <= 1.0
