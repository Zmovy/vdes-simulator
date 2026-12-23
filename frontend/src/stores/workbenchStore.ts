import { useSyncExternalStore } from "react";
import { apiClient, triggerTextDownload } from "../api/client";
import { subscribeJobProgress } from "../api/ws";
import type {
  AnalyticalBoundsSummary,
  ExportFormat,
  HealthResponse,
  JobKind,
  JobStatus,
  PluginCatalog,
  ScenarioConfig,
  ScenarioSource,
  ScenarioSummary,
  SimulationResult,
  SubsystemType,
  SweepFormConfig,
  SweepPointMetrics,
  SweepResult,
  WorkbenchTab,
  WsJobEvent,
} from "../api/types";
import type { ThemeMode } from "../utils/labels";

export interface ActiveJobState {
  jobId: string | null;
  kind: JobKind | null;
  status: JobStatus | "idle";
  progress: number;
  completedRuns: number;
  totalRuns: number;
  error: string | null;
  livePoints: SweepPointMetrics[];
}

export interface WorkbenchState {
  theme: ThemeMode;
  health: HealthResponse | null;
  backendOnline: boolean;
  loadingPresets: boolean;
  presets: ScenarioSummary[];
  plugins: PluginCatalog;
  selectedScenarioId: string | null;
  selectedScenarioSource: ScenarioSource;
  scenario: ScenarioConfig | null;
  savedScenarioSnapshot: ScenarioConfig | null;
  isDirty: boolean;
  toastNotice: string | null;
  bounds: AnalyticalBoundsSummary | null;
  sweepConfig: SweepFormConfig;
  activeTab: WorkbenchTab;
  activeJob: ActiveJobState;
  activeResultKind: JobKind | null;
  simulationResult: SimulationResult | null;
  sweepResult: SweepResult | null;
  markdownReport: string | null;
  lastError: string | null;
}

const THEME_STORAGE_KEY = "vdes-sim-theme";

function readInitialTheme(): ThemeMode {
  if (typeof window === "undefined") return "light";
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // Ignore storage access errors
  }
  return "light";
}

function syncDocumentTheme(theme: ThemeMode): void {
  if (typeof document === "undefined") return;
  document.documentElement.classList.toggle("dark", theme === "dark");
}

function deepCloneScenario(cfg: ScenarioConfig): ScenarioConfig {
  return JSON.parse(JSON.stringify(cfg)) as ScenarioConfig;
}

