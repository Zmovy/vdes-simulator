"""Vectorized PHY co-channel interference, capture effect, and Step/Sigmoid PER mapping."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from vdes_sim.core.constants import (
    AIS_CO_CHANNEL_REJECTION_DB,
    AIS_SENSITIVITY_DBM,
    AIS_SENSITIVITY_PER,
    LINK_ID_SPECS,
)
from vdes_sim.core.types import PerModelType
from vdes_sim.phy.link_budget import sinr_to_cqi


def per_from_metric(
    metric_db: float | np.ndarray,
    threshold_db: float | np.ndarray,
    target_per_at_threshold: float = 0.01,
    model: PerModelType = PerModelType.SIGMOID,
    slope: float = 2.0,
) -> float | np.ndarray:
    """Map SNR / C/(N0+I0) / Rx power / C/I (dB) to Packet Error Rate in [0, 1].

    - STEP model: PER = 0.0 if metric_db >= threshold_db else 1.0.
    - SIGMOID model: PER(x) = 1 / (1 + exp(slope * (x - x_0.5))), where x_0.5 is calibrated
      so that PER(threshold_db) == target_per_at_threshold exactly.
    """
    if not (0.0 < target_per_at_threshold < 1.0):
        raise ValueError("target_per_at_threshold must be strictly in (0, 1)")
    if slope <= 0.0:
        raise ValueError("slope must be > 0")

    is_scalar = np.ndim(metric_db) == 0 and np.ndim(threshold_db) == 0
    x = np.asarray(metric_db, dtype=np.float64)
    th = np.asarray(threshold_db, dtype=np.float64)

    if model == PerModelType.STEP:
        per = np.where(x >= th, 0.0, 1.0)
        return float(per) if is_scalar else per

    if model != PerModelType.SIGMOID:
        raise ValueError(f"Unsupported PER model: {model}")

    # Calibrate midpoint x_0.5 so that PER(th) = target_per_at_threshold
    midpoint = th - math.log((1.0 - target_per_at_threshold) / target_per_at_threshold) / slope
    exponent = np.clip(slope * (x - midpoint), -60.0, 60.0)
    per = 1.0 / (1.0 + np.exp(exponent))
    return float(per) if is_scalar else per


@dataclass(slots=True)
class AisReceptionResult:
    """Vectorized AIS reception evaluation across (n_tx, n_rx) pairs."""

    ci_db: np.ndarray
    per: np.ndarray
    collision: np.ndarray
    captured: np.ndarray
    decoded_ok: np.ndarray


def evaluate_ais_reception(
    rx_powers_dbm: np.ndarray,
    *,
    sensitivity_dbm: float = AIS_SENSITIVITY_DBM,
    capture_ratio_db: float = AIS_CO_CHANNEL_REJECTION_DB,
    per_model: PerModelType = PerModelType.SIGMOID,
    slope: float = 1.5,
    rng: np.random.Generator | None = None,
) -> AisReceptionResult:
    """Evaluate vectorized AIS co-channel capture & sensitivity (ITU-R M.1371-6 Tables 7 & 36).

    Args:
        rx_powers_dbm: Array of shape (n_tx, n_rx) with received powers in dBm.
            Use -np.inf for out-of-range or absent signals.
    """
    rx_dbm = np.asarray(rx_powers_dbm, dtype=np.float64)
    if rx_dbm.ndim == 1:
        rx_dbm = rx_dbm[:, np.newaxis]
    n_tx, n_rx = rx_dbm.shape

    rx_mw = np.where(np.isfinite(rx_dbm), np.power(10.0, rx_dbm / 10.0), 0.0)
    total_mw = np.sum(rx_mw, axis=0, keepdims=True)  # (1, n_rx)
    interference_mw = np.maximum(0.0, total_mw - rx_mw)  # (n_tx, n_rx)

    has_signal = rx_mw > 0.0
    has_interference = interference_mw > 0.0
    collision = has_signal & has_interference

    # C/I in dB (+inf when no co-channel interferers)
    ci_db = np.full((n_tx, n_rx), np.inf, dtype=np.float64)
    mask_ci = has_signal & has_interference
    ci_db[mask_ci] = 10.0 * np.log10(rx_mw[mask_ci] / interference_mw[mask_ci])
    ci_db[~has_signal] = -np.inf

    per_sens = np.asarray(
        per_from_metric(
            rx_dbm,
            sensitivity_dbm,
            target_per_at_threshold=AIS_SENSITIVITY_PER,
            model=per_model,
            slope=slope,
        ),
        dtype=np.float64,
    )
    per_ci = np.where(
        has_interference,
        per_from_metric(
            ci_db,
            capture_ratio_db,
            target_per_at_threshold=AIS_SENSITIVITY_PER,
            model=per_model,
            slope=slope,
        ),
        0.0,
    )
    per_total = np.where(has_signal, 1.0 - (1.0 - per_sens) * (1.0 - per_ci), 1.0)

    if rng is None:
        decoded_ok = per_total < 0.5
    else:
        u = rng.random(size=(n_tx, n_rx))
        decoded_ok = has_signal & (u >= per_total)

    captured = collision & decoded_ok
    return AisReceptionResult(
        ci_db=ci_db,
        per=per_total,
        collision=collision,
        captured=captured,
        decoded_ok=decoded_ok,
    )


@dataclass(slots=True)
class VdesReceptionResult:
    """Vectorized ASM / VDE-TER / VDE-SAT reception evaluation across (n_tx, n_rx) pairs."""

    c_n0_i0_db_hz: np.ndarray
    sinr_db: np.ndarray
    cqi: np.ndarray
    per: np.ndarray
    collision: np.ndarray
    captured: np.ndarray
    decoded_ok: np.ndarray


def evaluate_vdes_reception(
    rx_powers_dbm: np.ndarray,
    noise_density_dbm_hz: float | np.ndarray,
    link_ids: Sequence[int],
    *,
    overlap_matrix: np.ndarray | None = None,
    spreading_codes: Sequence[int | None] | None = None,
    per_model: PerModelType = PerModelType.SIGMOID,
    slope: float = 2.0,
    rng: np.random.Generator | None = None,
) -> VdesReceptionResult:
    """Evaluate vectorized VDES (ASM / VDE-TER / VDE-SAT) co-channel SINR, CQI & PER.

    Args:
        rx_powers_dbm: Shape (n_tx, n_rx) received signal power in dBm (-np.inf if absent).
        noise_density_dbm_hz: Receiver baseline (N0 + I0) in dBm/Hz (scalar or shape (n_rx,)).
        link_ids: Length n_tx sequence of ITU-R M.2092-2 Link IDs.
        overlap_matrix: Optional (n_tx, n_tx) time/frequency overlap weights in [0, 1].
            Defaults to 1.0 off-diagonal, 0.0 diagonal.
        spreading_codes: Optional length n_tx sequence of spreading code IDs (e.g., Gold SS0/SS1).
            Bursts with distinct spreading codes on a spread-spectrum Link ID benefit from 1/SF
            cross-correlation interference suppression.
    """
    rx_dbm = np.asarray(rx_powers_dbm, dtype=np.float64)
    if rx_dbm.ndim == 1:
        rx_dbm = rx_dbm[:, np.newaxis]
    n_tx, n_rx = rx_dbm.shape
    if len(link_ids) != n_tx:
        raise ValueError(f"link_ids length ({len(link_ids)}) must match n_tx ({n_tx})")

    specs = [LINK_ID_SPECS[lid] for lid in link_ids]
    sym_rate_hz = np.array([s.symbol_rate_ksps * 1000.0 for s in specs], dtype=np.float64)[
        :, np.newaxis
    ]
    cn0_thresholds = np.array([s.c_n0_i0_threshold_db_hz for s in specs], dtype=np.float64)[
        :, np.newaxis
    ]

    if overlap_matrix is None:
        w = np.ones((n_tx, n_tx), dtype=np.float64) - np.eye(n_tx, dtype=np.float64)
    else:
        w = np.asarray(overlap_matrix, dtype=np.float64).copy()
        np.fill_diagonal(w, 0.0)

    # Apply spreading suppression factor eta_spread for spread-spectrum waveforms:
    # - Same spreading code: interferer collapses into symbol rate R_s (no processing gain, w unchanged).
    # - Distinct spreading codes (e.g., Gold SS0 vs SS1, M.2092-2 § A5-2.5.2): suppressed by 1/SF.
    # - Spread receiver vs unspread interferer: interferer energy spread across signal BW (1/SF).
    if spreading_codes is not None and len(spreading_codes) != n_tx:
        raise ValueError("spreading_codes length must match n_tx")

    for i in range(n_tx):
        sf_i = specs[i].spreading_factor
        if sf_i is not None and sf_i > 1:
            code_i = spreading_codes[i] if spreading_codes is not None else None
            for k in range(n_tx):
                if i == k:
                    continue
                code_k = spreading_codes[k] if spreading_codes is not None else None
                sf_k = specs[k].spreading_factor
                is_same_code = (
                    sf_k is not None
                    and sf_k > 1
                    and code_i is not None
                    and code_k is not None
                    and code_i == code_k
                )
                if not is_same_code:
                    w[i, k] /= float(sf_i)

    rx_mw = np.where(np.isfinite(rx_dbm), np.power(10.0, rx_dbm / 10.0), 0.0)
    # Interference power matrix (n_tx, n_rx): I_co[i, j] = sum_k w[i, k] * rx_mw[k, j]
    interference_mw = w @ rx_mw

    has_signal = rx_mw > 0.0
    collision = has_signal & (interference_mw > 0.0)

    # Equivalent post-despreading interference PSD (mW/Hz) referenced to symbol rate R_s
    # so that equal-power co-channel (or same-code) collisions yield exact SINR = C/I = 0 dB
    # while distinct-code CDMA collisions gain 10*log10(SF) dB.
    i0_co_mw_hz = interference_mw / sym_rate_hz
    noise_arr = np.asarray(noise_density_dbm_hz, dtype=np.float64)
    if noise_arr.ndim == 0:
        n0_mw_hz = np.full((1, n_rx), 10.0 ** (float(noise_arr) / 10.0), dtype=np.float64)
    else:
        n0_mw_hz = np.power(10.0, noise_arr.reshape(1, n_rx) / 10.0)

    eff_n0_i0_mw_hz = n0_mw_hz + i0_co_mw_hz
    c_n0_i0_db_hz = np.full((n_tx, n_rx), -np.inf, dtype=np.float64)
    c_n0_i0_db_hz[has_signal] = 10.0 * np.log10(rx_mw[has_signal] / eff_n0_i0_mw_hz[has_signal])

    # SINR = C/(N0+I0) - 10*log10(Rs) (M.2092-2 § A2-1.2.8)
    sinr_db = c_n0_i0_db_hz - 10.0 * np.log10(sym_rate_hz)
    cqi = sinr_to_cqi(np.where(has_signal, sinr_db, -10.0))

    # Standard 1% PER anchor at C/(N0+I0) threshold (M.2092-2 Tables 7, 8, 9, 10, 11, 34)
    per = np.where(
        has_signal,
        per_from_metric(
            c_n0_i0_db_hz,
            cn0_thresholds,
            target_per_at_threshold=0.01,
            model=per_model,
            slope=slope,
        ),
        1.0,
    )

    if rng is None:
        decoded_ok = has_signal & (per < 0.5)
    else:
        u = rng.random(size=(n_tx, n_rx))
        decoded_ok = has_signal & (u >= per)

    captured = collision & decoded_ok
    return VdesReceptionResult(
        c_n0_i0_db_hz=c_n0_i0_db_hz,
        sinr_db=sinr_db,
        cqi=cqi,
        per=per,
        collision=collision,
        captured=captured,
        decoded_ok=decoded_ok,
    )
