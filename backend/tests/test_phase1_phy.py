"""Phase 1 Red/Green TDD tests: LEO geometry, antenna/PFD mask, Table 59/61 link budget & PER/capture."""

from __future__ import annotations

import math
import numpy as np
import pytest

from vdes_sim.core.types import GeoPoint, PerModelType
from vdes_sim.phy.antenna_pfd import (
    clamp_sat_eirp_to_pfd,
    max_sat_eirp_dbw,
    pfd_mask_dbw_m2_4khz,
    sat_antenna_gain_dbi,
    ship_antenna_gain_dbi,
)
from vdes_sim.phy.geometry import (
    haversine_distance_km,
    haversine_distance_matrix_km,
    haversine_distance_nm,
    leo_elevation_and_slant_range,
    leo_max_doppler_hz,
    leo_slant_range_km,
    propagation_delay_ms,
    radio_horizon_km,
)
from vdes_sim.phy.link_budget import (
    c_n0_i0_to_sinr,
    compute_sat_downlink_budget,
    compute_sat_uplink_budget,
    cqi_to_sinr_db,
    fspl_db,
    sinr_to_c_n0_i0,
    sinr_to_cqi,
    terrestrial_path_loss_db,
)
from vdes_sim.phy.medium import (
    evaluate_ais_reception,
    evaluate_vdes_reception,
    per_from_metric,
)