function scenariosEqual(a: ScenarioConfig | null, b: ScenarioConfig | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

export function createBlankScenarioTemplate(): ScenarioConfig {
  const ts = Math.floor(Date.now() / 1000) % 100000;
  return {
    id: `custom_scenario_${ts}`,
    name: "新建自定义仿真场景",
    description: "基于 ITU-R M.2092-2 & M.1371-6 的自定义海域通信容量场景",
    mode: "coupled",
    standalone_subsystem: null,
    duration_frames: 2,
    seed: 42,
    topology: {
      num_vessels: 50,
      center_lat_deg: 22.3,
      center_lon_deg: 114.2,
      area_radius_nm: 15.0,
      min_distance_nm: 0.5,
      max_distance_nm: 15.0,
      class_a_ratio: 0.65,
      class_b_so_ratio: 0.25,
      class_b_cs_ratio: 0.1,
      speed_min_knots: 4.0,
      speed_max_knots: 16.0,
      anchored_ratio: 0.1,
      turning_ratio: 0.15,
      shore_stations: [
        {
          node_id: 10000,
          mmsi: 4120001,
          name: "ShoreVTS-01",
          lat_deg: 22.3,
          lon_deg: 114.2,
          antenna_height_m: 55.0,
          coverage_radius_nm: 25.0,
          tx_power_w: 12.5,
        },
      ],
      leo_satellites: [],
    },
    phy: {
      per_model: "sigmoid",
      propagation_model: "maritime_two_ray",
      ship_noise_mode: "ship_emi",
      shadowing_std_db: 0.0,
      sat_external_i0_dbw_hz: null,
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
      enable_satellite_uplink: false,
      satellite_uplink_ratio: 1.0,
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
      ais_ratdma_rate_per_vessel_per_min: 0.1,
      asm_short_rate_per_vessel_per_min: 0.5,
      asm_payload_bits: 512,
      asm_addressed_ratio: 0.5,
      vde_ter_short_rate_per_vessel_per_min: 1.0,
      vde_ter_short_payload_bytes: 120,
      vde_ter_short_ack_ratio: 0.7,
      vde_ter_long_rate_per_vessel_per_min: 0.12,
      vde_ter_long_payload_bytes: 4096,
      vde_ter_s2s_ratio: 0.25,
      vde_sat_ul_short_rate_per_vessel_per_min: 0.0,
      vde_sat_ul_short_payload_bytes: 60,
      vde_sat_ul_short_payload_tiers: [60, 240, 480, 800],
      vde_sat_ul_short_ack_ratio: 0.6,
      vde_sat_ul_long_rate_per_vessel_per_min: 0.0,
      vde_sat_ul_long_payload_bytes: 2048,
      vde_sat_dl_long_rate_per_min: 0.0,
      vde_sat_dl_long_payload_bytes: 8192,
      storm_start_slot: 180,
      storm_end_slot: 930,
      storm_msgs_per_vessel: 2,
    },
    sla: {
      min_pdr: 0.92,
      max_avg_latency_s: 5.0,
      max_p95_latency_s: 10.0,
      max_ais_channel_load: 0.5,
    },
    capture_waterfall_frames: null,
  };
}

/**
 * Smart subsystem auto-wiring helper:
 * Enabling a previously disabled subsystem automatically fills sensible positive
 * traffic rates & required infrastructure (default LEO sat / shore station) so users
 * never encounter silent "enabled but 0 traffic" runs.
 */
export function applySmartSubsystemToggle(
  prev: ScenarioConfig,
  subsystem: SubsystemType,
  enabled: boolean
): { next: ScenarioConfig; notice: string | null } {
  const next = deepCloneScenario(prev);
  const hints: string[] = [];

  if (subsystem === "ais") {
    next.ais.enabled = enabled;
    return { next, notice: null };
  }

  if (subsystem === "asm") {
    const wasEnabled = prev.asm.enabled;
    next.asm.enabled = enabled;
    if (enabled && !wasEnabled) {
      if (next.traffic.asm_short_rate_per_vessel_per_min <= 0) {
        next.traffic.asm_short_rate_per_vessel_per_min = 0.5;
        hints.push("自动填充 ASM 默认到达率 0.5 条/船·分");
      }
      if (
        next.topology.shore_stations.length === 0 &&
        next.topology.leo_satellites.length > 0 &&
        !next.asm.enable_satellite_uplink
      ) {
        next.asm.enable_satellite_uplink = true;
        next.asm.default_link_id = 4;
        next.asm.satellite_uplink_ratio = 1.0;
        hints.push("无岸站远洋环境已自动开启 ASM Link ID 4 卫星上行");
      }
    }
  } else if (subsystem === "vde_ter") {
    const wasEnabled = prev.vde_ter.enabled;
    next.vde_ter.enabled = enabled;
    if (enabled && !wasEnabled) {
      if (
        next.traffic.vde_ter_short_rate_per_vessel_per_min <= 0 &&
        next.traffic.vde_ter_long_rate_per_vessel_per_min <= 0
      ) {
        next.traffic.vde_ter_short_rate_per_vessel_per_min = 1.0;
        next.traffic.vde_ter_long_rate_per_vessel_per_min = 0.12;
        hints.push("自动填充 VDE-TER 默认短/长报文到达率");
      }
      if (next.topology.shore_stations.length === 0) {
        next.topology.shore_stations = [
          {
            node_id: 10000,
            mmsi: 4120001,
            name: "AutoShore-VTS",
            lat_deg: next.topology.center_lat_deg,
            lon_deg: next.topology.center_lon_deg,
            antenna_height_m: 55.0,
            coverage_radius_nm: 25.0,
            tx_power_w: 12.5,
          },
        ];
        hints.push("已自动补入默认中心岸站（25 NM 覆盖）");
      }
    }
  } else if (subsystem === "vde_sat") {
    const wasEnabled = prev.vde_sat.enabled;
    next.vde_sat.enabled = enabled;
    if (enabled && !wasEnabled) {
      if (
        next.traffic.vde_sat_ul_short_rate_per_vessel_per_min <= 0 &&
        next.traffic.vde_sat_ul_long_rate_per_vessel_per_min <= 0 &&
        next.traffic.vde_sat_dl_long_rate_per_min <= 0
      ) {
        next.traffic.vde_sat_ul_short_rate_per_vessel_per_min = 0.45;
        next.traffic.vde_sat_ul_short_payload_bytes = 60;
        next.traffic.vde_sat_ul_short_payload_tiers = [60, 240, 480, 800];
        next.traffic.vde_sat_ul_long_rate_per_vessel_per_min = 0.05;
        next.traffic.vde_sat_dl_long_rate_per_min = 1.0;
        next.vde_sat.enable_variable_short_messages = true;
        hints.push("自动填充 VDE-SAT 默认上下行业务速率与变长短消息档位");
      }
      if (next.topology.leo_satellites.length === 0) {
        next.topology.leo_satellites = [
          {
            node_id: 20000,
            sat_id: 1,
            subsatellite_lat_deg: Math.max(-85.0, next.topology.center_lat_deg - 2.5),
            subsatellite_lon_deg: next.topology.center_lon_deg,
            altitude_km: 600.0,
            inclination_deg: 97.8,
            ground_track_bearing_deg: 8.0,
            orbital_speed_kms: 7.56,
            half_duplex: true,
            tx_power_dbw: -7.8,
            min_elevation_deg: 5.0,
          },
        ];
        hints.push("已自动补入默认 600 km LEO 卫星轨道配置");
      }
    }
  }

  const notice =
    hints.length > 0 ? `智能联动：${hints.join("；")}（可在完整编辑器中微调）。` : null;
  return { next, notice };
}

const DEFAULT_PLUGINS: PluginCatalog = {
  scheduler: ["fifo", "sjf", "priority_weighted"],
  acm: ["threshold_hysteresis", "fixed_link_id", "sat_threshold_hysteresis"],
  rac_backoff: ["standard_fixed_si", "load_adaptive_mac_si", "sat_load_adaptive_mac_si"],
  propagation: ["maritime_two_ray", "free_space_leo", "log_normal_shadowing"],
  traffic: ["poisson", "periodic", "burst_storm"],
};

const DEFAULT_SWEEP_BY_SCENARIO: Record<string, SweepFormConfig> = {
  port_dense: {
    parameterPath: "topology.num_vessels",
    valuesInput: "40, 80, 120, 180",
    seedsInput: "42, 43",
  },
  coastal_transition: {
    parameterPath: "topology.max_distance_nm",
    valuesInput: "20, 28, 36, 44",
    seedsInput: "102, 103",
  },
  open_ocean_sat: {
    parameterPath: "topology.num_vessels",
    valuesInput: "60, 120, 180, 240",
    seedsInput: "2026, 2027",
  },
  emergency_storm: {
    parameterPath: "traffic.storm_msgs_per_vessel",
    valuesInput: "1, 2, 3, 4",
    seedsInput: "911, 912",
  },
};

function createInitialState(theme: ThemeMode = readInitialTheme()): WorkbenchState {
  syncDocumentTheme(theme);
  return {
    theme,
    health: null,
    backendOnline: false,
    loadingPresets: false,
    presets: [],
    plugins: DEFAULT_PLUGINS,
    selectedScenarioId: null,
    selectedScenarioSource: "builtin",
    scenario: null,
    savedScenarioSnapshot: null,
    isDirty: false,
    toastNotice: null,
    bounds: null,
    sweepConfig: {
      parameterPath: "topology.num_vessels",
      valuesInput: "40, 80, 120, 180",
      seedsInput: "42, 43",
    },
    activeTab: "capacity",
    activeJob: {
      jobId: null,
      kind: null,
      status: "idle",
      progress: 0,
      completedRuns: 0,
      totalRuns: 0,
      error: null,
      livePoints: [],
    },
    activeResultKind: null,
    simulationResult: null,
    sweepResult: null,
    markdownReport: null,
    lastError: null,
  };
}

export function parseSweepValues(raw: string): Array<number | boolean | string> {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s.length > 0)
    .map((token) => {
      if (token === "true") return true;
      if (token === "false") return false;
      const num = Number(token);
      return Number.isFinite(num) ? num : token;
    });
}

