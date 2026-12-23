"""Phase 1 Red/Green TDD tests: ITU standard constants, UTC clock, types, entities & plugins."""

from __future__ import annotations

import math
import pytest

from vdes_sim.core.clock import SimClock, SlotRef
from vdes_sim.core.constants import (
    AIS_BIT_RATE_BPS,
    AIS_BUFFER_BITS,
    AIS_CLASS_A_REPORTING_INTERVALS_S,
    AIS_CLASS_B_CS_REPORTING_INTERVALS_S,
    AIS_CLASS_B_SO_REPORTING_INTERVALS_S,
    AIS_CO_CHANNEL_REJECTION_DB,
    AIS_CRC_BITS,
    AIS_DEFAULT_DATA_BITS,
    AIS_MULTISLOT_MAX_DATA_BITS,
    AIS_PACKET_TOTAL_BITS,
    AIS_SENSITIVITY_DBM,
    AIS_SENSITIVITY_PER,
    AIS_TX_POWER_W,
    CHANNEL_SPECS,
    FRAME_DURATION_S,
    LINK_ID_SPECS,
    SAT_ANTENNA_GAIN_TABLE_56,
    SAT_FEED_LOSS_DB,
    SAT_N0_DBW_HZ,
    SAT_NOISE_TEMP_K,
    SHIP_ANTENNA_GAIN_TABLE_14,
    SHIP_N0_DBM_HZ,
    SHIP_N0_PLUS_I0_DBM_HZ,
    SHIP_NOISE_TEMP_K,
    SLOT_DURATION_MS,
    SLOT_DURATION_S,
    SLOTS_PER_FRAME,
)
from vdes_sim.core.entities import LeoSatellite, NavStatus, ShoreStation, VesselClass, VesselNode
from vdes_sim.core.types import ChannelId, GeoPoint, SubsystemType, TxPriority
from vdes_sim.plugins.base import (
    BaseAcmPolicy,
    BasePropagationModel,
    BaseRacBackoffPolicy,
    BaseResourceScheduler,
    BaseTrafficGenerator,
    PluginRegistry,
    ProtocolEngine,
)