class TestLeoGeometryAndPfd:
    """Verify 600 km LEO geometry, M.2092-2 Tables 14, 56, 57, 58 and § A1-2.1 PFD mask."""

    def test_leo_geometry_and_pfd(self) -> None:
        # M.2092-2 Table 57: elevation -> (pfd_mask, range_km, max_eirp_4k, max_eirp_50k, max_eirp_100k, max_eirp_150k)
        table_57 = [
            (0.0, -149.0, 2829.0, -9.0, 2.0, 5.0, 6.8),
            (10.0, -147.4, 1932.0, -10.7, 0.3, 3.3, 5.1),
            (20.0, -145.8, 1392.0, -11.9, -1.0, 2.0, 3.8),
            (30.0, -144.2, 1075.0, -12.6, -1.6, 1.4, 3.2),
            (40.0, -142.6, 882.0, -12.7, -1.7, 1.3, 3.0),
            (50.0, -139.4, 761.0, -10.7, 0.2, 3.2, 5.0),
            (60.0, -134.0, 683.0, -6.3, 4.7, 7.7, 9.4),
            (70.0, -133.0, 635.0, -6.0, 5.0, 8.0, 9.8),
            (80.0, -132.0, 608.0, -5.3, 5.6, 8.7, 10.4),
            (90.0, -131.0, 600.0, -4.4, 6.5, 9.5, 11.3),
        ]
        for elev, pfd_ref, rng_ref, eirp_4k, eirp_50k, eirp_100k, eirp_150k in table_57:
            assert math.isclose(leo_slant_range_km(elev, 600.0), rng_ref, abs_tol=1.5)
            assert math.isclose(pfd_mask_dbw_m2_4khz(elev), pfd_ref, abs_tol=0.1)
            assert math.isclose(max_sat_eirp_dbw(elev, 4.0), eirp_4k, abs_tol=0.2)
            assert math.isclose(max_sat_eirp_dbw(elev, 50.0), eirp_50k, abs_tol=0.2)
            assert math.isclose(max_sat_eirp_dbw(elev, 100.0), eirp_100k, abs_tol=0.2)
            assert math.isclose(max_sat_eirp_dbw(elev, 150.0), eirp_150k, abs_tol=0.2)

        # Propagation delay range: 2 ms at 600 km (90 deg) to ~9.44 ms at 2829 km (0 deg), 10 ms at 3000 km
        assert math.isclose(propagation_delay_ms(600.0), 2.001, abs_tol=0.05)
        assert math.isclose(propagation_delay_ms(3000.0), 10.007, abs_tol=0.05)
        assert 9.3 < propagation_delay_ms(leo_slant_range_km(0.0, 600.0)) < 9.6

        # Doppler shift <= 4 kHz at VHF (M.2092-2 § A5-2.1.2)
        doppler_horizon = leo_max_doppler_hz(161.9125, 0.0)
        assert 3500.0 <= doppler_horizon <= 4100.0
        assert math.isclose(leo_max_doppler_hz(161.9125, 90.0), 0.0, abs_tol=1e-6)

        # Table 58 PFD margin with -9.4 dBW transmit RF power in 50 kHz
        clamped, margin_30 = clamp_sat_eirp_to_pfd(-9.4 + sat_antenna_gain_dbi(30.0), 30.0, 50.0)
        assert math.isclose(clamped, -1.6, abs_tol=0.1)
        assert math.isclose(margin_30, 0.0, abs_tol=0.15)
        # Over-power satellite gets clamped down to PFD mask
        clamped_hi, margin_hi = clamp_sat_eirp_to_pfd(10.0, 30.0, 50.0)
        assert math.isclose(clamped_hi, max_sat_eirp_dbw(30.0, 50.0), abs_tol=1e-6)
        assert margin_hi < 0.0

    def test_antenna_gain_interpolation_and_spherical_geometry(self) -> None:
        # Linear interpolation midpoints
        assert math.isclose(ship_antenna_gain_dbi(15.0), 2.75, abs_tol=1e-6)
        assert math.isclose(ship_antenna_gain_dbi(85.0), -15.0, abs_tol=1e-6)
        assert math.isclose(sat_antenna_gain_dbi(25.0), 7.9, abs_tol=1e-6)
        assert math.isclose(sat_antenna_gain_dbi(85.0), -3.85, abs_tol=1e-6)

        # Sub-satellite point directly overhead -> 90 deg elevation, 600 km slant range, 0 deg nadir
        sub = GeoPoint(lat_deg=10.0, lon_deg=20.0)
        elev, rng, nadir = leo_elevation_and_slant_range(sub, sub, altitude_km=600.0)
        assert math.isclose(elev, 90.0, abs_tol=1e-6)
        assert math.isclose(rng, 600.0, abs_tol=1e-6)
        assert math.isclose(nadir, 0.0, abs_tol=1e-6)

        # Haversine distance: 1 degree latitude ~= 60 NM = 111.19 km
        p1 = GeoPoint(0.0, 0.0)
        p2 = GeoPoint(1.0, 0.0)
        assert math.isclose(haversine_distance_km(p1, p2), 111.195, abs_tol=0.2)
        assert math.isclose(haversine_distance_nm(p1, p2), 60.04, abs_tol=0.2)

        # Vectorized distance matrix matches scalar
        mat = haversine_distance_matrix_km(
            np.array([0.0, 1.0]), np.array([0.0, 0.0]), np.array([1.0, 0.0]), np.array([0.0, 0.0])
        )
        assert mat.shape == (2, 2)
        assert math.isclose(float(mat[0, 0]), haversine_distance_km(p1, p2), abs_tol=1e-6)
        assert math.isclose(float(mat[0, 1]), 0.0, abs_tol=1e-9)

        # Radio horizon: ship 15 m + shore 50 m -> ~45 km (~24.3 NM)
        rlos = radio_horizon_km(15.0, 50.0)
        assert 43.0 < rlos < 47.0
        with pytest.raises(ValueError):
            radio_horizon_km(-1.0, 10.0)

        # Off-nadir satellite elevation & nadir angle check (M.2092-2 Table 56: ~30 deg -> nadir ~52.3 deg)
        # Surface distance for 30 deg elevation at 600 km is ~874 km (~7.86 deg arc)
        vessel_off = GeoPoint(lat_deg=7.86, lon_deg=0.0)
        sat_nadir = GeoPoint(lat_deg=0.0, lon_deg=0.0)
        elev_off, rng_off, nadir_off = leo_elevation_and_slant_range(vessel_off, sat_nadir, 600.0)
        assert 29.0 < elev_off < 31.0
        assert 1050.0 < rng_off < 1100.0
        assert 51.5 < nadir_off < 53.5

        # Vectorized NumPy paths for geometry and antenna/PFD functions
        elevs = np.array([0.0, 30.0, 60.0, 90.0])
        slants = leo_slant_range_km(elevs, 600.0)
        delays = propagation_delay_ms(slants)
        ship_g = ship_antenna_gain_dbi(elevs)
        sat_g = sat_antenna_gain_dbi(elevs)
        pfd_v = pfd_mask_dbw_m2_4khz(elevs)
        max_e = max_sat_eirp_dbw(elevs, 50.0)
        assert slants.shape == (4,)
        assert delays.shape == (4,)
        assert ship_g.shape == (4,)
        assert sat_g.shape == (4,)
        assert pfd_v.shape == (4,)
        assert max_e.shape == (4,)
        with pytest.raises(ValueError):
            max_sat_eirp_dbw(30.0, bandwidth_khz=0.0)


