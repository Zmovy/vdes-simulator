import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WorkbenchPage } from "../pages/WorkbenchPage";
import { workbenchStore } from "../stores/workbenchStore";
import type { ScenarioConfig, ScenarioSummary } from "../api/types";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  })),
}));

function makeOpenOceanScenario(overrides: Partial<ScenarioConfig> = {}): ScenarioConfig {
  return {
    id: "open_ocean_sat",
    name: "远洋开阔海域卫星覆盖",
    description: "远洋场景",
    mode: "coupled",
    standalone_subsystem: null,
    duration_frames: 3,
    seed: 2026,
    topology: {
      num_vessels: 120,
      center_lat_deg: 20.0,
      center_lon_deg: -150.0,
      area_radius_nm: 380.0,
      min_distance_nm: 10.0,
      max_distance_nm: 380.0,
      class_a_ratio: 0.85,
      class_b_so_ratio: 0.15,
      class_b_cs_ratio: 0.0,
      speed_min_knots: 10.0,
      speed_max_knots: 20.0,
      anchored_ratio: 0.0,
      turning_ratio: 0.05,
      shore_stations: [],
      leo_satellites: [],
    },
    phy: {
      per_model: "sigmoid",
      propagation_model: "maritime_two_ray",
      ship_noise_mode: "ship_emi",
      shadowing_std_db: 0.0,
      sat_external_i0_dbw_hz: -199.0,
      colocated_half_duplex: true,
      enforce_tbb_spectrum_sharing: true,
    },
    ais: {
      enabled: true,
      enable_msg27: true,
      enable_static_msg5: false,
      skip_init_listen: true,
      reporting_interval_ref_s: 10.0,
    },
    asm: {
      enabled: false,
      skip_init_listen: true,
      use_fec: true,
      default_link_id: 4,
      tx_power_w: 12.5,
      enable_satellite_uplink: false,
      satellite_uplink_ratio: 1.0,
    },
    vde_ter: {
      enabled: false,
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
      enabled: false,
      pair_id: "A",
      half_duplex: true,
      enable_variable_short_messages: true,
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
      ais_ratdma_rate_per_vessel_per_min: 0.0,
      asm_short_rate_per_vessel_per_min: 0.0,
      asm_payload_bits: 512,
      asm_addressed_ratio: 0.0,
      vde_ter_short_rate_per_vessel_per_min: 0.0,
      vde_ter_short_payload_bytes: 120,
      vde_ter_short_ack_ratio: 0.7,
      vde_ter_long_rate_per_vessel_per_min: 0.0,
      vde_ter_long_payload_bytes: 4096,
      vde_ter_s2s_ratio: 0.25,
      vde_sat_ul_short_rate_per_vessel_per_min: 0.0,
      vde_sat_ul_short_payload_bytes: 60,
      vde_sat_ul_short_payload_tiers: [],
      vde_sat_ul_short_ack_ratio: 0.6,
      vde_sat_ul_long_rate_per_vessel_per_min: 0.0,
      vde_sat_ul_long_payload_bytes: 2048,
      vde_sat_dl_long_rate_per_min: 0.0,
      vde_sat_dl_long_payload_bytes: 8192,
      storm_start_slot: 200,
      storm_end_slot: 950,
      storm_msgs_per_vessel: 2,
    },
    sla: {
      min_pdr: 0.9,
      max_avg_latency_s: 15.0,
      max_p95_latency_s: 30.0,
      max_ais_channel_load: 0.5,
    },
    capture_waterfall_frames: null,
    ...overrides,
  };
}

