import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WorkbenchPage } from "./WorkbenchPage";
import { workbenchStore } from "../stores/workbenchStore";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  })),
}));

const MOCK_SCENARIO = {
  id: "port_dense",
  name: "繁忙港口/海峡近岸高密区",
  description: "30 NM 港区",
  mode: "coupled",
  standalone_subsystem: null,
  duration_frames: 2,
  seed: 42,
  topology: {
    num_vessels: 120,
    center_lat_deg: 1.26,
    center_lon_deg: 103.82,
    area_radius_nm: 15.0,
    min_distance_nm: 0.5,
    max_distance_nm: 15.0,
    class_a_ratio: 0.6,
    class_b_so_ratio: 0.25,
    class_b_cs_ratio: 0.15,
    speed_min_knots: 2.0,
    speed_max_knots: 16.0,
    anchored_ratio: 0.15,
    turning_ratio: 0.2,
    shore_stations: [],
    leo_satellites: [],
  },
  phy: {
    per_model: "sigmoid",
    propagation_model: "maritime_two_ray",
    ship_noise_mode: "ship_emi",
    shadowing_std_db: 0.0,
    colocated_half_duplex: true,
    enforce_tbb_spectrum_sharing: true,
  },
  ais: {
    enabled: true,
    enable_msg27: false,
    enable_static_msg5: false,
    skip_init_listen: true,
    reporting_interval_ref_s: 10.0,
  },
  asm: {
    enabled: true,
    skip_init_listen: true,
    use_fec: true,
    default_link_id: 7,
    tx_power_w: 12.5,
  },
  vde_ter: {
    enabled: true,
    bandwidth_khz: 100,
    initial_link_id: null,
    duplex: true,
    enable_idle_lc_borrowing: true,
    max_lcs_per_vessel: 1,
    acm_policy: "threshold_hysteresis",
    scheduler: "fifo",
    rac_backoff_policy: "standard_fixed_si",
    ais_conflict_avoidance: true,
  },
  vde_sat: {
    enabled: false,
    pair_id: "A",
    half_duplex: true,
    enable_variable_short_messages: false,
    additional_rac_link_ids: [21, 22, 23, 24],
    rac_15min_access_limit: 3,
    enforce_pfd_mask: true,
    acm_policy: "sat_threshold_hysteresis",
    scheduler: "fifo",
    rac_backoff_policy: "sat_load_adaptive_mac_si",
    ul_link_id_ref: 24,
    dl_long_link_id_ref: 27,
    dl_short_link_id_ref: 34,
  },
  traffic: {
    generator: "poisson",
    ais_ratdma_rate_per_vessel_per_min: 0.2,
    asm_short_rate_per_vessel_per_min: 0.8,
    asm_payload_bits: 512,
    asm_addressed_ratio: 0.5,
    vde_ter_short_rate_per_vessel_per_min: 1.8,
    vde_ter_short_payload_bytes: 120,
    vde_ter_short_ack_ratio: 0.7,
    vde_ter_long_rate_per_vessel_per_min: 0.15,
    vde_ter_long_payload_bytes: 4096,
    vde_ter_s2s_ratio: 0.25,
    vde_sat_ul_short_rate_per_vessel_per_min: 0.4,
    vde_sat_ul_short_payload_bytes: 5,
    vde_sat_ul_short_ack_ratio: 0.5,
    vde_sat_ul_long_rate_per_vessel_per_min: 0.05,
    vde_sat_ul_long_payload_bytes: 2048,
    vde_sat_dl_long_rate_per_min: 0.5,
    vde_sat_dl_long_payload_bytes: 8192,
    storm_start_slot: 200,
    storm_end_slot: 950,
    storm_msgs_per_vessel: 2,
  },
  sla: {
    min_pdr: 0.95,
    max_avg_latency_s: 5.0,
    max_p95_latency_s: 10.0,
    max_ais_channel_load: 0.5,
  },
  capture_waterfall_frames: 1,
};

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
    enable_idle_lc_borrowing: true,
    dc_slots_per_min: 1750,
    net_payload_bytes_per_slot: 684,
    unidirectional_throughput_kbps: 159.6,
    total_throughput_kbps: 319.2,
    rac_slots_per_min: 2050,
    rac_aloha_msgs_per_min: 754.15,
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