class TestLinkBudgetTables59And61:
    """Verify VDE-SAT downlink (Table 59) & uplink (Table 61) link budgets and CQI conversion."""

    def test_link_budget_matches_tables_59_61(self) -> None:
        # M.2092-2 Table 59: elev -> (eirp_dbw, range_km, path_loss_db, rx_dbm, c_n0, c_n0_i0)
        table_59 = [
            (0.0, -2.2, 2829.0, 145.7, -117.8, 50.5, 43.2),
            (10.0, -2.2, 1932.0, 142.4, -114.5, 53.8, 46.5),
            (20.0, -2.2, 1392.0, 139.5, -112.2, 56.2, 48.8),
            (30.0, -2.4, 1075.0, 137.3, -111.6, 56.7, 49.4),
            (40.0, -3.3, 882.0, 135.5, -111.8, 56.5, 49.2),
            (50.0, -4.7, 761.0, 134.3, -113.4, 54.9, 47.6),
            (60.0, -6.6, 683.0, 133.3, -115.9, 52.5, 45.1),
            (70.0, -9.5, 635.0, 132.7, -119.1, 49.2, 41.8),
            (80.0, -12.4, 608.0, 132.3, -127.7, 40.7, 33.3),
            (90.0, -15.7, 600.0, 132.2, -140.9, 27.5, 20.1),
        ]
        for elev, eirp_ref, rng_ref, pl_ref, rx_ref, cn0_ref, cn0i0_ref in table_59:
            res = compute_sat_downlink_budget(elevation_deg=elev)
            assert math.isclose(res.sat_eirp_dbw, eirp_ref, abs_tol=0.2)
            assert math.isclose(res.slant_range_km, rng_ref, abs_tol=1.5)
            assert math.isclose(res.path_loss_db, pl_ref, abs_tol=0.2)
            assert math.isclose(res.rx_power_dbm, rx_ref, abs_tol=0.3)
            assert math.isclose(res.c_n0_db_hz, cn0_ref, abs_tol=0.3)
            assert math.isclose(res.c_n0_i0_db_hz, cn0i0_ref, abs_tol=0.3)

        # M.2092-2 Table 61: elev -> (ship_eirp_dbw, path_loss_db, rx_lna_dbw, c_n0)
        table_61 = [
            (0.0, 10.8, 145.7, -130.9, 72.0),
            (10.0, 10.8, 142.4, -127.6, 75.3),
            (20.0, 10.3, 139.5, -125.2, 77.6),
            (30.0, 8.8, 137.3, -124.7, 78.2),
            (40.0, 7.8, 135.5, -124.9, 78.0),
            (50.0, 6.3, 134.3, -126.5, 76.4),
            (60.0, 4.8, 133.3, -128.9, 73.9),
            (70.0, 3.8, 132.7, -132.2, 70.7),
            (80.0, -2.2, 132.3, -140.7, 62.1),
            (90.0, -12.2, 132.2, -153.9, 48.9),
        ]
        for elev, ship_eirp_ref, pl_ref, rx_dbw_ref, cn0_ref in table_61:
            res = compute_sat_uplink_budget(elevation_deg=elev, ship_tx_power_w=6.0)
            assert math.isclose(res.ship_eirp_dbw, ship_eirp_ref, abs_tol=0.2)
            assert math.isclose(res.path_loss_db, pl_ref, abs_tol=0.2)
            assert math.isclose(res.rx_power_dbw, rx_dbw_ref, abs_tol=0.3)
            assert math.isclose(res.c_n0_db_hz, cn0_ref, abs_tol=0.3)

    def test_cqi_conversion_and_terrestrial_propagation(self) -> None:
        # M.2092-2 § A2-1.2.8: CQI = clip(round(40 + 4 * SINR), 0, 255)
        assert sinr_to_cqi(-10.0) == 0
        assert sinr_to_cqi(-15.0) == 0
        assert sinr_to_cqi(0.0) == 40
        assert sinr_to_cqi(10.0) == 80
        assert sinr_to_cqi(53.75) == 255
        assert sinr_to_cqi(70.0) == 255
        assert math.isclose(cqi_to_sinr_db(40), 0.0, abs_tol=1e-9)
        assert math.isclose(cqi_to_sinr_db(255), 53.75, abs_tol=1e-9)

        # SINR <-> C/(N0+I0) check against Table 8 Link ID 17: Es/N0 = 1.0 dB, Rs = 76.8 ksps -> 49.85 ~= 49.9
        cn0 = sinr_to_c_n0_i0(1.0, 76.8)
        assert math.isclose(cn0, 49.853, abs_tol=0.05)
        assert math.isclose(c_n0_i0_to_sinr(cn0, 76.8), 1.0, abs_tol=1e-6)

        # Terrestrial path loss monotonically increases with distance and exceeds FSPL beyond radio horizon
        pl_1km = terrestrial_path_loss_db(1.0, 161.975, h_tx_m=15.0, h_rx_m=50.0)
        pl_20km = terrestrial_path_loss_db(20.0, 161.975, h_tx_m=15.0, h_rx_m=50.0)
        pl_80km = terrestrial_path_loss_db(80.0, 161.975, h_tx_m=15.0, h_rx_m=50.0)
        assert pl_1km < pl_20km < pl_80km
        assert pl_80km > fspl_db(80.0, 161.975) + 10.0
        assert math.isclose(
            terrestrial_path_loss_db(10.0, 161.975, model="fspl"),
            fspl_db(10.0, 161.975),
            abs_tol=1e-9,
        )
        with pytest.raises(ValueError):
            terrestrial_path_loss_db(10.0, 161.975, model="unknown")

        # Registered propagation plugins & terrestrial Rx power helper + external I0 uplink
        from vdes_sim.phy.link_budget import compute_terrestrial_rx_power_dbm
        from vdes_sim.plugins.base import DEFAULT_PLUGIN_REGISTRY

        prop_ter = DEFAULT_PLUGIN_REGISTRY.create("propagation", "maritime_two_ray")
        prop_leo = DEFAULT_PLUGIN_REGISTRY.create("propagation", "free_space_leo")
        assert math.isclose(prop_ter.path_loss_db(20.0, 161.975, h_tx_m=15.0, h_rx_m=50.0), pl_20km)
        assert math.isclose(prop_leo.path_loss_db(600.0, 161.9125), fspl_db(600.0, 161.9125) + 3.0)
        assert compute_terrestrial_rx_power_dbm(12.5, 20.0, 161.975, h_tx_m=15.0, h_rx_m=50.0) > -100.0

        ul_ext = compute_sat_uplink_budget(30.0, ship_tx_power_w=6.0, external_i0_dbw_hz=-202.9)
        assert math.isclose(ul_ext.c_n0_db_hz - ul_ext.c_n0_i0_db_hz, 3.0, abs_tol=0.1)

        # Vectorized CQI conversion
        cqi_arr = sinr_to_cqi(np.array([-10.0, 0.0, 10.0]))
        assert np.array_equal(cqi_arr, np.array([0, 40, 80]))
        assert np.allclose(cqi_to_sinr_db(cqi_arr), np.array([-10.0, 0.0, 10.0]))


