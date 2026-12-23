import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  CapacityDualTrackChart,
  buildCapacityDualTrackOption,
  buildSingleRunComparisonOption,
} from "./CapacityDualTrackChart";
import { EfficiencyLossChart, buildEfficiencyLossOption } from "./EfficiencyLossChart";
import { buildLatencyCdfOption } from "./LatencyCdfChart";
import {
  DiagnosticsCharts,
  buildVdeSatElevationOption,
  buildVdeTerAcmOption,
} from "./DiagnosticsCharts";
import type { ProtocolDiagnostics, SimulationResult, SweepResult } from "../api/types";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  })),
}));

const MOCK_BOUNDS = {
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
};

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
  theoretical_bounds: MOCK_BOUNDS,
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

const MOCK_SIM_RESULT: SimulationResult = {
  scenario_id: "port_dense",
  scenario_name: "繁忙港口/海峡近岸高密区",
  mode: "coupled",
  seed: 42,
  duration_frames: 2,
  total_slots: 4500,
  num_vessels: 120,
  overall: {
    pdr: 0.96,
    throughput_kbps: 92.4,
    latency_avg_s: 1.2,
    latency_p50_s: 0.9,
    latency_p95_s: 3.1,
    latency_p99_s: 4.5,
    ais_channel_load: 0.22,
    preempted_count: 3,
    self_interference_blocked_count: 8,
    total_tx_bursts: 1400,
    total_rx_collisions: 20,
  },
  subsystems: {
    ais: {
      subsystem: "ais",
      tx_bursts: 600,
      rx_attempts: 600,
      rx_decoded: 590,
      rx_collisions: 10,
      rx_captured: 4,
      pdr: 0.983,
      throughput_kbps: 3.2,
      channel_load: 0.22,
      latency_avg_s: 0.3,
      latency_p50_s: 0.2,
      latency_p95_s: 0.8,
      latency_p99_s: 1.1,
      preempted_count: 0,
      self_interference_blocked_count: 0,
    },
    vde_ter: {
      subsystem: "vde_ter",
      tx_bursts: 800,
      rx_attempts: 800,
      rx_decoded: 760,
      rx_collisions: 10,
      rx_captured: 2,
      pdr: 0.95,
      throughput_kbps: 89.2,
      channel_load: 0.45,
      latency_avg_s: 1.5,
      latency_p50_s: 1.1,
      latency_p95_s: 3.4,
      latency_p99_s: 4.6,
      preempted_count: 3,
      self_interference_blocked_count: 8,
    },
  },
  theoretical_bounds: MOCK_BOUNDS,
  efficiency_attribution: MOCK_SWEEP_RESULT.representative_attribution!,
  latency_cdf: MOCK_SWEEP_RESULT.representative_latency_cdf,
  waterfall: { captured_frames: [0], lanes: ["ais1", "vde_ter_lower"], events: [] },
  diagnostics: {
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
  },
};

