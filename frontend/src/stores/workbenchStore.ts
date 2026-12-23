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
  ScenarioSummary,
  SimulationResult,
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
  scenario: ScenarioConfig | null;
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
    valuesInput: "20, 35, 50, 65",
    seedsInput: "102, 103",
  },
  open_ocean_sat: {
    parameterPath: "topology.num_vessels",
    valuesInput: "60, 120, 200, 300",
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
    scenario: null,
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

  async selectPreset(scenarioId: string): Promise<void> {
    try {
      const cfg = await apiClient.getScenario(scenarioId);
      const presetSweep = DEFAULT_SWEEP_BY_SCENARIO[scenarioId];
      this.setState((prev) => ({
        ...prev,
        selectedScenarioId: scenarioId,
        scenario: cfg,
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
    this.setState((prev) => ({ ...prev, scenario: next, lastError: null }));
    void this.refreshBounds(next);
  }

  applyValidatedScenario(cfg: ScenarioConfig): void {
    this.setState((prev) => ({
      ...prev,
      scenario: cfg,
      selectedScenarioId: cfg.id,
      lastError: null,
    }));
    void this.refreshBounds(cfg);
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