const MOCK_SWEEP_JOB = {
  job_id: "job-swp-001",
  kind: "sweep",
  status: "completed",
  progress: 1.0,
  total_runs: 4,
  completed_runs: 4,
  created_at: 1700000000,
  completed_at: 1700000010,
  error: null,
  result: {
    scenario_id: "port_dense",
    scenario_name: "繁忙港口/海峡近岸高密区",
    parameter_path: "topology.num_vessels",
    seeds: [42, 43],
    total_runs: 4,
    points: [
      {
        parameter_value: 40,
        throughput_kbps: { mean: 95.0, std: 2.0, ci_low: 92.0, ci_high: 98.0, n: 2 },
        pdr: { mean: 0.99, std: 0.002, ci_low: 0.987, ci_high: 0.993, n: 2 },
        latency_avg_s: { mean: 1.1, std: 0.1, ci_low: 0.9, ci_high: 1.3, n: 2 },
        latency_p95_s: { mean: 2.8, std: 0.2, ci_low: 2.5, ci_high: 3.1, n: 2 },
        ais_channel_load: { mean: 0.14, std: 0.01, ci_low: 0.12, ci_high: 0.16, n: 2 },
        efficiency_ratio: 0.27,
        preempted_count_mean: 2,
        self_interference_blocked_mean: 5,
        sla_passed: true,
        failed_constraints: [],
      },
      {
        parameter_value: 160,
        throughput_kbps: { mean: 184.0, std: 4.0, ci_low: 178.0, ci_high: 190.0, n: 2 },
        pdr: { mean: 0.91, std: 0.01, ci_low: 0.89, ci_high: 0.93, n: 2 },
        latency_avg_s: { mean: 4.5, std: 0.3, ci_low: 4.0, ci_high: 5.0, n: 2 },
        latency_p95_s: { mean: 9.2, std: 0.4, ci_low: 8.6, ci_high: 9.8, n: 2 },
        ais_channel_load: { mean: 0.48, std: 0.02, ci_low: 0.45, ci_high: 0.51, n: 2 },
        efficiency_ratio: 0.52,
        preempted_count_mean: 18,
        self_interference_blocked_mean: 40,
        sla_passed: false,
        failed_constraints: ["pdr"],
      },
    ],
    sla: MOCK_SCENARIO.sla,
    sla_knee: {
      capacity_knee_value: 100.0,
      bottleneck_metric: "pdr",
      max_passing_point: 40,
      first_failing_point: 160,
      interpolated: true,
      efficiency_ratio_at_knee: 0.395,
    },
    theoretical_bounds: MOCK_BOUNDS,
    representative_attribution: {
      theoretical_upper_bound_kbps: 356.0,
      measured_throughput_kbps: 184.0,
      efficiency_ratio: 0.5169,
      signaling_overhead_kbps: 24.0,
      collision_and_backoff_loss_kbps: 32.0,
      phy_error_and_arq_loss_kbps: 15.0,
      quiet_and_preemption_loss_kbps: 11.0,
      idle_or_underload_gap_kbps: 90.0,
    },
    representative_latency_cdf: [
      { latency_s: 0.8, cdf: 0.5 },
      { latency_s: 4.5, cdf: 0.95 },
    ],
    representative_waterfall: {
      captured_frames: [0],
      lanes: ["ais1", "ais2"],
      events: [],
    },
  },
};

class MockWebSocket {
  static instances: MockWebSocket[] = [];
  url: string;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;
  closed = false;

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  emit(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }

  close() {
    this.closed = true;
  }
}

