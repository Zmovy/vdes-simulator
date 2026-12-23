import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  CapacityDualTrackChart,
  buildCapacityDualTrackOption,
} from "./CapacityDualTrackChart";
import { buildEfficiencyLossOption } from "./EfficiencyLossChart";
import { buildLatencyCdfOption } from "./LatencyCdfChart";
import {
  DiagnosticsCharts,
  buildVdeSatElevationOption,
  buildVdeTerAcmOption,
} from "./DiagnosticsCharts";
import type { ProtocolDiagnostics, SweepResult } from "../api/types";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  })),
}));

const MOCK_SWEEP_RESULT: SweepResult = {
  scenario_id: "port_dense",
  scenario_name: "繁忙港口/海峡近岸高密区",
  parameter_path: "topology.num_vessels",
  seeds: [42, 43],
  total_runs: 6,
  points: [
    {
      parameter_value: 50,
      throughput_kbps: { mean: 112.4, std: 3.1, ci_low: 108.1, ci_high: 116.7, n: 2 },
      pdr: { mean: 0.982, std: 0.005, ci_low: 0.975, ci_high: 0.989, n: 2 },
      latency_avg_s: { mean: 1.4, std: 0.1, ci_low: 1.2, ci_high: 1.6, n: 2 },
      latency_p95_s: { mean: 3.8, std: 0.2, ci_low: 3.4, ci_high: 4.2, n: 2 },
      ais_channel_load: { mean: 0.18, std: 0.01, ci_low: 0.17, ci_high: 0.19, n: 2 },
      efficiency_ratio: 0.315,
      preempted_count_mean: 4,
      self_interference_blocked_mean: 12,
      sla_passed: true,
      failed_constraints: [],
    },
    {
      parameter_value: 150,
      throughput_kbps: { mean: 198.5, std: 6.2, ci_low: 190.0, ci_high: 207.0, n: 2 },
      pdr: { mean: 0.955, std: 0.008, ci_low: 0.944, ci_high: 0.966, n: 2 },
      latency_avg_s: { mean: 2.9, std: 0.2, ci_low: 2.6, ci_high: 3.2, n: 2 },
      latency_p95_s: { mean: 7.4, std: 0.4, ci_low: 6.8, ci_high: 8.0, n: 2 },
      ais_channel_load: { mean: 0.41, std: 0.02, ci_low: 0.38, ci_high: 0.44, n: 2 },
      efficiency_ratio: 0.557,
      preempted_count_mean: 22,
      self_interference_blocked_mean: 45,
      sla_passed: true,
      failed_constraints: [],
    },
    {
      parameter_value: 250,
      throughput_kbps: { mean: 221.0, std: 9.0, ci_low: 209.0, ci_high: 233.0, n: 2 },
      pdr: { mean: 0.89, std: 0.012, ci_low: 0.87, ci_high: 0.91, n: 2 },
      latency_avg_s: { mean: 6.2, std: 0.5, ci_low: 5.5, ci_high: 6.9, n: 2 },
      latency_p95_s: { mean: 14.5, std: 0.9, ci_low: 13.1, ci_high: 15.9, n: 2 },
      ais_channel_load: { mean: 0.62, std: 0.03, ci_low: 0.58, ci_high: 0.66, n: 2 },
      efficiency_ratio: 0.621,
      preempted_count_mean: 88,
      self_interference_blocked_mean: 120,
      sla_passed: false,
      failed_constraints: ["pdr", "ais_channel_load"],
    },
  ],
  sla: {
    min_pdr: 0.95,
    max_avg_latency_s: 5.0,
    max_p95_latency_s: 10.0,
    max_ais_channel_load: 0.5,
  },
  sla_knee: {
    capacity_knee_value: 157.69,
    bottleneck_metric: "pdr",
    max_passing_point: 150,
    first_failing_point: 250,
    interpolated: true,
    efficiency_ratio_at_knee: 0.562,
  },
  theoretical_bounds: {
    ais: {
      num_channels: 2,
      total_slots_per_min: 4500,
      reporting_interval_s: 10,
      ideal_throughput_kbps: 12.6,
      max_vessels_no_reuse: 750,
      sla_load_fraction: 0.5,
      sla_max_vessels: 375,
      ratdma_aloha_slots_per_min: 1655.46,
      ratdma_per_vessel_slot_cap: 20,
    },
    asm: {
      link_id: 7,
      num_channels: 2,
      burst_slots: 3,
      app_payload_bits_per_burst: 968,
      ideal_throughput_kbps: 24.2,
      aloha_throughput_kbps: 8.9,
      channel_load: 0.05,
      quiet_time_multiplier: 1,
      single_vessel_max_kbps: 0.15,
    },
    vde_ter: {
      link_id: 19,
      duplex: true,
      enable_idle_lc_borrowing: false,
      dc_slots_per_min: 1750,
      net_payload_bytes_per_slot: 684,
      unidirectional_throughput_kbps: 159.6,
      total_throughput_kbps: 319.2,
      rac_slots_per_min: 300,
      rac_aloha_msgs_per_min: 110.36,
    },
    vde_sat: {
      ul_link_id: 24,
      dl_long_link_id: 27,
      dl_short_link_id: 34,
      rac_link_id: 20,
      half_duplex: true,
      dc_slots_per_min: 1260,
      uplink_throughput_kbps: 51.97,
      downlink_throughput_kbps: 24.52,
      rac_slots_per_min: 537,
      rac_opportunities_per_min: 105,
      rac_aloha_msgs_per_min: 38.63,
      rac_15min_per_vessel_limit: 3,
    },
  },
  representative_attribution: {
    theoretical_upper_bound_kbps: 356.0,
    measured_throughput_kbps: 198.5,
    efficiency_ratio: 0.5576,
    signaling_overhead_kbps: 28.4,
    collision_and_backoff_loss_kbps: 36.1,
    phy_error_and_arq_loss_kbps: 18.0,
    quiet_and_preemption_loss_kbps: 15.0,
    idle_or_underload_gap_kbps: 60.0,
  },
  representative_latency_cdf: [
    { latency_s: 0.5, cdf: 0.2 },
    { latency_s: 2.1, cdf: 0.5 },
    { latency_s: 7.4, cdf: 0.95 },
    { latency_s: 11.2, cdf: 1.0 },
  ],
  representative_waterfall: null,
};