export function parseSweepSeeds(raw: string): number[] {
  const seeds = raw
    .split(",")
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isInteger(n));
  return seeds.length > 0 ? seeds : [42, 43];
}

type Listener = () => void;

class WorkbenchStore {
  private state: WorkbenchState = createInitialState();
  private listeners: Set<Listener> = new Set();
  private activeSocket: { close: () => void } | null = null;
  private boundsRequestSeq = 0;

  getState = (): WorkbenchState => this.state;

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  private setState(updater: (prev: WorkbenchState) => WorkbenchState): void {
    this.state = updater(this.state);
    for (const listener of this.listeners) {
      listener();
    }
  }

  reset(): void {
    this.activeSocket?.close();
    this.activeSocket = null;
    this.boundsRequestSeq = 0;
    this.state = createInitialState("light");
    for (const listener of this.listeners) {
      listener();
    }
  }

  setTheme(theme: ThemeMode): void {
    syncDocumentTheme(theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage access errors
    }
    this.setState((prev) => ({ ...prev, theme }));
  }

  toggleTheme(): void {
    this.setTheme(this.state.theme === "light" ? "dark" : "light");
  }

  dismissNotice(): void {
    this.setState((prev) => ({ ...prev, toastNotice: null }));
  }

  setActiveTab(tab: WorkbenchTab): void {
    this.setState((prev) => ({ ...prev, activeTab: tab }));
    if (tab === "report" && this.state.activeJob.jobId && !this.state.markdownReport) {
      void this.loadMarkdownReport();
    }
  }