describe("CapacityDualTrackChart 与配套中文图表配置", () => {
  it("将理论解析上限虚线、95% 置信区间带与中文 SLA 容量拐点正确映射至 ECharts", () => {
    const option = buildCapacityDualTrackOption(MOCK_SWEEP_RESULT);
    const series = (option.series as Array<Record<string, unknown>>) ?? [];

    const ciBase = series.find((s) => s.name === "95% 置信下界");
    const ciBand = series.find((s) => s.name === "95% 置信区间");
    expect(ciBase).toBeDefined();
    expect(ciBand).toBeDefined();
    expect((ciBase?.data as number[])[0]).toBeCloseTo(108.1, 2);
    expect((ciBand?.data as number[])[0]).toBeCloseTo(116.7 - 108.1, 2);

    const meanSeries = series.find((s) => s.name === "实测有效吞吐均值");
    expect(meanSeries).toBeDefined();
    expect(meanSeries?.data).toEqual([112.4, 198.5, 221.0]);

    const theoSeries = series.find((s) => s.name === "理论解析上限");
    expect(theoSeries).toBeDefined();
    expect((theoSeries?.lineStyle as Record<string, unknown>)?.type).toBe("dashed");
    expect((theoSeries?.data as number[])[0]).toBeCloseTo(356.0, 1);

    const markLineData = ((meanSeries?.markLine as Record<string, unknown>)?.data ??
      []) as Array<Record<string, unknown>>;
    const kneeLine = markLineData.find((item) =>
      String((item.label as Record<string, unknown>)?.formatter ?? "").includes("SLA 拐点")
    );
    expect(kneeLine).toBeDefined();
    expect(String((kneeLine?.label as Record<string, unknown>)?.formatter)).toContain("157.69");
    expect(String((kneeLine?.label as Record<string, unknown>)?.formatter)).toContain("分组投递率");
  });

  it("单次仿真柱图限制最大柱宽并支持线性/对数坐标切换", () => {
    const linearOpt = buildSingleRunComparisonOption(MOCK_SIM_RESULT, "linear");
    const linearSeries = (linearOpt.series as Array<Record<string, unknown>>) ?? [];
    expect(linearSeries[0]?.barMaxWidth).toBeLessThanOrEqual(32);
    expect((linearOpt.yAxis as Record<string, unknown>).type).toBe("value");

    const logOpt = buildSingleRunComparisonOption(MOCK_SIM_RESULT, "log");
    expect((logOpt.yAxis as Record<string, unknown>).name).toContain("对数");
    const logSeries = (logOpt.series as Array<Record<string, unknown>>) ?? [];
    const logFirstData = (logSeries[0]?.data as Array<{ value: number }>) ?? [];
    // All positive values including < 1 kbps stay strictly above the 0.1 kbps floor (value > 0)
    expect(logFirstData[0]?.value).toBeGreaterThan(0);

    render(<CapacityDualTrackChart sweepResult={null} simulationResult={MOCK_SIM_RESULT} />);
    expect(screen.getByText(/单次仿真双轨对比/i)).toBeInTheDocument();
    const logBtn = screen.getByRole("button", { name: /对数坐标/i });
    fireEvent.click(logBtn);
    expect(screen.getAllByText(/利用率/i).length).toBeGreaterThanOrEqual(2);
  });

  it("渲染中文 SLA 容量拐点横幅与双轨图表标题", () => {
    render(<CapacityDualTrackChart sweepResult={MOCK_SWEEP_RESULT} simulationResult={null} />);
    expect(screen.getByText(/SLA 容量拐点/i)).toBeInTheDocument();
    expect(screen.getByText(/157\.69/)).toBeInTheDocument();
    expect(screen.getByText(/吞吐量双轨对比/i)).toBeInTheDocument();
    expect(screen.getByText(/分组投递率 \(PDR\) 与 AIS 信道负载/i)).toBeInTheDocument();
  });

  it("效率折损归因图完整展示中文图例、具体速率与占比，且时延 CDF 右侧留白充足防裁切", () => {
    const effOpt = buildEfficiencyLossOption(MOCK_SWEEP_RESULT.representative_attribution!);
    const effSeries = (effOpt.series as Array<Record<string, unknown>>) ?? [];
    expect(effSeries.length).toBe(6);
    expect(effSeries.map((s) => s.name)).toContain("实际有效吞吐");
    expect(effSeries.map((s) => s.name)).toContain("随机接入碰撞与退避");

    render(<EfficiencyLossChart attribution={MOCK_SWEEP_RESULT.representative_attribution!} />);
    expect(screen.getByText("容量效率折损归因")).toBeInTheDocument();
    expect(screen.queryByText(/SPEC §/i)).not.toBeInTheDocument();
    expect(screen.getByText("实际有效吞吐")).toBeInTheDocument();
    expect(screen.getByText("协议信令与帧头开销")).toBeInTheDocument();
    expect(screen.getByText("随机接入碰撞与退避")).toBeInTheDocument();
    expect(screen.getByText("物理层误包与 ARQ 重传")).toBeInTheDocument();
    expect(screen.getByText("静默期与跨系统抢占")).toBeInTheDocument();
    expect(screen.getByText("空闲与未满载余量")).toBeInTheDocument();
    expect(screen.getByText(/198\.50 kbps/)).toBeInTheDocument();

    const cdfOpt = buildLatencyCdfOption(MOCK_SWEEP_RESULT.representative_latency_cdf);
    const cdfGrid = cdfOpt.grid as Record<string, number>;
    expect(cdfGrid.right).toBeGreaterThanOrEqual(56);
    const cdfSeries = (cdfOpt.series as Array<Record<string, unknown>>) ?? [];
    expect(cdfSeries[0]?.data).toEqual([
      [0.5, 20],
      [2.1, 50],
      [7.4, 95],
      [11.2, 100],
    ]);
  });

  it("构建 VDE-TER ACM 与 VDE-SAT LEO 仰角/PFD 中文协议诊断图表", () => {
    const diag: ProtocolDiagnostics = MOCK_SIM_RESULT.diagnostics;

    const terOpt = buildVdeTerAcmOption(diag.vde_ter_link_id_counts);
    expect((terOpt.xAxis as Record<string, unknown>).data).toEqual([
      "Link ID 17",
      "Link ID 18",
      "Link ID 19",
    ]);

    const satOpt = buildVdeSatElevationOption(diag.vde_sat_elevation_samples);
    const satSeries = (satOpt.series as Array<Record<string, unknown>>) ?? [];
    expect(satSeries.length).toBe(2);
    expect(satSeries[0].data).toEqual([47.5, 52.1]);
    expect(satSeries[1].data).toEqual([0.4, -0.8]);

    render(<DiagnosticsCharts diagnostics={diag} />);
    expect(screen.getByText(/42 \/ 5/)).toBeInTheDocument();
    expect(screen.getByText(/PFD 钳位 43 次/i)).toBeInTheDocument();
  });
});
