"""Phase 8 TDD tests: Protocol/simulator defect fixes & 4 preset scenario regression checks.

Covers:
1. VDE-SAT ASC 6-burst scheduling anti-starvation (#10, #12, #13, #34) & UL idle DC timeout release
2. VdeSatRacController.rate_limited_count deduplication (no per-slot inflation)
3. VDE-SAT UL variable short message payload tiers (Link IDs 21-24) & sat_external_i0_dbw_hz UL ACM
4. LAIS Msg 27 uniform [0, 6750) phase init & CH75/CH76 dual-channel balance
5. ASM Link ID 4 satellite uplink (8 ms guard) & satellite single-receiver RX/goodput
6. BurstStormTrafficGenerator short-vs-long differentiation
7. VDE-TER CQI-aware initial Link ID, dynamic RAC backoff, & coastal S2S direct neighbor selection
8. Four built-in preset scenario regression assertions
"""

from __future__ import annotations

import numpy as np
import pytest

from vdes_sim.core.constants import SLOTS_PER_FRAME
from vdes_sim.core.entities import LeoSatellite, ShoreStation, VesselClass, VesselNode
from vdes_sim.core.types import ChannelId, GeoPoint, SlotContext
from vdes_sim.coupling.simulator import VdesSimulator
from vdes_sim.protocols.ais.access import MSG27_INTERVAL_SLOTS
from vdes_sim.protocols.ais.engine import AisEngineConfig, AisProtocolEngine
from vdes_sim.protocols.vde_sat.engine import (
    VdeSatEngineConfig,
    VdeSatLongSessionRequest,
    VdeSatProtocolEngine,
)
from vdes_sim.protocols.vde_sat.rac import (
    MacControlMessage,
    SatRacAccessRequest,
    VdeSatRacController,
)
from vdes_sim.protocols.vde_sat.slotmap import ChannelPairId, VdeSatMessageType, VdeSatSlotmap
from vdes_sim.protocols.vde_sat.uplink_session import VdeSatUplinkRxSession
from vdes_sim.scenarios.loader import load_preset_scenario
from vdes_sim.scenarios.schema import (
    AisConfig,
    AsmConfig,
    LeoSatelliteSpec,
    PhyConfig,
    ScenarioConfig,
    SimulationMode,
    TopologyConfig,
    TrafficConfig,
    VdeSatConfig,
    VdeTerConfig,
)


