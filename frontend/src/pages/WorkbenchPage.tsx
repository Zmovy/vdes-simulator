import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { ScenarioConfig, WorkbenchTab } from "../api/types";
import { CapacityDualTrackChart } from "../charts/CapacityDualTrackChart";
import { DiagnosticsCharts } from "../charts/DiagnosticsCharts";
import { EfficiencyLossChart } from "../charts/EfficiencyLossChart";
import { LatencyCdfChart } from "../charts/LatencyCdfChart";
import { SlotWaterfallChart } from "../charts/SlotWaterfallChart";
import { ExportBar } from "../components/ExportBar";
import { HeaderBar } from "../components/HeaderBar";
import {
  ScenarioEditorModal,
  type ScenarioEditorMode,
} from "../components/ScenarioEditorModal";
import { ScenarioPanel } from "../components/ScenarioPanel";
import { YamlModal } from "../components/YamlModal";
import {
  createBlankScenarioTemplate,
  useWorkbenchState,
  workbenchStore,
} from "../stores/workbenchStore";
import { SUBSYSTEM_LABELS } from "../utils/labels";

const TABS: Array<{ id: WorkbenchTab; label: string }> = [
  { id: "capacity", label: "容量极限双轨对比" },
  { id: "waterfall", label: "2250 时隙瀑布图" },
  { id: "diagnostics", label: "子系统协议诊断" },
  { id: "report", label: "实验报告与数据导出" },
];