  updateSweepConfig(patch: Partial<SweepFormConfig>): void {
    this.setState((prev) => ({
      ...prev,
      sweepConfig: { ...prev.sweepConfig, ...patch },
    }));
  }

  async bootstrap(signal?: { cancelled: boolean }): Promise<void> {
    if (signal?.cancelled) return;
    this.setState((prev) => ({ ...prev, loadingPresets: true, lastError: null }));
    try {
      const [health, listResp] = await Promise.all([
        apiClient.getHealth(),
        apiClient.listScenarios(),
      ]);
      if (signal?.cancelled) return;
      this.setState((prev) => ({
        ...prev,
        health,
        backendOnline: health.status === "ok",
        presets: listResp.scenarios,
        plugins: { ...DEFAULT_PLUGINS, ...listResp.plugins },
        loadingPresets: false,
      }));
      if (listResp.scenarios.length > 0 && !signal?.cancelled) {
        await this.selectPreset(listResp.scenarios[0].id);
      }
    } catch (err) {
      if (signal?.cancelled) return;
      this.setState((prev) => ({
        ...prev,
        backendOnline: false,
        loadingPresets: false,
        lastError: err instanceof Error ? err.message : String(err),
      }));
    }
  }

  async refreshScenarioList(): Promise<void> {
    try {
      const listResp = await apiClient.listScenarios();
      this.setState((prev) => ({
        ...prev,
        presets: listResp.scenarios,
        plugins: { ...DEFAULT_PLUGINS, ...listResp.plugins },
      }));
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
    }
  }