class TestConstantsCompliance:
    """Verify normative tables from ITU-R M.2092-2 (02/2026) and M.1371-6 (02/2026)."""

    def test_global_timebase_constants(self) -> None:
        assert FRAME_DURATION_S == 60.0
        assert SLOTS_PER_FRAME == 2250
        assert math.isclose(SLOT_DURATION_S, 60.0 / 2250.0, rel_tol=1e-12)
        assert math.isclose(SLOT_DURATION_MS, 60_000.0 / 2250.0, rel_tol=1e-12)

    def test_ais_m1371_6_tables_compliance(self) -> None:
        # Table 3 & Table 12
        assert AIS_BIT_RATE_BPS == 9600
        assert AIS_PACKET_TOTAL_BITS == 256
        assert AIS_DEFAULT_DATA_BITS == 168
        assert AIS_CRC_BITS == 16
        assert AIS_BUFFER_BITS == 24
        # 8 ramp + 24 training + 8 start + 168 data + 16 CRC + 8 end + 24 buffer = 256
        assert 8 + 24 + 8 + AIS_DEFAULT_DATA_BITS + AIS_CRC_BITS + 8 + AIS_BUFFER_BITS == 256

        # Table 7
        assert AIS_SENSITIVITY_DBM == -107.0
        assert AIS_SENSITIVITY_PER == 0.20
        assert AIS_CO_CHANNEL_REJECTION_DB == 10.0

        # Table 3 & Annex 6 transmit powers
        assert AIS_TX_POWER_W["class_a_high"] == 12.5
        assert AIS_TX_POWER_W["class_a_low"] == 1.0
        assert AIS_TX_POWER_W["class_b_so_high"] == 5.0
        assert AIS_TX_POWER_W["class_b_so_low"] == 1.0
        assert AIS_TX_POWER_W["class_b_cs"] == 2.0

        # Table 21 multi-slot max data bits
        assert AIS_MULTISLOT_MAX_DATA_BITS == {
            1: 136,
            2: 360,
            3: 584,
            4: 808,
            5: 1032,
        }

        # Table 1 Class A reporting intervals
        assert AIS_CLASS_A_REPORTING_INTERVALS_S["anchored_le_3kn"] == 180.0
        assert AIS_CLASS_A_REPORTING_INTERVALS_S["anchored_gt_3kn"] == 10.0
        assert AIS_CLASS_A_REPORTING_INTERVALS_S["0_to_14kn"] == 10.0
        assert math.isclose(
            AIS_CLASS_A_REPORTING_INTERVALS_S["0_to_14kn_changing_course"], 10.0 / 3.0, rel_tol=1e-9
        )
        assert AIS_CLASS_A_REPORTING_INTERVALS_S["14_to_23kn"] == 6.0
        assert AIS_CLASS_A_REPORTING_INTERVALS_S["14_to_23kn_changing_course"] == 2.0
        assert AIS_CLASS_A_REPORTING_INTERVALS_S["gt_23kn"] == 2.0

        # Table 2 Class B SO & CS reporting intervals
        assert AIS_CLASS_B_SO_REPORTING_INTERVALS_S["le_2kn"] == (180.0, 180.0)
        assert AIS_CLASS_B_SO_REPORTING_INTERVALS_S["2_to_14kn"] == (30.0, 30.0)
        assert AIS_CLASS_B_SO_REPORTING_INTERVALS_S["14_to_23kn"] == (15.0, 30.0)
        assert AIS_CLASS_B_SO_REPORTING_INTERVALS_S["14_to_23kn_changing_course"] == (5.0, 15.0)
        assert AIS_CLASS_B_SO_REPORTING_INTERVALS_S["gt_23kn"] == (5.0, 15.0)
        assert AIS_CLASS_B_CS_REPORTING_INTERVALS_S["le_2kn"] == 180.0
        assert AIS_CLASS_B_CS_REPORTING_INTERVALS_S["2_to_14kn"] == 30.0
        assert AIS_CLASS_B_CS_REPORTING_INTERVALS_S["gt_14kn"] == 15.0

    def test_asm_link_ids_table_7(self) -> None:
        # M.2092-2 Table 7: Link IDs 1..7
        expected = {
            # id: (slots, guard_ms, fec_rate, out_bytes, es_n0, c_n0_i0)
            1: (1, 0.83, 1.0, 48, 11.0, 50.8),
            2: (2, 0.83, 1.0, 112, 11.0, 50.8),
            3: (3, 0.83, 1.0, 176, 11.0, 50.8),
            4: (3, 8.0, 0.75, 119, 4.5, 44.3),
            5: (1, 0.83, 0.75, 36, 5.3, 45.1),
            6: (2, 0.83, 0.75, 84, 5.0, 44.8),
            7: (3, 0.83, 0.75, 132, 4.8, 44.6),
        }
        for lid, (slots, guard_ms, fec_rate, out_bytes, es_n0, c_n0_i0) in expected.items():
            spec = LINK_ID_SPECS[lid]
            assert spec.subsystem == SubsystemType.ASM
            assert spec.burst_slots == slots
            assert math.isclose(spec.guard_time_ms, guard_ms, abs_tol=1e-6)
            assert math.isclose(spec.fec_rate, fec_rate, abs_tol=1e-6)
            assert spec.fec_output_bytes == out_bytes
            assert spec.fec_output_bits == out_bytes * 8
            assert spec.symbol_rate_ksps == 9.6
            assert spec.signal_bw_khz == 13.0
            assert spec.crc_bits == 32
            assert spec.es_n0_awgn_db == es_n0
            assert spec.c_n0_i0_threshold_db_hz == c_n0_i0

    def test_vde_ter_link_ids_tables_8_and_34(self) -> None:
        # M.2092-2 Table 8 & Table 34: Link IDs 11..19
        expected = {
            # id: (bw, sym_rate, power_w, fec_rate, out_bytes, es_n0, c_n0_i0, sens_1pct)
            11: (25.0, 19.2, 12.5, 0.5, 54, 1.0, 43.8, -111.0),
            12: (25.0, 19.2, 11.0, 0.75, 121, 7.9, 50.7, None),
            13: (25.0, 19.2, 6.5, 0.75, 162, 10.2, 53.0, -108.0),
            14: (50.0, 38.4, 12.5, 0.5, 112, 1.0, 46.8, -108.0),
            15: (50.0, 38.4, 11.0, 0.75, 252, 7.9, 53.7, None),
            16: (50.0, 38.4, 6.5, 0.75, 336, 10.2, 56.0, -105.0),
            17: (100.0, 76.8, 12.5, 0.5, 234, 1.0, 49.9, -105.0),
            18: (100.0, 76.8, 11.0, 0.75, 504, 7.9, 56.8, None),
            19: (100.0, 76.8, 6.5, 0.75, 702, 10.2, 59.1, -102.0),
        }
        for lid, (bw, rs, pw, fec, out_b, es_n0, cn0, sens) in expected.items():
            spec = LINK_ID_SPECS[lid]
            assert spec.subsystem == SubsystemType.VDE_TER
            assert spec.channel_bw_khz == bw
            assert spec.symbol_rate_ksps == rs
            assert spec.tx_power_w == pw
            assert spec.burst_slots == 1
            assert math.isclose(spec.fec_rate, fec, abs_tol=1e-6)
            assert spec.fec_output_bytes == out_b
            assert spec.es_n0_awgn_db == es_n0
            assert spec.c_n0_i0_threshold_db_hz == cn0
            assert spec.sensitivity_1pct_dbm == sens
            assert spec.crc_bits == 32

    def test_vde_sat_link_ids_tables_9_10_11(self) -> None:
        # Table 9: Uplink 20..24
        ul_expected = {
            20: (5, 2.1, 16, 12.5, 0.25, 12, 16, -0.9, 32.3),
            21: (1, 33.6, None, 11.0, 2.0 / 3.0, 92, 32, 3.9, 49.2),
            22: (3, 33.6, None, 11.0, 2.0 / 3.0, 390, 32, 3.9, 49.2),
            23: (3, 33.6, None, 10.0, 2.0 / 3.0, 568, 32, 8.0, 53.3),
            24: (3, 33.6, None, 6.0, 5.0 / 6.0, 947, 32, 12.2, 57.5),
        }
        for lid, (slots, rs, sf, pw, fec, out_b, crc, es_n0, cn0) in ul_expected.items():
            spec = LINK_ID_SPECS[lid]
            assert spec.subsystem == SubsystemType.VDE_SAT
            assert spec.direction == "uplink"
            assert spec.burst_slots == slots
            assert spec.symbol_rate_ksps == rs
            assert spec.spreading_factor == sf
            assert spec.tx_power_w == pw
            assert math.isclose(spec.fec_rate, fec, abs_tol=1e-6)
            assert spec.fec_output_bytes == out_b
            assert spec.crc_bits == crc
            assert spec.es_n0_awgn_db == es_n0
            assert spec.c_n0_i0_threshold_db_hz == cn0

        # Table 10: Downlink 90-slot 25..29
        dl_long = {
            25: (50.0, 42.0, 4.2, 8, 0.5, 597, -2.0, 34.2),
            26: (50.0, 42.0, 33.6, None, 0.25, 4774, -2.4, 42.9),
            27: (50.0, 42.0, 33.6, None, 0.5, 14326, 5.0, 50.3),
            28: (100.0, 90.0, 36.0, 2, 0.25, 2640, -2.0, 40.6),
            29: (150.0, 141.0, 56.4, 2, 0.25, 4164, None, 42.5),
        }
        for lid, (cbw, sbw, rs, sf, fec, out_b, es_n0, cn0) in dl_long.items():
            spec = LINK_ID_SPECS[lid]
            assert spec.subsystem == SubsystemType.VDE_SAT
            assert spec.direction == "downlink"
            assert spec.burst_slots == 90
            assert spec.channel_bw_khz == cbw
            assert spec.signal_bw_khz == sbw
            assert spec.symbol_rate_ksps == rs
            assert spec.spreading_factor == sf
            assert math.isclose(spec.fec_rate, fec, abs_tol=1e-6)
            assert spec.fec_output_bytes == out_b
            assert spec.es_n0_awgn_db == es_n0
            assert spec.c_n0_i0_threshold_db_hz == cn0

        # Table 11: Downlink 15-slot 32..34
        dl_short = {
            32: (4.2, 8, 0.25, 39, -4.5, 31.6),
            33: (33.6, None, 1.0 / 3.0, 535, -3.6, 41.7),
            34: (33.6, None, 1.0 / 3.0, 1040, -0.6, 44.7),
        }
        for lid, (rs, sf, fec, out_b, es_n0, cn0) in dl_short.items():
            spec = LINK_ID_SPECS[lid]
            assert spec.subsystem == SubsystemType.VDE_SAT
            assert spec.direction == "downlink"
            assert spec.burst_slots == 15
            assert spec.symbol_rate_ksps == rs
            assert spec.spreading_factor == sf
            assert math.isclose(spec.fec_rate, fec, abs_tol=1e-6)
            assert spec.fec_output_bytes == out_b
            assert spec.es_n0_awgn_db == es_n0
            assert spec.c_n0_i0_threshold_db_hz == cn0

    def test_channels_noise_and_antenna_tables(self) -> None:
        # Verify Table 64 erratum resolution for Pair E UL channel 1224
        assert CHANNEL_SPECS[ChannelId.AIS1].center_freq_mhz == 161.9750
        assert CHANNEL_SPECS[ChannelId.AIS2].center_freq_mhz == 162.0250
        assert CHANNEL_SPECS[ChannelId.CH75].center_freq_mhz == 156.7750
        assert CHANNEL_SPECS[ChannelId.CH76].center_freq_mhz == 156.8250
        assert CHANNEL_SPECS[ChannelId.ASM1].center_freq_mhz == 161.9500
        assert CHANNEL_SPECS[ChannelId.ASM2].center_freq_mhz == 162.0000
        assert CHANNEL_SPECS[ChannelId.VDE_TER_LOWER].center_freq_mhz == 157.2375
        assert CHANNEL_SPECS[ChannelId.VDE_TER_UPPER].center_freq_mhz == 161.8375
        assert CHANNEL_SPECS[ChannelId.VDE_SAT_PAIR_A_UL].center_freq_mhz == 157.3125
        assert CHANNEL_SPECS[ChannelId.VDE_SAT_PAIR_A_DL].center_freq_mhz == 161.9125
        assert CHANNEL_SPECS[ChannelId.VDE_SAT_PAIR_E_UL].center_freq_mhz == 157.2125

        # Tables 12 & 60 noise parameters
        assert SHIP_NOISE_TEMP_K == 1058.8
        assert SHIP_N0_DBM_HZ == -168.4
        assert SHIP_N0_PLUS_I0_DBM_HZ == -161.0
        assert SAT_NOISE_TEMP_K == 374.7
        assert SAT_FEED_LOSS_DB == 1.0
        assert SAT_N0_DBW_HZ == -202.9

        # Tables 14 & 56 antenna gain tables
        assert len(SHIP_ANTENNA_GAIN_TABLE_14) == 10
        assert SHIP_ANTENNA_GAIN_TABLE_14[0] == (0.0, 3.0)
        assert SHIP_ANTENNA_GAIN_TABLE_14[-1] == (90.0, -20.0)
        assert len(SAT_ANTENNA_GAIN_TABLE_56) == 10
        assert SAT_ANTENNA_GAIN_TABLE_56[0] == (0.0, 8.0)
        assert SAT_ANTENNA_GAIN_TABLE_56[-1] == (90.0, -5.5)