class TestCaptureEffectAndPer:
    """Verify AIS 10 dB co-channel capture, Step & Sigmoid PER calibration, and VDES vectorization."""

    def test_capture_effect_and_per(self) -> None:
        # Sigmoid PER calibrated strictly at threshold point
        assert math.isclose(
            float(per_from_metric(10.0, 10.0, target_per_at_threshold=0.01, model=PerModelType.SIGMOID)),
            0.01,
            abs_tol=1e-6,
        )
        assert math.isclose(
            float(per_from_metric(-107.0, -107.0, target_per_at_threshold=0.20, model=PerModelType.SIGMOID)),
            0.20,
            abs_tol=1e-6,
        )
        # Monotonic decrease as metric increases
        p_low = float(per_from_metric(5.0, 10.0, 0.01, PerModelType.SIGMOID))
        p_mid = float(per_from_metric(10.0, 10.0, 0.01, PerModelType.SIGMOID))
        p_hi = float(per_from_metric(15.0, 10.0, 0.01, PerModelType.SIGMOID))
        assert p_low > p_mid > p_hi

        # Step PER monotonicity
        assert float(per_from_metric(9.99, 10.0, 0.01, PerModelType.STEP)) == 1.0
        assert float(per_from_metric(10.0, 10.0, 0.01, PerModelType.STEP)) == 0.0

        # AIS 10 dB capture effect in Step mode: 2 concurrent transmitters at 1 receiver
        # Strong signal -80 dBm, weak signal -91 dBm -> C/I = +11 dB >= 10 dB => strong captured!
        rx_mat = np.array([[-80.0], [-91.0]])
        res_cap = evaluate_ais_reception(rx_mat, per_model=PerModelType.STEP, rng=np.random.default_rng(42))
        assert bool(res_cap.decoded_ok[0, 0]) is True
        assert bool(res_cap.captured[0, 0]) is True
        assert bool(res_cap.decoded_ok[1, 0]) is False

        # Strong -80 dBm, weak -89 dBm -> C/I = +9 dB < 10 dB => collision kills both!
        rx_mat_col = np.array([[-80.0], [-89.0]])
        res_col = evaluate_ais_reception(rx_mat_col, per_model=PerModelType.STEP, rng=np.random.default_rng(42))
        assert bool(res_col.decoded_ok[0, 0]) is False
        assert bool(res_col.decoded_ok[1, 0]) is False

        # AIS sensitivity boundary at -107 dBm in Sigmoid mode -> ~20% PER
        rx_sens = np.array([[-107.0]])
        res_sens = evaluate_ais_reception(rx_sens, per_model=PerModelType.SIGMOID, rng=np.random.default_rng(7))
        assert math.isclose(float(res_sens.per[0, 0]), 0.20, abs_tol=1e-4)

        # VDES vectorized reception: Link ID 17 (C/(N0+I0) threshold = 49.9 dB-Hz)
        # With noise_density = -161.0 dBm/Hz, rx = -111.1 dBm => C/(N0+I0) = 49.9 dB-Hz => 1% PER
        vdes_res = evaluate_vdes_reception(
            rx_powers_dbm=np.array([[-111.1]]),
            noise_density_dbm_hz=-161.0,
            link_ids=[17],
            per_model=PerModelType.SIGMOID,
            rng=np.random.default_rng(123),
        )
        assert math.isclose(float(vdes_res.c_n0_i0_db_hz[0, 0]), 49.9, abs_tol=0.05)
        assert math.isclose(float(vdes_res.per[0, 0]), 0.01, abs_tol=1e-4)

        # Link ID 29 (Es/N0 = N/A in Table 10, uses C/(N0+I0) = 42.5 dB-Hz) works seamlessly
        vdes_29 = evaluate_vdes_reception(
            rx_powers_dbm=np.array([[-118.5]]),
            noise_density_dbm_hz=-161.0,
            link_ids=[29],
            per_model=PerModelType.SIGMOID,
            rng=np.random.default_rng(123),
        )
        assert math.isclose(float(vdes_29.c_n0_i0_db_hz[0, 0]), 42.5, abs_tol=0.05)
        assert math.isclose(float(vdes_29.per[0, 0]), 0.01, abs_tol=1e-4)

        # Spread spectrum different Gold codes (Link ID 32, SF=8) suppress co-channel interference
        rx_two = np.array([[-118.0], [-118.0]])
        res_same_code = evaluate_vdes_reception(
            rx_powers_dbm=rx_two,
            noise_density_dbm_hz=-161.0,
            link_ids=[32, 32],
            spreading_codes=[0, 0],
            per_model=PerModelType.SIGMOID,
            rng=np.random.default_rng(99),
        )
        res_diff_code = evaluate_vdes_reception(
            rx_powers_dbm=rx_two,
            noise_density_dbm_hz=-161.0,
            link_ids=[32, 32],
            spreading_codes=[0, 1],
            per_model=PerModelType.SIGMOID,
            rng=np.random.default_rng(99),
        )
        assert float(res_diff_code.c_n0_i0_db_hz[0, 0]) > float(res_same_code.c_n0_i0_db_hz[0, 0]) + 5.0

        # Deterministic reproducibility with explicit seed + 1D inputs + per-receiver noise array + partial overlap
        res_a = evaluate_vdes_reception(
            rx_powers_dbm=np.array([[-110.0, -112.0], [-115.0, -108.0]]),
            noise_density_dbm_hz=np.array([-161.0, -168.4]),
            link_ids=[17, 17],
            overlap_matrix=np.array([[0.0, 0.5], [0.5, 0.0]]),
            per_model=PerModelType.SIGMOID,
            rng=np.random.default_rng(2026),
        )
        res_b = evaluate_vdes_reception(
            rx_powers_dbm=np.array([[-110.0, -112.0], [-115.0, -108.0]]),
            noise_density_dbm_hz=np.array([-161.0, -168.4]),
            link_ids=[17, 17],
            overlap_matrix=np.array([[0.0, 0.5], [0.5, 0.0]]),
            per_model=PerModelType.SIGMOID,
            rng=np.random.default_rng(2026),
        )
        assert np.array_equal(res_a.decoded_ok, res_b.decoded_ok)
        assert np.allclose(res_a.per, res_b.per)

        # Deterministic mode (rng=None) & 1D rx vector
        ais_1d = evaluate_ais_reception(np.array([-80.0, -95.0]), per_model=PerModelType.STEP)
        assert bool(ais_1d.decoded_ok[0, 0]) is True
        vdes_1d = evaluate_vdes_reception(np.array([-100.0]), -161.0, [17], per_model=PerModelType.STEP)
        assert bool(vdes_1d.decoded_ok[0, 0]) is True

        # Input validation guards
        with pytest.raises(ValueError):
            per_from_metric(0.0, 0.0, target_per_at_threshold=1.0)
        with pytest.raises(ValueError):
            per_from_metric(0.0, 0.0, slope=0.0)
        with pytest.raises(ValueError):
            evaluate_vdes_reception(np.array([[-100.0]]), -161.0, [17, 18])
        with pytest.raises(ValueError):
            evaluate_vdes_reception(np.array([[-100.0]]), -161.0, [17], spreading_codes=[0, 1])