  async selectPreset(scenarioId: string): Promise<void> {
    try {
      const cfg = await apiClient.getScenario(scenarioId);
      const presetSweep = DEFAULT_SWEEP_BY_SCENARIO[scenarioId];
      const summary = this.state.presets.find((p) => p.id === scenarioId);
      const source: ScenarioSource = summary?.source ?? "builtin";
      const snap = deepCloneScenario(cfg);
      this.setState((prev) => ({
        ...prev,
        selectedScenarioId: scenarioId,
        selectedScenarioSource: source,
        scenario: cfg,
        savedScenarioSnapshot: snap,
        isDirty: false,
        toastNotice: null,
        sweepConfig: presetSweep ?? prev.sweepConfig,
        lastError: null,
      }));
      await this.refreshBounds(cfg);
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
    }
  }

  updateScenario(updater: (prev: ScenarioConfig) => ScenarioConfig): void {
    const current = this.state.scenario;
    if (!current) return;
    const next = updater(current);
    const dirty = !scenariosEqual(next, this.state.savedScenarioSnapshot);
    this.setState((prev) => ({
      ...prev,
      scenario: next,
      isDirty: dirty,
      lastError: null,
    }));
    void this.refreshBounds(next);
  }

  toggleSubsystemWithSmartDefaults(subsystem: SubsystemType, enabled: boolean): void {
    const current = this.state.scenario;
    if (!current) return;
    const { next, notice } = applySmartSubsystemToggle(current, subsystem, enabled);
    const dirty = !scenariosEqual(next, this.state.savedScenarioSnapshot);
    this.setState((prev) => ({
      ...prev,
      scenario: next,
      isDirty: dirty,
      toastNotice: notice ?? prev.toastNotice,
      lastError: null,
    }));
    void this.refreshBounds(next);
  }

  revertScenarioChanges(): void {
    const snap = this.state.savedScenarioSnapshot;
    if (!snap) return;
    const restored = deepCloneScenario(snap);
    this.setState((prev) => ({
      ...prev,
      scenario: restored,
      isDirty: false,
      toastNotice: "已还原为最近保存的场景配置。",
      lastError: null,
    }));
    void this.refreshBounds(restored);
  }

  applyValidatedScenario(cfg: ScenarioConfig): void {
    const dirty = !scenariosEqual(cfg, this.state.savedScenarioSnapshot);
    this.setState((prev) => ({
      ...prev,
      scenario: cfg,
      isDirty: dirty,
      lastError: null,
    }));
    void this.refreshBounds(cfg);
  }

  async saveNewCustomScenario(cfg: ScenarioConfig, overwrite = false): Promise<boolean> {
    try {
      await apiClient.createCustomScenario(cfg, overwrite);
      await this.refreshScenarioList();
      const snap = deepCloneScenario(cfg);
      this.setState((prev) => ({
        ...prev,
        selectedScenarioId: cfg.id,
        selectedScenarioSource: "custom",
        scenario: cfg,
        savedScenarioSnapshot: snap,
        isDirty: false,
        toastNotice: `自定义场景「${cfg.name}」已保存。`,
        lastError: null,
      }));
      await this.refreshBounds(cfg);
      return true;
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
      return false;
    }
  }

  async saveCurrentCustomScenario(cfgOverride?: ScenarioConfig): Promise<boolean> {
    const cfg = cfgOverride ?? this.state.scenario;
    if (!cfg) return false;
    try {
      await apiClient.updateCustomScenario(cfg.id, cfg);
      await this.refreshScenarioList();
      const snap = deepCloneScenario(cfg);
      this.setState((prev) => ({
        ...prev,
        selectedScenarioId: cfg.id,
        selectedScenarioSource: "custom",
        scenario: cfg,
        savedScenarioSnapshot: snap,
        isDirty: false,
        toastNotice: `已保存对自定义场景「${cfg.name}」的修改。`,
        lastError: null,
      }));
      await this.refreshBounds(cfg);
      return true;
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
      return false;
    }
  }