def _make_test_vessels(count: int, center_lat: float = 10.0, center_lon: float = 0.0) -> list[VesselNode]:
    vessels: list[VesselNode] = []
    for i in range(count):
        vessels.append(
            VesselNode(
                node_id=i + 1,
                mmsi=200000001 + i,
                position=GeoPoint(lat_deg=center_lat + (i % 5) * 0.05, lon_deg=center_lon + (i // 5) * 0.05),
                sog_knots=12.0,
                cog_deg=90.0,
                heading_deg=90.0,
                vessel_class=VesselClass.CLASS_A,
                tx_power_high_w=12.5,
            )
        )
    return vessels


def test_vde_sat_asc_never_starves_msg12_or_msg34_and_reclaims_idle_ul_dc() -> None:
    """With 5+ active UL sessions & pending #34 ACKs, ASC must still schedule #12 and #34 without dropping #34,
    and idle UL sessions receiving 0 bursts for 3 consecutive subframes must be released."""
    vessels = _make_test_vessels(8, center_lat=20.0, center_lon=0.0)
    sat = LeoSatellite(
        node_id=20000,
        sat_id=1,
        subsatellite_point=GeoPoint(lat_deg=17.0, lon_deg=0.0),
        altitude_km=600.0,
    )
    eng = VdeSatProtocolEngine(
        vessels,
        sat,
        config=VdeSatEngineConfig(
            seed=7,
            pair_id=ChannelPairId.A,
            enable_variable_short_messages=True,
            additional_rac_link_ids=(21, 22, 23, 24),
        ),
    )

    # Inject 5 active UL RX sessions that have not completed (simulating heavy UL load)
    for i in range(1, 6):
        eng._sat_active_ul_rx[(i, i)] = VdeSatUplinkRxSession(
            session_id=i,
            source_node_id=i,
            dest_node_id=sat.node_id,
            satellite_id=sat.sat_id,
            link_id=22,
        )
    # Also queue 10 pending UL short ACKs (#34 -> requires 2 bursts of 6+4 ships)
    eng._sat_pending_ul_short_acks.extend([1, 2, 3, 4, 5, 6, 7, 8, 1, 2])

    ctx0 = SlotContext(frame=0, slot=90, global_slot=90, time_s=90 * 0.0266667)
    eng._plan_subframe_at_asc(ctx0, sf_in_frame=0, global_sf=0)

    # Collect all planned ASC items in [90, 180)
    planned_asc = [
        item
        for gslot, items in eng._sat_planned_tx.items()
        if 90 <= gslot < 180
        for item in items
        if item.kind.startswith("asc")
    ]
    assert len(planned_asc) <= 6
    kinds = [p.kind for p in planned_asc]
    assert "asc_mac" in kinds
    assert "asc_alloc12" in kinds, f"#12 allocation was starved by #13: {kinds}"
    assert "asc_ack34" in kinds, f"#34 short ACK was starved by #13: {kinds}"
    # Unsent overflow #34 ACKs must remain queued instead of being popped and silently lost
    sent_ack34_ships = sum(len(p.payload_meta.get("acked_ships", [])) for p in planned_asc if p.kind == "asc_ack34")
    assert sent_ack34_ships + len(eng._sat_pending_ul_short_acks) == 10

    # Now advance 3 more subframes without ANY ul_dc bursts arriving -> idle sessions must be reclaimed!
    for sf_idx, gslot in enumerate((810, 1530, 2340), start=1):
        ctx_sf = SlotContext(
            frame=gslot // SLOTS_PER_FRAME,
            slot=gslot % SLOTS_PER_FRAME,
            global_slot=gslot,
            time_s=gslot * 0.0266667,
        )
        eng._plan_subframe_at_asc(ctx_sf, sf_in_frame=sf_idx % 3, global_sf=sf_idx)

    assert len(eng._sat_active_ul_rx) == 0, "Idle UL sessions were not released after 3 silent subframes"
    assert eng.ul_sessions_failed >= 5


def test_vde_sat_rac_rate_limited_count_does_not_inflate_per_slot() -> None:
    """A single rate-limited RAC request waiting across hundreds of slots must only increment
    rate_limited_count once while quota remains 0, not once per 26.67 ms slot."""
    rng = np.random.default_rng(42)
    rac = VdeSatRacController(node_id=1, rng=rng)
    slotmap = VdeSatSlotmap(pair_id=ChannelPairId.A, half_duplex=True)
    mac = MacControlMessage(rac_message_access_limit=3)

    # Exhaust 15-minute quota (3 transmissions)
    rac.record_transmission(100)
    rac.record_transmission(200)
    rac.record_transmission(300)
    assert rac.remaining_quota(350, mac) == 0

    req = SatRacAccessRequest(
        msg_type=VdeSatMessageType.UL_SHORT_ACK,
        source_node_id=1,
        dest_node_id=20000,
        payload_bytes=1,
        created_global_slot=350,
    )

    # Simulate engine polling this waiting request for 500 consecutive slots
    for gslot in range(350, 850):
        sched = rac.schedule_access(req, current_global_slot=gslot, slotmap=slotmap, mac=mac)
        assert sched is None

    assert rac.rate_limited_count == 1, f"Expected 1 rate-limit count, got {rac.rate_limited_count}"


def test_vde_sat_ul_variable_payload_tiers_and_external_i0_acm() -> None:
    """Variable short message payload tiers should trigger Link IDs 21-24, and PhyConfig.sat_external_i0_dbw_hz
    should lower uplink C/(N0+I0) and trigger realistic UL Link ID adaptation."""
    cfg = ScenarioConfig(
        id="test_sat_tiers",
        name="Test SAT Tiers",
        mode=SimulationMode.COUPLED,
        duration_frames=3,
        seed=123,
        topology=TopologyConfig(
            num_vessels=40,
            center_lat_deg=20.0,
            center_lon_deg=-150.0,
            area_radius_nm=300.0,
            min_distance_nm=20.0,
            max_distance_nm=300.0,
            leo_satellites=[
                LeoSatelliteSpec(
                    node_id=20000,
                    sat_id=1,
                    subsatellite_lat_deg=17.0,
                    subsatellite_lon_deg=-150.0,
                    altitude_km=600.0,
                    tx_power_dbw=-7.8,
                    min_elevation_deg=5.0,
                )
            ],
        ),
        phy=PhyConfig(sat_external_i0_dbw_hz=-199.0),
        ais=AisConfig(enabled=False),
        asm=AsmConfig(enabled=False),
        vde_ter=VdeTerConfig(enabled=False),
        vde_sat=VdeSatConfig(
            enabled=True,
            pair_id="A",
            enable_variable_short_messages=True,
            additional_rac_link_ids=[21, 22, 23, 24],
            rac_15min_access_limit=10,
            enforce_pfd_mask=True,
        ),
        traffic=TrafficConfig(
            generator="poisson",
            vde_sat_ul_short_rate_per_vessel_per_min=1.0,
            vde_sat_ul_short_payload_bytes=60,
            vde_sat_ul_short_payload_tiers=[60, 240, 480, 800],
            vde_sat_ul_short_ack_ratio=0.5,
            vde_sat_ul_long_rate_per_vessel_per_min=0.1,
            vde_sat_ul_long_payload_bytes=2048,
            vde_sat_dl_long_rate_per_min=1.0,
            vde_sat_dl_long_payload_bytes=6144,
        ),
    )

    res = VdesSimulator(cfg).run()
    ul_lids = res.diagnostics.vde_sat_ul_link_id_counts
    dl_lids = res.diagnostics.vde_sat_dl_link_id_counts
    # Should observe all variable short Link IDs 21, 22, 23, 24 in uplink
    for lid_str in ("21", "22", "23", "24"):
        assert ul_lids.get(lid_str, 0) > 0, f"Expected UL Link ID {lid_str} > 0, got {ul_lids}"
    assert len(dl_lids) >= 2, f"Expected multiple DL Link IDs, got {dl_lids}"
    assert len(res.diagnostics.vde_sat_ul_msg_type_counts) > 0
    assert len(res.diagnostics.vde_sat_dl_msg_type_counts) > 0
    assert res.diagnostics.vde_sat_pfd_clamped_tx > 0


def test_lais_msg27_uniform_3min_phase_and_ch75_ch76_balance() -> None:
    """LAIS Msg 27 must initialize uniformly over [0, 6750) across all 3 frames and both CH75 & CH76."""
    vessels = _make_test_vessels(120, center_lat=20.0, center_lon=-150.0)
    eng = AisProtocolEngine(
        vessels,
        config=AisEngineConfig(seed=99, enable_msg27=True, skip_init_listen=True),
    )
    starts = [rt.mssa._next_due_global for rt in eng._vessels.values() if rt.mssa is not None]
    init_chs = [rt.mssa._next_channel for rt in eng._vessels.values() if rt.mssa is not None]

    assert len(starts) == 120
    # Must span all 3 frames in [0, 6750)
    f0 = sum(1 for s in starts if 0 <= s < SLOTS_PER_FRAME)
    f1 = sum(1 for s in starts if SLOTS_PER_FRAME <= s < 2 * SLOTS_PER_FRAME)
    f2 = sum(1 for s in starts if 2 * SLOTS_PER_FRAME <= s < MSG27_INTERVAL_SLOTS)
    assert f0 > 15 and f1 > 15 and f2 > 15, f"Unbalanced frame phase: f0={f0}, f1={f1}, f2={f2}"
    assert init_chs.count(ChannelId.CH75) > 30
    assert init_chs.count(ChannelId.CH76) > 30

    # End-to-end open ocean simulator waterfall & diagnostics split CH75 / CH76
    cfg = ScenarioConfig(
        id="test_lais_split",
        name="Test LAIS Split",
        mode=SimulationMode.COUPLED,
        duration_frames=3,
        seed=55,
        topology=TopologyConfig(
            num_vessels=60,
            center_lat_deg=20.0,
            center_lon_deg=-150.0,
            area_radius_nm=250.0,
            class_a_ratio=1.0,
            class_b_so_ratio=0.0,
            class_b_cs_ratio=0.0,
            leo_satellites=[
                LeoSatelliteSpec(
                    node_id=20000,
                    sat_id=1,
                    subsatellite_lat_deg=18.0,
                    subsatellite_lon_deg=-150.0,
                    altitude_km=600.0,
                )
            ],
        ),
        ais=AisConfig(enabled=True, enable_msg27=True),
        asm=AsmConfig(enabled=False),
        vde_ter=VdeTerConfig(enabled=False),
        vde_sat=VdeSatConfig(enabled=False),
        traffic=TrafficConfig(ais_ratdma_rate_per_vessel_per_min=0.0),
    )
    res = VdesSimulator(cfg).run()
    assert "ch75" in res.waterfall.lanes and "ch76" in res.waterfall.lanes
    assert res.diagnostics.ais_msg27_ch75_tx_count > 10
    assert res.diagnostics.ais_msg27_ch76_tx_count > 10
    assert res.diagnostics.ais_msg27_ch75_decoded > 5
    assert res.diagnostics.ais_msg27_ch76_decoded > 5


def test_asm_satellite_uplink_link_id_4_end_to_end() -> None:
    """Open-ocean ASM with enable_satellite_uplink=True must transmit Link ID 4 (8 ms guard)
    and decode messages at the LEO satellite single receiver."""
    cfg = ScenarioConfig(
        id="test_asm_sat4",
        name="Test ASM Link ID 4",
        mode=SimulationMode.COUPLED,
        duration_frames=2,
        seed=77,
        topology=TopologyConfig(
            num_vessels=30,
            center_lat_deg=20.0,
            center_lon_deg=-150.0,
            area_radius_nm=250.0,
            leo_satellites=[
                LeoSatelliteSpec(
                    node_id=20000,
                    sat_id=1,
                    subsatellite_lat_deg=18.5,
                    subsatellite_lon_deg=-150.0,
                    altitude_km=600.0,
                    min_elevation_deg=5.0,
                )
            ],
        ),
        ais=AisConfig(enabled=False),
        asm=AsmConfig(
            enabled=True,
            default_link_id=4,
            enable_satellite_uplink=True,
            satellite_uplink_ratio=1.0,
        ),
        vde_ter=VdeTerConfig(enabled=False),
        vde_sat=VdeSatConfig(enabled=False),
        traffic=TrafficConfig(
            generator="poisson",
            asm_short_rate_per_vessel_per_min=0.8,
            asm_payload_bits=512,
            asm_addressed_ratio=0.0,
        ),
    )
    res = VdesSimulator(cfg).run()
    asm_m = res.subsystems["asm"]
    assert res.diagnostics.asm_sat_link4_tx_count > 15
    assert res.diagnostics.asm_sat_link4_rx_decoded > 10
    assert asm_m.rx_decoded > 10
    assert asm_m.pdr > 0.5
    assert asm_m.throughput_kbps > 0.0
    assert asm_m.goodput_scope == "satellite_single_receiver"


def test_burst_storm_differentiates_short_and_long_sessions() -> None:
    """BurstStormTrafficGenerator should trigger high-concurrency short emergency messages
    while generating a realistic scaled subset of long sessions rather than 2x every vessel."""
    cfg = load_preset_scenario("emergency_storm")
    res = VdesSimulator(cfg).run()
    # VDE-SAT must not suffer 0 completed uplink sessions or 1M+ rate_limited_count
    assert res.diagnostics.vde_sat_ul_sessions_completed > 0
    assert res.diagnostics.vde_sat_dl_sessions_completed > 0
    assert res.diagnostics.vde_sat_rac_rate_limited < 5000
    assert res.diagnostics.asm_quiet_time_triggers > 0
    assert res.diagnostics.vde_ter_borrowed_lc_rac_tx > 0
    assert res.overall.preempted_count > 0


@pytest.mark.parametrize(
    "scenario_id",
    ["port_dense", "coastal_transition", "open_ocean_sat", "emergency_storm"],
)
def test_four_builtin_presets_regression_targets(scenario_id: str) -> None:
    """Verify all 4 tuned built-in preset scenarios cleanly demonstrate their target mechanisms."""
    cfg = load_preset_scenario(scenario_id)
    res = VdesSimulator(cfg).run()
    d = res.diagnostics

    if scenario_id == "port_dense":
        assert set(res.subsystems.keys()) == {"ais", "asm", "vde_ter"}
        assert res.overall.pdr >= 0.90
        assert res.overall.latency_p95_s <= cfg.sla.max_p95_latency_s
        assert d.vde_ter_borrowed_lc_rac_tx > 0
        assert d.vde_ter_long_sessions_completed > 0
        assert d.ais_msg27_tx_count == 0

    elif scenario_id == "coastal_transition":
        assert not cfg.ais.enable_msg27, "No satellite in coastal_transition; Msg 27 must be disabled"
        assert res.overall.pdr >= 0.80
        assert d.vde_ter_s2s_direct > 0, "Expected out-of-coverage direct S2S sessions"
        assert d.vde_ter_acm_link_changes > 0, "Expected VDE-TER ACM link transitions"
        for lid in ("17", "18", "19"):
            assert d.vde_ter_link_id_counts.get(lid, 0) > 0, (
                f"Expected VDE-TER Link ID {lid} in coastal_transition, got {d.vde_ter_link_id_counts}"
            )

    elif scenario_id == "open_ocean_sat":
        assert {"ais", "asm", "vde_sat"}.issubset(set(res.subsystems.keys()))
        assert d.ais_msg27_ch75_tx_count > 10 and d.ais_msg27_ch76_tx_count > 10
        assert d.asm_sat_link4_rx_decoded > 10
        assert d.vde_sat_pfd_clamped_tx > 0
        assert d.vde_sat_ul_sessions_completed > 0
        assert d.vde_sat_dl_sessions_completed > 0
        assert d.vde_sat_rac_rate_limited < 2000
        for lid in ("20", "21", "22", "23", "24"):
            assert d.vde_sat_ul_link_id_counts.get(lid, 0) > 0, (
                f"Expected VDE-SAT UL Link ID {lid}, got {d.vde_sat_ul_link_id_counts}"
            )

    elif scenario_id == "emergency_storm":
        assert set(res.subsystems.keys()) == {"ais", "asm", "vde_ter", "vde_sat"}
        assert d.vde_sat_ul_sessions_completed > 0
        assert d.vde_sat_dl_sessions_completed > 0
        assert d.asm_quiet_time_triggers > 0
        assert d.vde_ter_borrowed_lc_rac_tx > 0
        assert res.overall.preempted_count > 0
        # Ensure LEO satellite trajectory passes through useful mid-elevation window
        assert len(d.vde_sat_elevation_samples) > 0
        elevs = [s["elevation_deg"] for s in d.vde_sat_elevation_samples]
        assert min(elevs) < 65.0