export function WorkbenchPage() {
  const state = useWorkbenchState();
  const [yamlModalOpen, setYamlModalOpen] = useState(false);
  const [yamlInitialText, setYamlInitialText] = useState("");
  const [editorOpen, setEditorOpen] = useState(false);
  const [editorMode, setEditorMode] = useState<ScenarioEditorMode>("edit_builtin");
  const [editorSeedScenario, setEditorSeedScenario] = useState<ScenarioConfig | null>(null);
  const [showRawJson, setShowRawJson] = useState(false);

  useEffect(() => {
    const token = { cancelled: false };
    void workbenchStore.bootstrap(token);
    return () => {
      token.cancelled = true;
    };
  }, []);

  const isRunning =
    state.activeJob.status === "queued" || state.activeJob.status === "running";

  const handleOpenYamlModal = async () => {
    if (!state.scenario) return;
    if (state.isDirty) {
      setYamlInitialText(JSON.stringify(state.scenario, null, 2));
      setYamlModalOpen(true);
      return;
    }
    try {
      const yamlText = await apiClient.getScenarioYaml(state.scenario.id);
      setYamlInitialText(yamlText);
    } catch {
      setYamlInitialText(JSON.stringify(state.scenario, null, 2));
    }
    setYamlModalOpen(true);
  };

  const handleOpenCreateScenario = () => {
    setEditorSeedScenario(createBlankScenarioTemplate());
    setEditorMode("create");
    setEditorOpen(true);
  };

  const handleOpenVisualEditor = () => {
    if (!state.scenario) return;
    setEditorSeedScenario(state.scenario);
    setEditorMode(state.selectedScenarioSource === "custom" ? "edit_custom" : "edit_builtin");
    setEditorOpen(true);
  };

  const handleOpenSaveAsCustom = () => {
    if (!state.scenario) return;
    setEditorSeedScenario(state.scenario);
    setEditorMode("save_as");
    setEditorOpen(true);
  };

  // Show the most recently completed experiment type cleanly
  const showingSweep =
    state.activeResultKind === "sweep"
      ? Boolean(state.sweepResult)
      : !state.simulationResult && Boolean(state.sweepResult);

  const displayedSweep = showingSweep ? state.sweepResult : null;
  const displayedSim = showingSweep ? null : state.simulationResult;

  const activeAttribution = showingSweep
    ? (state.sweepResult?.representative_attribution ?? null)
    : (state.simulationResult?.efficiency_attribution ??
      state.sweepResult?.representative_attribution ??
      null);

  const activeLatencyCdf = showingSweep
    ? (state.sweepResult?.representative_latency_cdf ?? [])
    : (state.simulationResult?.latency_cdf ?? state.sweepResult?.representative_latency_cdf ?? []);

  const activeWaterfall = showingSweep
    ? (state.sweepResult?.representative_waterfall ?? state.simulationResult?.waterfall ?? null)
    : (state.simulationResult?.waterfall ?? state.sweepResult?.representative_waterfall ?? null);

  const canExport = Boolean(
    state.activeJob.jobId && state.activeJob.status === "completed"
  );

  const enabledSubsystems = state.scenario
    ? state.scenario.mode === "standalone" && state.scenario.standalone_subsystem
      ? [state.scenario.standalone_subsystem]
      : ([
          state.scenario.ais.enabled ? "ais" : null,
          state.scenario.asm.enabled ? "asm" : null,
          state.scenario.vde_ter.enabled ? "vde_ter" : null,
          state.scenario.vde_sat.enabled ? "vde_sat" : null,
        ].filter(Boolean) as string[])
    : [];

  const sla = state.scenario?.sla;
  const sim = displayedSim;
  const pdrAlert = Boolean(sim && sla && sim.overall.pdr < sla.min_pdr);
  const latencyAlert = Boolean(sim && sla && sim.overall.latency_p95_s > sla.max_p95_latency_s);
  const aisLoadAlert = Boolean(
    sim && sla && sim.overall.ais_channel_load > sla.max_ais_channel_load
  );
  const aisLoadWarn = Boolean(
    sim &&
      sla &&
      !aisLoadAlert &&
      sim.overall.ais_channel_load >= sla.max_ais_channel_load * 0.8
  );
  const arbitrationWarn = Boolean(
    sim && (sim.overall.preempted_count > 0 || sim.overall.self_interference_blocked_count > 0)
  );

  return (
    <div className="min-h-screen bg-canvas-light dark:bg-canvas-dark text-slate-900 dark:text-slate-100 flex flex-col">
      <HeaderBar
        backendOnline={state.backendOnline}
        version={state.health?.version ?? null}
        theme={state.theme}
        activeJob={state.activeJob}
        onToggleTheme={() => workbenchStore.toggleTheme()}
        onCancelJob={() => void workbenchStore.cancelActiveJob()}
        onExport={(fmt) => void workbenchStore.exportJob(fmt)}
      />

      {state.toastNotice && (
        <div className="bg-blue-50 dark:bg-blue-500/10 border-b border-blue-200 dark:border-blue-500/30 px-5 py-2 text-xs text-blue-800 dark:text-blue-200 flex items-center justify-between gap-3">
          <span>{state.toastNotice}</span>
          <button
            type="button"
            onClick={() => workbenchStore.dismissNotice()}
            className="text-[11px] font-medium underline shrink-0"
          >
            关闭
          </button>
        </div>
      )}

      {state.lastError && (
        <div className="bg-red-50 dark:bg-red-500/10 border-b border-red-200 dark:border-red-500/30 px-5 py-2 text-xs text-red-700 dark:text-red-300 flex items-center justify-between">
          <span>提示：{state.lastError}</span>
        </div>
      )}

      <div className="flex-1 flex flex-col lg:flex-row min-h-0">
        <ScenarioPanel
          presets={state.presets}
          selectedScenarioId={state.selectedScenarioId}
          selectedScenarioSource={state.selectedScenarioSource}
          scenario={state.scenario}
          isDirty={state.isDirty}
          plugins={state.plugins}
          bounds={state.bounds}
          sweepConfig={state.sweepConfig}
          isRunning={isRunning}
          onSelectPreset={(id) => void workbenchStore.selectPreset(id)}
          onUpdateScenario={(updater) => workbenchStore.updateScenario(updater)}
          onToggleSubsystem={(sub, enabled) =>
            workbenchStore.toggleSubsystemWithSmartDefaults(sub, enabled)
          }
          onUpdateSweepConfig={(patch) => workbenchStore.updateSweepConfig(patch)}
          onRunSimulation={() => void workbenchStore.runSimulation()}
          onRunSweep={() => void workbenchStore.runSweep()}
          onOpenYamlModal={() => void handleOpenYamlModal()}
          onOpenCreateScenario={handleOpenCreateScenario}
          onOpenVisualEditor={handleOpenVisualEditor}
          onOpenSaveAsCustom={handleOpenSaveAsCustom}
          onSaveCustomChanges={() => void workbenchStore.saveCurrentCustomScenario()}
          onRevertChanges={() => workbenchStore.revertScenarioChanges()}
          onDeleteCustomScenario={(id) => void workbenchStore.deleteCustomScenario(id)}
        />

        <main className="flex-1 min-w-0 flex flex-col overflow-y-auto">
          {/* Active Experiment Context Summary Bar */}
          {state.scenario && (
            <div className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/90 dark:bg-subtle-dark/50 px-5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-2 min-w-0">
                <span className="font-semibold text-slate-900 dark:text-slate-100 truncate">
                  {state.scenario.name}
                </span>
                {state.selectedScenarioSource === "custom" && (
                  <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-medium bg-teal-50 dark:bg-teal-500/15 text-teal-700 dark:text-teal-300 border border-teal-200/80 dark:border-teal-500/30">
                    自定义
                  </span>
                )}
                {state.isDirty && (
                  <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-50 dark:bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-200/80 dark:border-amber-500/30">
                    未保存
                  </span>
                )}
                <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-medium bg-blue-50 dark:bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-200/80 dark:border-blue-500/30">
                  {state.scenario.mode === "coupled"
                    ? "全栈耦合模式"
                    : `单子系统独立 · ${
                        SUBSYSTEM_LABELS[state.scenario.standalone_subsystem ?? "ais"] ?? "AIS"
                      }`}
                </span>
                <span className="text-slate-500 dark:text-slate-400 tabular-nums">
                  {state.scenario.topology.num_vessels} 艘船 · {state.scenario.duration_frames}{" "}
                  分钟（{state.scenario.duration_frames * 2250} 时隙）· 种子 {state.scenario.seed}
                </span>
                <span className="hidden xl:inline-flex items-center gap-1">
                  {enabledSubsystems.map((sub) => (
                    <span
                      key={sub}
                      className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-white dark:bg-surface-dark text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700"
                    >
                      {SUBSYSTEM_LABELS[sub] ?? sub}
                    </span>
                  ))}
                </span>
              </div>

              <div className="text-[11px] text-slate-500 dark:text-slate-400 shrink-0 tabular-nums">
                {showingSweep && state.sweepResult
                  ? `当前视图：扫参分析（${state.sweepResult.total_runs} 次运行）`
                  : sim
                    ? `当前视图：单次仿真（${sim.num_vessels} 艘 · 种子 ${sim.seed}）`
                    : "当前视图：等待启动仿真"}
              </div>
            </div>
          )}

          {/* Tab Strip */}
          <nav
            className="border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark px-5 flex items-center gap-1 overflow-x-auto"
            aria-label="分析视图切换"
          >
            {TABS.map((tab) => {
              const active = state.activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => workbenchStore.setActiveTab(tab.id)}
                  className={`px-3.5 py-3 text-xs font-medium border-b-2 transition-colors whitespace-nowrap ${
                    active
                      ? "border-blue-600 dark:border-blue-400 text-blue-700 dark:text-blue-300"
                      : "border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </nav>

          {/* Main Tab Content */}
          <div className="p-5 space-y-4 flex-1">
            {state.activeTab === "capacity" && (
              <>
                {/* Restrained Single-Run Headline KPI Strip */}
                {sim && (
                  <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                    <div
                      title="所有启用子系统成功解码并交付应用层的总有效数据速率"
                      className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
                    >
                      <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                        综合有效吞吐量
                      </div>
                      <div className="text-lg font-mono font-semibold text-slate-900 dark:text-slate-100 mt-1 tabular-nums">
                        {sim.overall.throughput_kbps.toFixed(2)}{" "}
                        <span className="text-xs font-normal text-slate-500">kbps</span>
                      </div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-1 tabular-nums">
                        理论效率 {(sim.efficiency_attribution.efficiency_ratio * 100).toFixed(1)}%
                      </div>
                    </div>

                    <div
                      title="成功接收并正确解码的数据突发占总发送尝试的比例"
                      className={`rounded-xl border bg-white dark:bg-surface-dark px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)] ${
                        pdrAlert
                          ? "border-red-300 dark:border-red-500/50"
                          : "border-slate-200 dark:border-slate-800"
                      }`}
                    >
                      <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                        分组投递率 (PDR)
                      </div>
                      <div
                        className={`text-lg font-mono font-semibold mt-1 tabular-nums ${
                          pdrAlert
                            ? "text-red-600 dark:text-red-400"
                            : "text-slate-900 dark:text-slate-100"
                        }`}
                      >
                        {(sim.overall.pdr * 100).toFixed(2)}%
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-1 text-[11px] tabular-nums">
                        <span className="text-slate-500 dark:text-slate-400">
                          SLA 要求 ≥ {sla ? (sla.min_pdr * 100).toFixed(0) : "95"}%
                        </span>
                        {pdrAlert && (
                          <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-red-50 dark:bg-red-500/15 text-red-700 dark:text-red-300 whitespace-nowrap shrink-0">
                            低于门限
                          </span>
                        )}
                      </div>
                    </div>

                    <div
                      title="消息从产生到成功接收的平均端到端时延与 95% 分位尾时延"
                      className={`rounded-xl border bg-white dark:bg-surface-dark px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)] ${
                        latencyAlert
                          ? "border-red-300 dark:border-red-500/50"
                          : "border-slate-200 dark:border-slate-800"
                      }`}
                    >
                      <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                        端到端时延 (均值 / P95)
                      </div>
                      <div
                        className={`text-lg font-mono font-semibold mt-1 tabular-nums ${
                          latencyAlert
                            ? "text-red-600 dark:text-red-400"
                            : "text-slate-900 dark:text-slate-100"
                        }`}
                      >
                        {sim.overall.latency_avg_s.toFixed(2)}s{" "}
                        <span className="text-slate-400 font-normal">/</span>{" "}
                        {sim.overall.latency_p95_s.toFixed(2)}s
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-1 text-[11px] tabular-nums">
                        <span className="text-slate-500 dark:text-slate-400">
                          P95 门限 ≤ {sla ? sla.max_p95_latency_s : 10} s
                        </span>
                        {latencyAlert && (
                          <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-red-50 dark:bg-red-500/15 text-red-700 dark:text-red-300 whitespace-nowrap shrink-0">
                            超时
                          </span>
                        )}
                      </div>
                    </div>

                    <div
                      title="AIS1 与 AIS2 双信道平均时隙占用率，ITU 标准建议不超过 50% 安全红线"
                      className={`rounded-xl border bg-white dark:bg-surface-dark px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)] ${
                        aisLoadAlert
                          ? "border-red-300 dark:border-red-500/50"
                          : aisLoadWarn
                            ? "border-amber-300 dark:border-amber-500/50"
                            : "border-slate-200 dark:border-slate-800"
                      }`}
                    >
                      <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                        AIS 信道负载
                      </div>
                      <div
                        className={`text-lg font-mono font-semibold mt-1 tabular-nums ${
                          aisLoadAlert
                            ? "text-red-600 dark:text-red-400"
                            : aisLoadWarn
                              ? "text-amber-700 dark:text-amber-400"
                              : "text-slate-900 dark:text-slate-100"
                        }`}
                      >
                        {(sim.overall.ais_channel_load * 100).toFixed(2)}%
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-1 text-[11px] tabular-nums">
                        <span className="text-slate-500 dark:text-slate-400">
                          安全红线 {sla ? (sla.max_ais_channel_load * 100).toFixed(0) : "50"}%
                        </span>
                        {aisLoadAlert ? (
                          <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-red-50 dark:bg-red-500/15 text-red-700 dark:text-red-300 whitespace-nowrap shrink-0">
                            超红线
                          </span>
                        ) : aisLoadWarn ? (
                          <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-500/15 text-amber-700 dark:text-amber-300 whitespace-nowrap shrink-0">
                            接近警戒
                          </span>
                        ) : null}
                      </div>
                    </div>

                    <div
                      title="船载多模终端高优先级 P1>P4 抢占次数 / 共址半双工发射导致的自干扰接收阻塞次数"
                      className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
                    >
                      <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                        跨系统抢占 / 自干扰丢包
                      </div>
                      <div
                        className={`text-lg font-mono font-semibold mt-1 tabular-nums ${
                          arbitrationWarn
                            ? "text-amber-700 dark:text-amber-400"
                            : "text-slate-900 dark:text-slate-100"
                        }`}
                      >
                        {sim.overall.preempted_count}{" "}
                        <span className="text-slate-400 font-normal">/</span>{" "}
                        {sim.overall.self_interference_blocked_count}
                      </div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                        多模共存仲裁统计（次）
                      </div>
                    </div>
                  </div>
                )}

                <CapacityDualTrackChart
                  sweepResult={displayedSweep}
                  simulationResult={displayedSim}
                  livePoints={state.activeJob.livePoints}
                  theme={state.theme}
                />

                <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                  <LatencyCdfChart
                    points={activeLatencyCdf}
                    p50Override={sim ? sim.overall.latency_p50_s : null}
                    p95Override={sim ? sim.overall.latency_p95_s : null}
                    theme={state.theme}
                  />
                  <EfficiencyLossChart attribution={activeAttribution} theme={state.theme} />
                </div>
              </>
            )}

            {state.activeTab === "waterfall" && (
              <SlotWaterfallChart waterfall={activeWaterfall} theme={state.theme} />
            )}

            {state.activeTab === "diagnostics" && (
              <DiagnosticsCharts
                diagnostics={state.simulationResult?.diagnostics ?? null}
                theme={state.theme}
              />
            )}

            {state.activeTab === "report" && (
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)] space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                      自动化实验报告与原始数据导出
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      由仿真引擎基于真实运行结果自动生成，支持在线预览或导出为 Markdown / CSV /
                      JSON 文件
                    </p>
                  </div>
                  <div className="flex items-center gap-3 flex-wrap">
                    <button
                      type="button"
                      disabled={!canExport}
                      onClick={() => setShowRawJson((v) => !v)}
                      className="px-3 py-1 text-xs font-medium rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-subtle-dark text-slate-700 dark:text-slate-200 hover:border-blue-500 hover:text-blue-600 dark:hover:text-blue-300 disabled:opacity-40"
                    >
                      {showRawJson ? "查看 Markdown 报告" : "查看原始 JSON 数据"}
                    </button>
                    <ExportBar
                      disabled={!canExport}
                      onExport={(fmt) => void workbenchStore.exportJob(fmt)}
                    />
                  </div>
                </div>

                {!canExport ? (
                  <div className="rounded-lg border border-dashed border-slate-300 dark:border-slate-700 p-8 text-center text-xs text-slate-500 dark:text-slate-400">
                    完成一次单次仿真或扫参分析后，即可在此预览自动化工程报告并导出数据文件。
                  </div>
                ) : showRawJson ? (
                  <pre className="rounded-lg bg-slate-50 dark:bg-canvas-dark border border-slate-200 dark:border-slate-800 p-4 text-[11px] font-mono text-slate-800 dark:text-slate-200 overflow-x-auto max-h-[540px] leading-relaxed">
                    {JSON.stringify(
                      showingSweep ? state.sweepResult : (state.simulationResult ?? state.sweepResult),
                      null,
                      2
                    )}
                  </pre>
                ) : (
                  <pre className="rounded-lg bg-slate-50 dark:bg-canvas-dark border border-slate-200 dark:border-slate-800 p-5 text-xs font-mono text-slate-800 dark:text-slate-200 whitespace-pre-wrap overflow-x-auto max-h-[540px] leading-relaxed">
                    {state.markdownReport ?? "正在从后端加载 Markdown 实验报告..."}
                  </pre>
                )}
              </div>
            )}
          </div>
        </main>
      </div>

      <YamlModal
        open={yamlModalOpen}
        initialText={yamlInitialText}
        onClose={() => setYamlModalOpen(false)}
        onValidate={(raw) => apiClient.validateScenarioRaw(raw)}
        onApply={(normalized) => workbenchStore.applyValidatedScenario(normalized)}
      />

      <ScenarioEditorModal
        open={editorOpen}
        mode={editorMode}
        initialScenario={editorSeedScenario}
        plugins={state.plugins}
        onClose={() => setEditorOpen(false)}
        onValidateRaw={(raw) => apiClient.validateScenarioRaw(raw)}
        onSaveNew={(cfg, overwrite) => workbenchStore.saveNewCustomScenario(cfg, overwrite)}
        onSaveExisting={(cfg) => workbenchStore.saveCurrentCustomScenario(cfg)}
        onApplyTemporary={(cfg) => workbenchStore.applyValidatedScenario(cfg)}
      />
    </div>
  );
}