  async deleteCustomScenario(scenarioId: string): Promise<boolean> {
    try {
      await apiClient.deleteCustomScenario(scenarioId);
      await this.refreshScenarioList();
      this.setState((prev) => ({
        ...prev,
        toastNotice: `已删除自定义场景（${scenarioId}）。`,
        lastError: null,
      }));
      if (this.state.selectedScenarioId === scenarioId) {
        const fallback = this.state.presets[0];
        if (fallback) {
          await this.selectPreset(fallback.id);
        }
      }
      return true;
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
      return false;
    }
  }

  async refreshBounds(cfgOverride?: ScenarioConfig): Promise<void> {
    const cfg = cfgOverride ?? this.state.scenario;
    if (!cfg) return;
    const seq = ++this.boundsRequestSeq;
    try {
      const bounds = await apiClient.computeBounds(cfg);
      if (seq === this.boundsRequestSeq) {
        this.setState((prev) => ({ ...prev, bounds }));
      }
    } catch {
      // Non-fatal: keep previous bounds visible
    }
  }

  async runSimulation(): Promise<void> {
    const cfg = this.state.scenario;
    if (!cfg) return;
    this.activeSocket?.close();
    this.setState((prev) => ({
      ...prev,
      lastError: null,
      markdownReport: null,
      activeJob: {
        jobId: null,
        kind: "simulation",
        status: "queued",
        progress: 0,
        completedRuns: 0,
        totalRuns: 1,
        error: null,
        livePoints: [],
      },
    }));

    try {
      const resp = await apiClient.runSimulation(cfg);
      this.setState((prev) => ({
        ...prev,
        activeJob: {
          ...prev.activeJob,
          jobId: resp.job_id,
          status: resp.status,
          totalRuns: 1,
        },
      }));
      this.attachJobSocket(resp.job_id, "simulation");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this.setState((prev) => ({
        ...prev,
        lastError: msg,
        activeJob: { ...prev.activeJob, status: "failed", error: msg },
      }));
    }
  }

  async runSweep(): Promise<void> {
    const cfg = this.state.scenario;
    if (!cfg) return;
    const values = parseSweepValues(this.state.sweepConfig.valuesInput);
    const seeds = parseSweepSeeds(this.state.sweepConfig.seedsInput);
    if (values.length === 0) {
      this.setState((prev) => ({
        ...prev,
        lastError: "扫描取值列表不能为空，请输入至少一个数值（逗号分隔）。",
      }));
      return;
    }

    this.activeSocket?.close();
    this.setState((prev) => ({
      ...prev,
      lastError: null,
      markdownReport: null,
      activeJob: {
        jobId: null,
        kind: "sweep",
        status: "queued",
        progress: 0,
        completedRuns: 0,
        totalRuns: values.length * seeds.length,
        error: null,
        livePoints: [],
      },
    }));

    try {
      const resp = await apiClient.runSweep({
        base_scenario: cfg,
        parameter_path: this.state.sweepConfig.parameterPath,
        values,
        seeds,
        sla: cfg.sla,
      });
      this.setState((prev) => ({
        ...prev,
        activeJob: {
          ...prev.activeJob,
          jobId: resp.job_id,
          status: resp.status,
          totalRuns: resp.total_runs,
        },
      }));
      this.attachJobSocket(resp.job_id, "sweep");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this.setState((prev) => ({
        ...prev,
        lastError: msg,
        activeJob: { ...prev.activeJob, status: "failed", error: msg },
      }));
    }
  }