describe("CapacityDualTrackChart & companion analytics options", () => {
  it("maps theoretical upper bound dashed line, 95% CI band, and SLA knee annotation to ECharts option", () => {
    const option = buildCapacityDualTrackOption(MOCK_SWEEP_RESULT);
    const series = (option.series as Array<Record<string, unknown>>) ?? [];

    // 95% CI lower base + upper band area
    const ciBase = series.find((s) => s.name === "95% CI Lower");
    const ciBand = series.find((s) => s.name === "95% CI Band");
    expect(ciBase).toBeDefined();
    expect(ciBand).toBeDefined();
    expect((ciBase?.data as number[])[0]).toBeCloseTo(108.1, 2);
    expect((ciBand?.data as number[])[0]).toBeCloseTo(116.7 - 108.1, 2);

    // Empirical mean curve
    const meanSeries = series.find((s) => s.name === "Empirical Goodput (Mean)");
    expect(meanSeries).toBeDefined();
    expect(meanSeries?.data).toEqual([112.4, 198.5, 221.0]);

    // Theoretical analytical upper bound dashed line
    const theoSeries = series.find((s) => s.name === "Theoretical Upper Bound");
    expect(theoSeries).toBeDefined();
    expect((theoSeries?.lineStyle as Record<string, unknown>)?.type).toBe("dashed");
    expect((theoSeries?.data as number[])[0]).toBeCloseTo(356.0, 1);

    // SLA capacity knee vertical markLine
    const markLineData = ((meanSeries?.markLine as Record<string, unknown>)?.data ??
      []) as Array<Record<string, unknown>>;
    const kneeLine = markLineData.find((item) =>
      String((item.label as Record<string, unknown>)?.formatter ?? "").includes("SLA Knee")
    );
    expect(kneeLine).toBeDefined();
    expect(String((kneeLine?.label as Record<string, unknown>)?.formatter)).toContain("157.69");
    expect(String((kneeLine?.label as Record<string, unknown>)?.formatter)).toContain("pdr");
  });

  it("renders SLA knee banner and dual-track chart panels in DOM", () => {
    render(<CapacityDualTrackChart sweepResult={MOCK_SWEEP_RESULT} simulationResult={null} />);
    expect(screen.getByText(/SLA Capacity Knee/i)).toBeInTheDocument();
    expect(screen.getByText(/157\.69/)).toBeInTheDocument();
    expect(screen.getByText(/Dual-Track Throughput/i)).toBeInTheDocument();
    expect(screen.getByText(/PDR & AIS Channel Load/i)).toBeInTheDocument();
  });

  it("builds efficiency loss attribution and latency CDF options accurately", () => {
    const effOpt = buildEfficiencyLossOption(MOCK_SWEEP_RESULT.representative_attribution!);
    const effSeries = (effOpt.series as Array<Record<string, unknown>>) ?? [];
    expect(effSeries.length).toBeGreaterThanOrEqual(6);
    expect(effSeries.map((s) => s.name)).toContain("Measured Goodput");
    expect(effSeries.map((s) => s.name)).toContain("Collisions & Backoff");

    const cdfOpt = buildLatencyCdfOption(MOCK_SWEEP_RESULT.representative_latency_cdf);
    const cdfSeries = (cdfOpt.series as Array<Record<string, unknown>>) ?? [];
    expect(cdfSeries[0]?.data).toEqual([
      [0.5, 20],
      [2.1, 50],
      [7.4, 95],
      [11.2, 100],
    ]);
  });

  it("builds VDE-TER ACM and VDE-SAT LEO elevation/PFD diagnostic chart options", () => {
    const diag: ProtocolDiagnostics = {
      ais_load_ch1: 0.24,
      ais_load_ch2: 0.22,
      ais_class_b_so_congested_frames: 0,
      ais_intentional_reuse_count: 3,
      ais_msg27_tx_count: 18,
      asm_load_ch1: 0.11,
      asm_load_ch2: 0.09,
      asm_quiet_time_triggers: 14,
      asm_rate_limit_blocks: 1,
      vde_ter_acm_link_changes: 5,
      vde_ter_borrowed_lc_rac_tx: 42,
      vde_ter_short_92_pdr: 0.96,
      vde_ter_long_sessions_completed: 8,
      vde_ter_s2s_relayed: 3,
      vde_ter_s2s_direct: 2,
      vde_ter_link_id_counts: { "17": 12, "18": 25, "19": 60 },
      vde_sat_pfd_clamped_tx: 43,
      vde_sat_rac_rate_limited: 2,
      vde_sat_ul_var_short_tx: 19,
      vde_sat_ul_sessions_completed: 4,
      vde_sat_dl_sessions_completed: 6,
      vde_sat_elevation_samples: [
        { time_s: 0, elevation_deg: 25.0, c_n0_i0_db_hz: 47.5, pfd_margin_db: 0.4, link_id: 26 },
        { time_s: 120, elevation_deg: 55.0, c_n0_i0_db_hz: 52.1, pfd_margin_db: -0.8, link_id: 27 },
      ],
    };

    const terOpt = buildVdeTerAcmOption(diag.vde_ter_link_id_counts);
    expect((terOpt.xAxis as Record<string, unknown>).data).toEqual(["LID 17", "LID 18", "LID 19"]);

    const satOpt = buildVdeSatElevationOption(diag.vde_sat_elevation_samples);
    const satSeries = (satOpt.series as Array<Record<string, unknown>>) ?? [];
    expect(satSeries.length).toBe(2);
    expect(satSeries[0].data).toEqual([47.5, 52.1]);
    expect(satSeries[1].data).toEqual([0.4, -0.8]);

    render(<DiagnosticsCharts diagnostics={diag} />);
    expect(screen.getByText(/42 \/ 5/)).toBeInTheDocument();
    expect(screen.getByText(/PFD Clamped: 43/i)).toBeInTheDocument();
  });
});