class TestClockEntitiesAndPlugins:
    """Verify SimClock, entities kinematics, and PluginRegistry contracts."""

    def test_clock_utc_2250_slot_progression(self) -> None:
        clock = SimClock(start_global_slot=0)
        ref0 = clock.now()
        assert ref0 == SlotRef(frame=0, slot=0, global_slot=0)
        assert ref0.time_s == 0.0
        assert clock.is_frame_start

        clock.advance(2249)
        assert clock.now() == SlotRef(frame=0, slot=2249, global_slot=2249)
        assert clock.is_frame_end

        ref_next = clock.tick()
        assert ref_next == SlotRef(frame=1, slot=0, global_slot=2250)
        assert math.isclose(ref_next.time_s, 60.0, abs_tol=1e-9)
        assert clock.is_frame_start

        assert clock.slots_from_seconds(60.0) == 2250
        assert math.isclose(clock.seconds_from_slots(2250), 60.0, abs_tol=1e-9)

        clock.reset(10)
        assert clock.now().global_slot == 10
        assert clock.global_slot == 10
        assert math.isclose(clock.elapsed_s, 10 * SLOT_DURATION_S, rel_tol=1e-12)

        ref_fs = SlotRef.from_frame_slot(2, 100)
        assert ref_fs.global_slot == 4600
        assert math.isclose(ref_fs.time_ms, 4600 * SLOT_DURATION_MS, rel_tol=1e-12)
        assert ref_fs.advance(50).global_slot == 4650

        with pytest.raises(ValueError):
            SlotRef(frame=-1, slot=0, global_slot=0)
        with pytest.raises(ValueError):
            SlotRef(frame=0, slot=2250, global_slot=2250)
        with pytest.raises(ValueError):
            SlotRef(frame=1, slot=0, global_slot=10)
        with pytest.raises(ValueError):
            SlotRef.from_global_slot(-1)
        with pytest.raises(ValueError):
            SimClock(start_global_slot=-1)
        with pytest.raises(ValueError):
            clock.advance(-1)
        with pytest.raises(ValueError):
            clock.reset(-1)

    def test_slot_state_view_and_turning_vessel(self) -> None:
        from vdes_sim.core.types import SlotState, SlotStateView

        view = SlotStateView(
            node_id=1,
            states_by_channel={ChannelId.AIS1: {10: SlotState.ALLOCATED}},
        )
        assert view.get_state(ChannelId.AIS1, 10) == SlotState.ALLOCATED
        assert view.get_state(ChannelId.AIS1, 11) == SlotState.FREE
        assert view.get_state(ChannelId.ASM1, 10) == SlotState.FREE

        vessel = VesselNode(
            node_id=2,
            mmsi=219000002,
            position=GeoPoint(10.0, 20.0),
            sog_knots=10.0,
            cog_deg=90.0,
            heading_deg=90.0,
            rate_of_turn_deg_per_min=30.0,
        )
        vessel.step_kinematics(0.0)
        assert vessel.cog_deg == 90.0
        vessel.step_kinematics(60.0)
        assert math.isclose(vessel.cog_deg, 120.0, abs_tol=1e-6)
        assert math.isclose(vessel.heading_deg, 120.0, abs_tol=1e-6)

        sat = LeoSatellite(
            node_id=2001,
            sat_id=2,
            subsatellite_point=GeoPoint(0.0, 0.0),
        )
        sat.step_orbit(0.0)
        assert sat.subsatellite_point == GeoPoint(0.0, 0.0)

    def test_priority_ordering_and_geopoint_validation(self) -> None:
        assert TxPriority.AIS < TxPriority.ASM < TxPriority.VDE_TER < TxPriority.VDE_SAT
        with pytest.raises(ValueError):
            GeoPoint(lat_deg=91.0, lon_deg=0.0)
        with pytest.raises(ValueError):
            GeoPoint(lat_deg=0.0, lon_deg=181.0)

    def test_vessel_kinematics_and_satellite_orbit(self) -> None:
        vessel = VesselNode(
            node_id=1,
            mmsi=219000001,
            position=GeoPoint(lat_deg=0.0, lon_deg=0.0),
            sog_knots=12.0,
            cog_deg=0.0,  # Due north
            heading_deg=0.0,
            vessel_class=VesselClass.CLASS_A,
            nav_status=NavStatus.UNDER_WAY,
        )
        # At 12 knots for 300 s (5 min), vessel moves 1.0 NM = 1.852 km = 1/60 deg latitude
        vessel.step_kinematics(300.0)
        assert vessel.position.lat_deg > 0.016
        assert vessel.position.lat_deg < 0.017
        assert math.isclose(vessel.position.lon_deg, 0.0, abs_tol=1e-6)

        shore = ShoreStation(
            node_id=1000,
            mmsi=2190000,
            position=GeoPoint(lat_deg=55.0, lon_deg=12.0),
            coverage_radius_nm=25.0,
        )
        assert shore.coverage_radius_nm == 25.0

        sat = LeoSatellite(
            node_id=2000,
            sat_id=1,
            subsatellite_point=GeoPoint(lat_deg=0.0, lon_deg=0.0),
            altitude_km=600.0,
        )
        lat_before = sat.subsatellite_point.lat_deg
        sat.step_orbit(60.0)
        assert sat.subsatellite_point.lat_deg != lat_before

    def test_plugin_registry_and_abcs(self) -> None:
        # Verify all 5 plugin ABCs + ProtocolEngine are abstract
        for cls in (
            ProtocolEngine,
            BaseResourceScheduler,
            BaseAcmPolicy,
            BaseRacBackoffPolicy,
            BasePropagationModel,
            BaseTrafficGenerator,
        ):
            with pytest.raises(TypeError):
                cls()  # type: ignore[abstract]

        class DummyAcm(BaseAcmPolicy):
            def __init__(self, fixed_link_id: int = 17) -> None:
                self.fixed_link_id = fixed_link_id

            def select_link_id(
                self,
                current_link_id: int,
                cqi: int,
                allowed_link_ids: tuple[int, ...],
                all_acked: bool = True,
            ) -> int:
                return self.fixed_link_id

        registry = PluginRegistry()
        registry.register("acm", "dummy_fixed", DummyAcm)
        assert "dummy_fixed" in registry.list_plugins("acm")["acm"]
        policy = registry.create("acm", "dummy_fixed", fixed_link_id=19)
        assert isinstance(policy, BaseAcmPolicy)
        assert policy.select_link_id(17, 100, (17, 18, 19)) == 19

        with pytest.raises(KeyError):
            registry.get("acm", "nonexistent")
        with pytest.raises(ValueError):
            registry.register("acm", "dummy_fixed", DummyAcm)
