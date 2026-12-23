import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ScenarioPanel } from "./ScenarioPanel";
import type {
  AnalyticalBoundsSummary,
  PluginCatalog,
  ScenarioConfig,
  ScenarioSummary,
} from "../api/types";

const PRESETS: ScenarioSummary[] = [
  {
    id: "port_dense",
    name: "繁忙港口/海峡近岸高密区",
    description: "30 NM x 30 NM 港区高密场景",
    mode: "coupled",
    num_vessels: 120,
    duration_frames: 2,
    active_subsystems: ["ais", "asm", "vde_ter"],
  },
  {
    id: "coastal_transition",
    name: "近海/离岸过渡区",
    description: "15-60 NM 离岸走廊 ACM 阶梯",
    mode: "coupled",
    num_vessels: 60,
    duration_frames: 2,
    active_subsystems: ["ais", "asm", "vde_ter"],
  },
  {
    id: "open_ocean_sat",
    name: "远洋开阔海域卫星覆盖",
    description: "600 km LEO 卫星动态过境",
    mode: "coupled",
    num_vessels: 150,
    duration_frames: 3,
    active_subsystems: ["ais", "vde_sat"],
  },
  {
    id: "emergency_storm",
    name: "突发应急/高并发接入风暴",
    description: "岸站 + LEO 双覆盖突发风暴",
    mode: "coupled",
    num_vessels: 200,
    duration_frames: 2,
    active_subsystems: ["ais", "asm", "vde_ter", "vde_sat"],
  },
];

const PLUGINS: PluginCatalog = {
  scheduler: ["fifo", "sjf", "priority_weighted"],
  acm: ["threshold_hysteresis", "fixed_link_id", "sat_threshold_hysteresis"],
  rac_backoff: ["standard_fixed_si", "load_adaptive_mac_si", "sat_load_adaptive_mac_si"],
  propagation: ["maritime_two_ray", "free_space_leo", "log_normal_shadowing"],
  traffic: ["poisson", "periodic", "burst_storm"],
};

const BASE_SCENARIO: ScenarioConfig = {
  id: "port_dense",
  name: "繁忙港口/海峡近岸高密区",
  description: "30 NM x 30 NM 港区",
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
    enable_idle_lc_borrowing: false,
    max_lcs_per_vessel: 1,
    acm_policy: "threshold_hysteresis",
    scheduler: "fifo",
    rac_backoff_policy: "standard_fixed_si",
    ais_conflict_avoidance: true,
  },
  vde_sat: {
    enabled: true,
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

const BOUNDS: AnalyticalBoundsSummary = {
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

describe("ScenarioPanel 中文配置面板", () => {
  it("渲染 4 个紧凑预设场景卡片、不含内部文档编号且支持切换", () => {
    const onSelectPreset = vi.fn();
    render(
      <ScenarioPanel
        presets={PRESETS}
        selectedScenarioId="port_dense"
        scenario={BASE_SCENARIO}
        plugins={PLUGINS}
        bounds={BOUNDS}
        sweepConfig={{
          parameterPath: "topology.num_vessels",
          valuesInput: "40, 80, 120",
          seedsInput: "42, 43",
        }}
        isRunning={false}
        onSelectPreset={onSelectPreset}
        onUpdateScenario={vi.fn()}
        onUpdateSweepConfig={vi.fn()}
        onRunSimulation={vi.fn()}
        onRunSweep={vi.fn()}
        onOpenYamlModal={vi.fn()}
      />
    );

    expect(screen.getByText("内置预设场景")).toBeInTheDocument();
    expect(screen.queryByText(/SPEC §/i)).not.toBeInTheDocument();
    expect(screen.getByText("繁忙港口/海峡近岸高密区")).toBeInTheDocument();
    expect(screen.getByText("近海/离岸过渡区")).toBeInTheDocument();
    expect(screen.getByText("远洋开阔海域卫星覆盖")).toBeInTheDocument();
    expect(screen.getByText("突发应急/高并发接入风暴")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /远洋开阔海域卫星覆盖/i }));
    expect(onSelectPreset).toHaveBeenCalledWith("open_ocean_sat");
  });

  it("支持全栈耦合/单子系统独立模式切换，以及展开高级协议区切换空闲 LC 借用与 #37/#38 开关", () => {
    let current = structuredClone(BASE_SCENARIO);
    const onUpdateScenario = vi.fn((updater: (prev: ScenarioConfig) => ScenarioConfig) => {
      current = updater(current);
    });

    const { rerender } = render(
      <ScenarioPanel
        presets={PRESETS}
        selectedScenarioId="port_dense"
        scenario={current}
        plugins={PLUGINS}
        bounds={BOUNDS}
        sweepConfig={{
          parameterPath: "topology.num_vessels",
          valuesInput: "40, 80, 120",
          seedsInput: "42, 43",
        }}
        isRunning={false}
        onSelectPreset={vi.fn()}
        onUpdateScenario={onUpdateScenario}
        onUpdateSweepConfig={vi.fn()}
        onRunSimulation={vi.fn()}
        onRunSweep={vi.fn()}
        onOpenYamlModal={vi.fn()}
      />
    );

    // 切换至单子系统独立模式
    fireEvent.click(screen.getByRole("button", { name: /单子系统独立模式/i }));
    expect(current.mode).toBe("standalone");
    expect(current.standalone_subsystem).toBe("ais");

    rerender(
      <ScenarioPanel
        presets={PRESETS}
        selectedScenarioId="port_dense"
        scenario={current}
        plugins={PLUGINS}
        bounds={BOUNDS}
        sweepConfig={{
          parameterPath: "topology.num_vessels",
          valuesInput: "40, 80, 120",
          seedsInput: "42, 43",
        }}
        isRunning={false}
        onSelectPreset={vi.fn()}
        onUpdateScenario={onUpdateScenario}
        onUpdateSweepConfig={vi.fn()}
        onRunSimulation={vi.fn()}
        onRunSweep={vi.fn()}
        onOpenYamlModal={vi.fn()}
      />
    );

    // 选择目标独立子系统 VDE-TER
    const standaloneSelect = screen.getByLabelText(/独立仿真子系统/i);
    fireEvent.change(standaloneSelect, { target: { value: "vde_ter" } });
    expect(current.standalone_subsystem).toBe("vde_ter");

    // 展开默认折叠的“子系统与高级协议参数”
    fireEvent.click(screen.getByRole("button", { name: /子系统与高级协议参数/i }));

    // 切换 VDE-TER 空闲 LC 借用开关
    const borrowingToggle = screen.getByLabelText(/空闲 LC 借用作 RAC/i);
    fireEvent.click(borrowingToggle);
    expect(current.vde_ter.enable_idle_lc_borrowing).toBe(true);

    // 切换 VDE-SAT #37/#38 变长短消息开关
    const varShortToggle = screen.getByLabelText(/#37\/#38 变长短消息/i);
    fireEvent.click(varShortToggle);
    expect(current.vde_sat.enable_variable_short_messages).toBe(true);
  });
});