  private attachJobSocket(jobId: string, kind: JobKind): void {
    this.activeSocket = subscribeJobProgress(jobId, {
      onEvent: (ev: WsJobEvent) => {
        if (ev.type === "progress") {
          this.setState((prev) => ({
            ...prev,
            activeJob: {
              ...prev.activeJob,
              status: "running",
              progress: ev.progress ?? prev.activeJob.progress,
              completedRuns: ev.completed_runs ?? prev.activeJob.completedRuns,
              totalRuns: ev.total_runs ?? prev.activeJob.totalRuns,
            },
          }));
        } else if (ev.type === "point_done" && ev.point) {
          const pt = ev.point;
          this.setState((prev) => ({
            ...prev,
            activeJob: {
              ...prev.activeJob,
              status: "running",
              livePoints: [...prev.activeJob.livePoints, pt],
            },
          }));
        } else if (ev.type === "completed") {
          this.activeSocket?.close();
          this.activeSocket = null;
          void this.fetchCompletedJob(jobId, kind);
        } else if (ev.type === "cancelled") {
          this.activeSocket?.close();
          this.activeSocket = null;
          this.setState((prev) => ({
            ...prev,
            activeJob: { ...prev.activeJob, status: "cancelled" },
          }));
        } else if (ev.type === "error") {
          this.activeSocket?.close();
          this.activeSocket = null;
          this.setState((prev) => ({
            ...prev,
            lastError: ev.error ?? "仿真任务执行失败",
            activeJob: {
              ...prev.activeJob,
              status: "failed",
              error: ev.error ?? "仿真任务执行失败",
            },
          }));
        }
      },
      onError: () => {
        void this.fetchCompletedJob(jobId, kind);
      },
    });
  }

  private async fetchCompletedJob(jobId: string, kind: JobKind): Promise<void> {
    try {
      const record = await apiClient.getJob(jobId);
      if (record.status === "completed" && record.result) {
        this.setState((prev) => ({
          ...prev,
          activeResultKind: kind,
          activeJob: {
            ...prev.activeJob,
            status: "completed",
            progress: 1.0,
            completedRuns: record.completed_runs,
            totalRuns: record.total_runs,
          },
          simulationResult:
            kind === "simulation"
              ? (record.result as SimulationResult)
              : prev.simulationResult,
          sweepResult:
            kind === "sweep" ? (record.result as SweepResult) : prev.sweepResult,
          markdownReport: null,
        }));
      } else {
        this.setState((prev) => ({
          ...prev,
          activeJob: {
            ...prev.activeJob,
            status: record.status,
            progress: record.progress,
            completedRuns: record.completed_runs,
            totalRuns: record.total_runs,
            error: record.error,
          },
        }));
      }
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
    }
  }

  async cancelActiveJob(): Promise<void> {
    const jobId = this.state.activeJob.jobId;
    if (!jobId) return;
    try {
      await apiClient.cancelJob(jobId);
      this.activeSocket?.close();
      this.activeSocket = null;
      this.setState((prev) => ({
        ...prev,
        activeJob: { ...prev.activeJob, status: "cancelled" },
      }));
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
    }
  }

  async loadMarkdownReport(): Promise<void> {
    const jobId = this.state.activeJob.jobId;
    if (!jobId) return;
    try {
      const md = await apiClient.fetchJobExportText(jobId, "markdown");
      this.setState((prev) => ({ ...prev, markdownReport: md }));
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
    }
  }

  async exportJob(format: ExportFormat): Promise<void> {
    const jobId = this.state.activeJob.jobId;
    if (!jobId) return;
    try {
      const content = await apiClient.fetchJobExportText(jobId, format);
      const ext = format === "markdown" ? "md" : format;
      const mime =
        format === "csv"
          ? "text/csv;charset=utf-8"
          : format === "markdown"
            ? "text/markdown;charset=utf-8"
            : "application/json;charset=utf-8";
      triggerTextDownload(content, `vdes_${jobId}.${ext}`, mime);
      if (format === "markdown") {
        this.setState((prev) => ({ ...prev, markdownReport: content }));
      }
    } catch (err) {
      this.setState((prev) => ({
        ...prev,
        lastError: err instanceof Error ? err.message : String(err),
      }));
    }
  }
}

export const workbenchStore = new WorkbenchStore();

export function useWorkbenchState(): WorkbenchState {
  return useSyncExternalStore(workbenchStore.subscribe, workbenchStore.getState);
}