describe("CustomScenarioWorkflow 自定义场景全生命周期与智能联动", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    workbenchStore.reset();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("支持新建/另存为/编辑保存/删除自定义场景，并在启用关闭子系统时自动填充默认业务速率与卫星", async () => {
    const storedCustom = new Map<string, ScenarioConfig>();
    const builtinSummary: ScenarioSummary = {
      id: "open_ocean_sat",
      name: "远洋开阔海域卫星覆盖",
      description: "远洋场景",
      mode: "coupled",
      num_vessels: 120,
      duration_frames: 3,
      active_subsystems: ["ais"],
      source: "builtin",
      updated_at: 1700000000,
    };

    const toSummary = (cfg: ScenarioConfig): ScenarioSummary => ({
      id: cfg.id,
      name: cfg.name,
      description: cfg.description,
      mode: cfg.mode,
      num_vessels: cfg.topology.num_vessels,
      duration_frames: cfg.duration_frames,
      active_subsystems: [
        cfg.ais.enabled ? "ais" : null,
        cfg.asm.enabled ? "asm" : null,
        cfg.vde_ter.enabled ? "vde_ter" : null,
        cfg.vde_sat.enabled ? "vde_sat" : null,
      ].filter(Boolean) as ScenarioSummary["active_subsystems"],
      source: "custom",
      updated_at: Date.now() / 1000,
    });

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/v1/health")) {
        return new Response(
          JSON.stringify({ status: "ok", version: "0.1.0", standards: ["ITU-R M.2092-2"] }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/v1/scenarios") && method === "GET") {
        return new Response(
          JSON.stringify({
            scenarios: [builtinSummary, ...Array.from(storedCustom.values()).map(toSummary)],
            plugins: {
              scheduler: ["fifo", "sjf", "priority_weighted"],
              acm: ["threshold_hysteresis", "fixed_link_id", "sat_threshold_hysteresis"],
              rac_backoff: ["standard_fixed_si", "load_adaptive_mac_si", "sat_load_adaptive_mac_si"],
              propagation: ["maritime_two_ray", "free_space_leo", "log_normal_shadowing"],
              traffic: ["poisson", "periodic", "burst_storm"],
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/v1/scenarios/open_ocean_sat") && method === "GET") {
        return new Response(JSON.stringify(makeOpenOceanScenario()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/scenarios/custom") && method === "POST") {
        const cfg = JSON.parse(String(init?.body)) as ScenarioConfig;
        storedCustom.set(cfg.id, cfg);
        return new Response(JSON.stringify(toSummary(cfg)), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/scenarios/custom/") && method === "PUT") {
        const id = url.split("/").pop()!;
        const cfg = JSON.parse(String(init?.body)) as ScenarioConfig;
        storedCustom.set(id, { ...cfg, id });
        return new Response(JSON.stringify(toSummary({ ...cfg, id })), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/scenarios/custom/") && method === "DELETE") {
        const id = url.split("/").pop()!;
        storedCustom.delete(id);
        return new Response(JSON.stringify({ id, deleted: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.startsWith("/api/v1/scenarios/") && method === "GET") {
        const id = url.split("/").pop()!.split("?")[0];
        const found = storedCustom.get(id);
        if (found) {
          return new Response(JSON.stringify(found), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
      }
      if (url.endsWith("/api/v1/analytics/bounds")) {
        return new Response(
          JSON.stringify({
            ais: { num_channels: 2, total_slots_per_min: 4500, reporting_interval_s: 10, ideal_throughput_kbps: 12.6, max_vessels_no_reuse: 750, sla_load_fraction: 0.5, sla_max_vessels: 375, ratdma_aloha_slots_per_min: 1655, ratdma_per_vessel_slot_cap: 20 },
            asm: { link_id: 4, num_channels: 2, burst_slots: 3, app_payload_bits_per_burst: 864, ideal_throughput_kbps: 21.6, aloha_throughput_kbps: 7.95, channel_load: 0.05, quiet_time_multiplier: 1, single_vessel_max_kbps: 0.14 },
            vde_ter: { link_id: 19, duplex: true, enable_idle_lc_borrowing: false, dc_slots_per_min: 1750, net_payload_bytes_per_slot: 684, unidirectional_throughput_kbps: 159.6, total_throughput_kbps: 319.2, rac_slots_per_min: 300, rac_aloha_msgs_per_min: 110.36 },
            vde_sat: { ul_link_id: 24, dl_long_link_id: 27, dl_short_link_id: 34, rac_link_id: 20, half_duplex: true, dc_slots_per_min: 1260, uplink_throughput_kbps: 51.97, downlink_throughput_kbps: 24.52, rac_slots_per_min: 537, rac_opportunities_per_min: 105, rac_aloha_msgs_per_min: 38.63, rac_15min_per_vessel_limit: 3 },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response("Not Found", { status: 404 });
    }) as typeof fetch;

    render(<WorkbenchPage />);

    // 1. 等待加载完成，看到内置预设区与我的自定义场景区
    await waitFor(() => {
      expect(screen.getByText(/内置预设场景/i)).toBeInTheDocument();
      expect(screen.getByText(/我的自定义场景/i)).toBeInTheDocument();
    });

    // 2. 展开高级协议区，勾选原本关闭的 ASM（到达率为 0）与 VDE-SAT（到达率为 0 且无卫星）
    fireEvent.click(screen.getByRole("button", { name: /子系统与高级协议参数/i }));

    const asmCheckbox = screen.getByLabelText(/ASM（P2）/i);
    fireEvent.click(asmCheckbox);
    expect(workbenchStore.getState().scenario?.asm.enabled).toBe(true);
    expect(workbenchStore.getState().scenario?.traffic.asm_short_rate_per_vessel_per_min).toBeGreaterThan(0);

    const satCheckbox = screen.getByLabelText(/VDE-SAT（P4）/i);
    fireEvent.click(satCheckbox);
    expect(workbenchStore.getState().scenario?.vde_sat.enabled).toBe(true);
    expect(workbenchStore.getState().scenario?.traffic.vde_sat_ul_short_rate_per_vessel_per_min).toBeGreaterThan(0);
    // 智能联动自动补入默认 600 km LEO 卫星并弹出轻提示
    expect(workbenchStore.getState().scenario?.topology.leo_satellites.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/已修改 · 未保存/i)).toBeInTheDocument();

    // 3. 点击“另存为自定义”打开可视化配置编辑器并保存
    fireEvent.click(screen.getByRole("button", { name: /另存为自定义/i }));
    await waitFor(() => {
      expect(screen.getByRole("dialog", { name: /场景可视化配置编辑器/i })).toBeInTheDocument();
    });

    const idInput = screen.getByLabelText(/场景标识 ID/i);
    const nameInput = screen.getByLabelText(/场景名称/i);
    fireEvent.change(idInput, { target: { value: "my_ocean_custom" } });
    fireEvent.change(nameInput, { target: { value: "我的远洋定制场景" } });
    fireEvent.click(screen.getByRole("button", { name: /保存为自定义场景/i }));

    await waitFor(() => {
      expect(storedCustom.has("my_ocean_custom")).toBe(true);
      expect(screen.getAllByText("我的远洋定制场景").length).toBeGreaterThanOrEqual(1);
    });

    // 4. 修改已保存的自定义场景并点击“保存修改”（PUT）
    const vesselsInput = screen.getByLabelText(/船只总数/i);
    fireEvent.change(vesselsInput, { target: { value: "88" } });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /保存修改/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /保存修改/i }));

    await waitFor(() => {
      expect(storedCustom.get("my_ocean_custom")?.topology.num_vessels).toBe(88);
    });

    // 5. 删除自定义场景（DELETE）
    const delBtn = screen.getByRole("button", { name: /删除自定义场景 我的远洋定制场景/i });
    fireEvent.click(delBtn);

    await waitFor(() => {
      expect(storedCustom.has("my_ocean_custom")).toBe(false);
    });
  });
});
