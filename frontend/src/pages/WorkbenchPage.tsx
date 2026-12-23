import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { SimulationMode, WorkbenchTab } from "../api/types";
import { CapacityDualTrackChart } from "../charts/CapacityDualTrackChart";
import { DiagnosticsCharts } from "../charts/DiagnosticsCharts";
import { EfficiencyLossChart } from "../charts/EfficiencyLossChart";
import { LatencyCdfChart } from "../charts/LatencyCdfChart";
import { SlotWaterfallChart } from "../charts/SlotWaterfallChart";
import { ExportBar } from "../components/ExportBar";
import { HeaderBar } from "../components/HeaderBar";
import { ScenarioPanel } from "../components/ScenarioPanel";
import { YamlModal } from "../components/YamlModal";
import { useWorkbenchState, workbenchStore } from "../stores/workbenchStore";

const TABS: Array<{ id: WorkbenchTab; label: string }> = [
  { id: "capacity", label: "Capacity Dual-Track" },
  { id: "waterfall", label: "2250-Slot Waterfall" },
  { id: "diagnostics", label: "Protocol Diagnostics" },
  { id: "report", label: "Export & Summary" },
];

export function WorkbenchPage() {
  const state = useWorkbenchState();
  const [yamlModalOpen, setYamlModalOpen] = useState(false);
  const [yamlInitialText, setYamlInitialText] = useState("");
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
    try {
      const yamlText = await apiClient.getScenarioYaml(state.scenario.id);
      setYamlInitialText(yamlText);
    } catch {
      setYamlInitialText(JSON.stringify(state.scenario, null, 2));
    }
    setYamlModalOpen(true);
  };

  const handleModeChange = (mode: SimulationMode) => {
    workbenchStore.updateScenario((prev) => ({
      ...prev,
      mode,
      standalone_subsystem:
        mode === "standalone"
          ? (prev.standalone_subsystem ??
            (prev.ais.enabled
              ? "ais"
              : prev.asm.enabled
                ? "asm"
                : prev.vde_ter.enabled
                  ? "vde_ter"
                  : "vde_sat"))
          : null,
    }));
  };

  const activeAttribution =
    state.sweepResult?.representative_attribution ??
    state.simulationResult?.efficiency_attribution ??
    null;

  const activeLatencyCdf =
    state.sweepResult?.representative_latency_cdf.length
      ? state.sweepResult.representative_latency_cdf
      : (state.simulationResult?.latency_cdf ?? []);

  const activeWaterfall =
    state.simulationResult?.waterfall ??
    state.sweepResult?.representative_waterfall ??
    null;

  const canExport = Boolean(
    state.activeJob.jobId && state.activeJob.status === "completed"
  );

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      <HeaderBar
        backendOnline={state.backendOnline}
        version={state.health?.version ?? null}
        mode={state.scenario?.mode ?? "coupled"}
        activeJob={state.activeJob}
        onModeChange={handleModeChange}
        onCancelJob={() => void workbenchStore.cancelActiveJob()}
        onExport={(fmt) => void workbenchStore.exportJob(fmt)}
      />

      {state.lastError && (
        <div className="bg-rose-500/10 border-b border-rose-500/30 px-5 py-2 text-xs font-mono text-rose-300 flex items-center justify-between">
          <span>Notice: {state.lastError}</span>
        </div>
      )}

      <div className="flex-1 flex flex-col lg:flex-row min-h-0">
        <ScenarioPanel
          presets={state.presets}
          selectedScenarioId={state.selectedScenarioId}
          scenario={state.scenario}
          plugins={state.plugins}
          bounds={state.bounds}
          sweepConfig={state.sweepConfig}
          isRunning={isRunning}
          onSelectPreset={(id) => void workbenchStore.selectPreset(id)}
          onUpdateScenario={(updater) => workbenchStore.updateScenario(updater)}
          onUpdateSweepConfig={(patch) => workbenchStore.updateSweepConfig(patch)}
          onRunSimulation={() => void workbenchStore.runSimulation()}
          onRunSweep={() => void workbenchStore.runSweep()}
          onOpenYamlModal={() => void handleOpenYamlModal()}
        />

        <main className="flex-1 min-w-0 flex flex-col overflow-y-auto">
          {/* Tab Strip */}
          <nav
            className="border-b border-slate-800 bg-slate-900/40 px-5 flex items-center gap-1 overflow-x-auto"
            aria-label="Analysis views"
          >
            {TABS.map((tab) => {
              const active = state.activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => workbenchStore.setActiveTab(tab.id)}
                  className={`px-4 py-3 text-xs font-medium border-b-2 transition-colors whitespace-nowrap ${
                    active
                      ? "border-sky-400 text-sky-300"
                      : "border-transparent text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </nav>

          {/* Main Tab Content */}
          <div className="p-5 space-y-5 flex-1">
            {state.activeTab === "capacity" && (
              <>
                {/* Single-Run Headline KPI Strip */}
                {state.simulationResult && (
                  <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                    <div className="rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2.5">
                      <div className="text-[10px] uppercase tracking-wider text-slate-400">
                        Aggregate Goodput
                      </div>
                      <div className="text-base font-mono font-semibold text-sky-300 mt-0.5">
                        {state.simulationResult.overall.throughput_kbps.toFixed(2)} kbps
                      </div>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2.5">
                      <div className="text-[10px] uppercase tracking-wider text-slate-400">
                        Aggregate PDR
                      </div>
                      <div className="text-base font-mono font-semibold text-emerald-300 mt-0.5">
                        {(state.simulationResult.overall.pdr * 100).toFixed(2)}%
                      </div>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2.5">
                      <div className="text-[10px] uppercase tracking-wider text-slate-400">
                        Latency (Avg / P95)
                      </div>
                      <div className="text-base font-mono font-semibold text-purple-300 mt-0.5">
                        {state.simulationResult.overall.latency_avg_s.toFixed(2)}s /{" "}
                        {state.simulationResult.overall.latency_p95_s.toFixed(2)}s
                      </div>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2.5">
                      <div className="text-[10px] uppercase tracking-wider text-slate-400">
                        AIS Channel Load
                      </div>
                      <div className="text-base font-mono font-semibold text-amber-300 mt-0.5">
                        {(state.simulationResult.overall.ais_channel_load * 100).toFixed(2)}%
                      </div>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2.5">
                      <div className="text-[10px] uppercase tracking-wider text-slate-400">
                        Preemptions / Self-RX
                      </div>
                      <div className="text-base font-mono font-semibold text-rose-300 mt-0.5">
                        {state.simulationResult.overall.preempted_count} /{" "}
                        {state.simulationResult.overall.self_interference_blocked_count}
                      </div>
                    </div>
                  </div>
                )}

                <CapacityDualTrackChart
                  sweepResult={state.sweepResult}
                  simulationResult={state.simulationResult}
                  livePoints={state.activeJob.livePoints}
                />

                <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                  <LatencyCdfChart points={activeLatencyCdf} />
                  <EfficiencyLossChart attribution={activeAttribution} />
                </div>
              </>
            )}

            {state.activeTab === "waterfall" && (
              <SlotWaterfallChart waterfall={activeWaterfall} />
            )}

            {state.activeTab === "diagnostics" && (
              <DiagnosticsCharts
                diagnostics={state.simulationResult?.diagnostics ?? null}
              />
            )}

            {state.activeTab === "report" && (
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                      Automated Engineering Report &amp; Raw Data Export
                    </h3>
                    <p className="text-[11px] font-mono text-slate-400 mt-0.5">
                      Generated by backend `/api/v1/jobs/&#123;job_id&#125;/export`
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      disabled={!canExport}
                      onClick={() => setShowRawJson((v) => !v)}
                      className="px-2.5 py-1 text-xs font-mono rounded border border-slate-700 bg-slate-950 text-slate-300 hover:border-sky-500 disabled:opacity-40"
                    >
                      {showRawJson ? "View Markdown" : "Inspect Raw JSON"}
                    </button>
                    <ExportBar
                      disabled={!canExport}
                      onExport={(fmt) => void workbenchStore.exportJob(fmt)}
                    />
                  </div>
                </div>

                {!canExport ? (
                  <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs font-mono text-slate-500">
                    Complete a simulation or sweep job to preview and export Markdown / CSV / JSON
                    artifacts.
                  </div>
                ) : showRawJson ? (
                  <pre className="rounded-lg bg-slate-950 border border-slate-800 p-4 text-[11px] font-mono text-slate-300 overflow-x-auto max-h-[540px]">
                    {JSON.stringify(state.sweepResult ?? state.simulationResult, null, 2)}
                  </pre>
                ) : (
                  <pre className="rounded-lg bg-slate-950 border border-slate-800 p-4 text-xs font-mono text-slate-200 whitespace-pre-wrap overflow-x-auto max-h-[540px]">
                    {state.markdownReport ?? "Loading Markdown report from backend..."}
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
    </div>
  );
}
