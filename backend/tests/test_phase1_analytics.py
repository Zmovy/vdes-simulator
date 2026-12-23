"""Phase 1 Red/Green TDD tests: Analytical theoretical capacity upper bounds."""

from __future__ import annotations

import math

from vdes_sim.analytics.bounds import (
    compute_ais_bounds,
    compute_all_subsystem_bounds,
    compute_asm_bounds,
    compute_vde_sat_bounds,
    compute_vde_ter_bounds,
    ideal_scheduled_throughput_bps,
    slotted_aloha_max_rate,
)


class TestAnalyticalBounds:
    """Verify closed-form theoretical capacity bounds against SPEC.md § 4."""

    def test_generic_formulas(self) -> None:
        # 1750 slots/min * 684 B * 8 / 60 s = 159_600 bps
        assert math.isclose(ideal_scheduled_throughput_bps(1750, 684, 1), 159_600.0, rel_tol=1e-9)
        assert math.isclose(slotted_aloha_max_rate(300.0), 300.0 / math.e, rel_tol=1e-9)

    def test_ais_theoretical_bounds(self) -> None:
        b10 = compute_ais_bounds(reporting_interval_s=10.0, num_channels=2, sla_load_fraction=0.50)
        assert math.isclose(b10.ideal_throughput_kbps, 12.6, abs_tol=1e-6)
        assert b10.max_vessels_no_reuse == 750
        assert b10.sla_max_vessels == 375
        assert b10.ratdma_per_vessel_slot_cap == 20

        b2 = compute_ais_bounds(reporting_interval_s=2.0, num_channels=2, sla_load_fraction=0.50)
        assert b2.max_vessels_no_reuse == 150
        assert b2.sla_max_vessels == 75

    def test_asm_theoretical_bounds(self) -> None:
        # Link ID 7 (3-slot, FEC 3/4, 968-bit broadcast payload): (4500/3) * 968 / 60 = 24.2 kbps
        b7 = compute_asm_bounds(link_id=7, num_channels=2, channel_load=0.05)
        assert math.isclose(b7.ideal_throughput_kbps, 24.2, abs_tol=1e-6)
        assert math.isclose(b7.aloha_throughput_kbps, 24.2 / math.e, abs_tol=1e-3)
        assert b7.quiet_time_multiplier == 1

        # Link ID 3 (3-slot, no FEC, 1320-bit broadcast payload): (4500/3) * 1320 / 60 = 33.0 kbps
        b3 = compute_asm_bounds(link_id=3, num_channels=2, channel_load=0.35)
        assert math.isclose(b3.ideal_throughput_kbps, 33.0, abs_tol=1e-6)
        assert b3.quiet_time_multiplier == 3
        assert b3.single_vessel_max_kbps < b7.single_vessel_max_kbps

        # Medium load 10%-30% -> 2x quiet multiplier
        b6_mid = compute_asm_bounds(link_id=6, num_channels=2, channel_load=0.20)
        assert b6_mid.quiet_time_multiplier == 2

    def test_vde_ter_theoretical_bounds(self) -> None:
        # 100 kHz Link IDs 17 / 18 / 19 -> 50.4 / 113.4 / 159.6 kbps unidirectional
        b17 = compute_vde_ter_bounds(link_id=17, duplex=True, enable_idle_lc_borrowing=False)
        b18 = compute_vde_ter_bounds(link_id=18, duplex=True, enable_idle_lc_borrowing=False)
        b19 = compute_vde_ter_bounds(link_id=19, duplex=True, enable_idle_lc_borrowing=False)

        assert b17.dc_slots_per_min == 1750
        assert math.isclose(b17.unidirectional_throughput_kbps, 50.4, abs_tol=1e-6)
        assert math.isclose(b18.unidirectional_throughput_kbps, 113.4, abs_tol=1e-6)
        assert math.isclose(b19.unidirectional_throughput_kbps, 159.6, abs_tol=1e-6)
        assert math.isclose(b19.total_throughput_kbps, 319.2, abs_tol=1e-6)

        # Simplex shares single leg -> total equals unidirectional
        b19_simplex = compute_vde_ter_bounds(link_id=19, duplex=False)
        assert math.isclose(b19_simplex.total_throughput_kbps, 159.6, abs_tol=1e-6)

        # RAC ALOHA limits: default 300/e ~= 110.36 msgs/min; with idle LC borrowing 2050/e ~= 754.15 msgs/min
        assert math.isclose(b19.rac_aloha_msgs_per_min, 300.0 / math.e, abs_tol=0.05)
        b19_borrow = compute_vde_ter_bounds(link_id=19, duplex=True, enable_idle_lc_borrowing=True)
        assert math.isclose(b19_borrow.rac_aloha_msgs_per_min, (300.0 + 1750.0) / math.e, abs_tol=0.05)

    def test_vde_sat_theoretical_bounds(self) -> None:
        # Uplink Link IDs 21..24
        expected_ul = {21: 12.264, 22: 20.776, 23: 30.744, 24: 51.968}
        for ul_lid, ul_kbps in expected_ul.items():
            b = compute_vde_sat_bounds(ul_link_id=ul_lid, dl_long_link_id=27, dl_short_link_id=34)
            assert math.isclose(b.uplink_throughput_kbps, ul_kbps, abs_tol=0.02)

        # Downlink 26+34 (~9.24 kbps), 27+34 (~24.52 kbps), 29 alone (~6.63 kbps)
        b_dl26 = compute_vde_sat_bounds(ul_link_id=22, dl_long_link_id=26, dl_short_link_id=34)
        assert math.isclose(b_dl26.downlink_throughput_kbps, 9.2416, abs_tol=0.02)

        b_dl27 = compute_vde_sat_bounds(ul_link_id=24, dl_long_link_id=27, dl_short_link_id=34)
        assert math.isclose(b_dl27.downlink_throughput_kbps, 24.5248, abs_tol=0.02)

        b_dl29 = compute_vde_sat_bounds(ul_link_id=22, dl_long_link_id=29, dl_short_link_id=None)
        assert math.isclose(b_dl29.downlink_throughput_kbps, 6.632, abs_tol=0.02)

        # RAC ALOHA: half-duplex default Link ID 20 -> 105/e ~= 38.63 msgs/min
        assert math.isclose(b_dl27.rac_aloha_msgs_per_min, 105.0 / math.e, abs_tol=0.05)

        # RAC ALOHA with Link ID 21 (#37/#38 1-slot): 537/e ~= 197.55 msgs/min
        b_var_rac = compute_vde_sat_bounds(
            ul_link_id=24, dl_long_link_id=27, dl_short_link_id=34, half_duplex=True, rac_link_id=21
        )
        assert math.isclose(b_var_rac.rac_aloha_msgs_per_min, 537.0 / math.e, abs_tol=0.05)

        # Full duplex adds 1 slot per subframe (180 vs 179 -> 36*3 = 108 opportunities/min for Link ID 20)
        b_fd = compute_vde_sat_bounds(ul_link_id=24, dl_long_link_id=27, dl_short_link_id=34, half_duplex=False)
        assert math.isclose(b_fd.rac_aloha_msgs_per_min, 108.0 / math.e, abs_tol=0.05)

    def test_all_subsystem_bounds_summary(self) -> None:
        summary = compute_all_subsystem_bounds()
        assert summary.ais.ideal_throughput_kbps == 12.6
        assert summary.asm.ideal_throughput_kbps > 0
        assert summary.vde_ter.unidirectional_throughput_kbps > 0
        assert summary.vde_sat.uplink_throughput_kbps > 0

    def test_invalid_bound_inputs_raise(self) -> None:
        import pytest

        with pytest.raises(ValueError):
            ideal_scheduled_throughput_bps(100, 10, 0)
        with pytest.raises(ValueError):
            compute_ais_bounds(reporting_interval_s=0.0)
        with pytest.raises(ValueError):
            compute_asm_bounds(link_id=99)
        with pytest.raises(ValueError):
            compute_vde_ter_bounds(link_id=99)
        with pytest.raises(ValueError):
            compute_vde_sat_bounds(ul_link_id=20)
        with pytest.raises(ValueError):
            compute_vde_sat_bounds(dl_long_link_id=99)
        with pytest.raises(ValueError):
            compute_vde_sat_bounds(dl_short_link_id=99)
        with pytest.raises(ValueError):
            compute_vde_sat_bounds(rac_link_id=99)