describe("WorkbenchIntegration 全链路中文工作台集成测试", () => {
  const originalFetch = globalThis.fetch;
  const originalWs = globalThis.WebSocket;
  const originalCreateObjectUrl = URL.createObjectURL;
  const originalRevokeObjectUrl = URL.revokeObjectURL;
  let anchorClickSpy: ReturnType<typeof vi.spyOn> | null = null;

  beforeEach(() => {
    MockWebSocket.instances = [];
    workbenchStore.reset();
    URL.createObjectURL = vi.fn(() => "blob:vdes-export");
    URL.revokeObjectURL = vi.fn();
    anchorClickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    globalThis.WebSocket = MockWebSocket as unknown as typeof WebSocket;
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    globalThis.WebSocket = originalWs;
    URL.createObjectURL = originalCreateObjectUrl;
    URL.revokeObjectURL = originalRevokeObjectUrl;
    anchorClickSpy?.mockRestore();
    vi.restoreAllMocks();
  });

  it("全局仅保留一处运行模式切换，展示实验上下文摘要，完成扫参、WS 推送与导出", async () => {
    const requestedExports: string[] = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/health")) {
        return new Response(
          JSON.stringify({
            status: "ok",
            version: "0.1.0",
            standards: ["ITU-R M.2092-2 (02/2026)", "ITU-R M.1371-6 (02/2026)"],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/v1/scenarios")) {
        return new Response(
          JSON.stringify({
            scenarios: [
              {
                id: "port_dense",
                name: "繁忙港口/海峡近岸高密区",
                description: "30 NM 港区",
                mode: "coupled",
                num_vessels: 120,
                duration_frames: 2,
                active_subsystems: ["ais", "asm", "vde_ter"],
              },
            ],
            plugins: {
              scheduler: ["fifo", "sjf", "priority_weighted"],
              acm: ["threshold_hysteresis", "fixed_link_id"],
              rac_backoff: ["standard_fixed_si", "load_adaptive_mac_si"],
              propagation: ["maritime_two_ray"],
              traffic: ["poisson", "periodic", "burst_storm"],
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/v1/scenarios/port_dense")) {
        return new Response(JSON.stringify(MOCK_SCENARIO), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/v1/analytics/bounds")) {
        return new Response(JSON.stringify(MOCK_BOUNDS), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/v1/sweeps/run")) {
        return new Response(
          JSON.stringify({ job_id: "job-swp-001", status: "queued", total_runs: 4 }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/v1/jobs/job-swp-001")) {
        return new Response(JSON.stringify(MOCK_SWEEP_JOB), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/jobs/job-swp-001/export")) {
        requestedExports.push(url);
        const body = url.includes("format=markdown")
          ? "# VDES & AIS Capacity Simulation Report — `job-swp-001`"
          : url.includes("format=csv")
            ? "parameter_path,parameter_value\ntopology.num_vessels,40"
            : JSON.stringify(MOCK_SWEEP_JOB);
        return new Response(body, { status: 200, headers: { "Content-Type": "text/plain" } });
      }
      return new Response("Not Found", { status: 404 });
    }) as typeof fetch;

    render(<WorkbenchPage />);

    // 等待场景初始化并验证上下文摘要条
    await waitFor(() => {
      expect(screen.getAllByText("繁忙港口/海峡近岸高密区").length).toBeGreaterThanOrEqual(1);
    });

    // 验证全局仅有一处“全栈耦合模式”与“单子系统独立模式”切换按钮
    expect(screen.getAllByRole("button", { name: /全栈耦合模式/i })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /单子系统独立模式/i })).toHaveLength(1);

    // 验证实验上下文摘要条
    expect(screen.getByText(/120 艘船/i)).toBeInTheDocument();

    // 提交扫参分析
    fireEvent.click(screen.getByRole("button", { name: /运行扫参分析/i }));

    await waitFor(() => {
      expect(MockWebSocket.instances.length).toBe(1);
    });
    expect(MockWebSocket.instances[0].url).toContain("/api/v1/ws/jobs/job-swp-001");

    // 推送中间进度
    act(() => {
      MockWebSocket.instances[0].emit({
        type: "progress",
        job_id: "job-swp-001",
        progress: 0.5,
        completed_runs: 2,
        total_runs: 4,
      });
    });

    await waitFor(() => {
      expect(screen.getByText(/^50%$/)).toBeInTheDocument();
    });

    // 推送完成事件
    act(() => {
      MockWebSocket.instances[0].emit({
        type: "completed",
        job_id: "job-swp-001",
        progress: 1.0,
      });
    });

    await waitFor(() => {
      expect(screen.getByText(/SLA 容量拐点/i)).toBeInTheDocument();
      expect(screen.getByText(/100\.00/)).toBeInTheDocument();
    });

    // 触发导出
    fireEvent.click(screen.getByRole("button", { name: /^CSV$/i }));
    fireEvent.click(screen.getByRole("button", { name: /^JSON$/i }));
    fireEvent.click(screen.getByRole("button", { name: /^Markdown$/i }));

    await waitFor(() => {
      expect(requestedExports.some((u) => u.includes("format=csv"))).toBe(true);
      expect(requestedExports.some((u) => u.includes("format=json"))).toBe(true);
      expect(requestedExports.some((u) => u.includes("format=markdown"))).toBe(true);
    });
    expect(anchorClickSpy).toHaveBeenCalledTimes(3);

    // 切换至 2250 时隙瀑布图 与 实验报告与数据导出
    fireEvent.click(screen.getByRole("button", { name: /2250 时隙瀑布图/i }));
    expect(screen.getByText(/2250 时隙多信道占用瀑布图/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /实验报告与数据导出/i }));
    expect(
      screen.getByText(/# VDES & AIS Capacity Simulation Report — `job-swp-001`/i)
    ).toBeInTheDocument();
  });
});
