import { useState } from "react";
import type {
  AnalyticalBoundsSummary,
  ChannelPairId,
  PluginCatalog,
  ScenarioConfig,
  ScenarioSummary,
  SubsystemType,
  SweepFormConfig,
  TrafficGeneratorKind,
  VdeTerBandwidthKhz,
} from "../api/types";
import { SlaConfigPanel } from "./SlaConfigPanel";

export interface ScenarioPanelProps {
  presets: ScenarioSummary[];
  selectedScenarioId: string | null;
  scenario: ScenarioConfig | null;
  plugins: PluginCatalog;
  bounds: AnalyticalBoundsSummary | null;
  sweepConfig: SweepFormConfig;
  isRunning: boolean;
  onSelectPreset: (scenarioId: string) => void;
  onUpdateScenario: (updater: (prev: ScenarioConfig) => ScenarioConfig) => void;
  onUpdateSweepConfig: (patch: Partial<SweepFormConfig>) => void;
  onRunSimulation: () => void;
  onRunSweep: () => void;
  onOpenYamlModal: () => void;
}

const SWEEP_PARAM_OPTIONS = [
  { value: "topology.num_vessels", label: "Number of Vessels (topology.num_vessels)" },
  { value: "topology.max_distance_nm", label: "Max Offshore Distance NM (topology.max_distance_nm)" },
  {
    value: "traffic.vde_ter_short_rate_per_vessel_per_min",
    label: "VDE-TER Short Msg Rate (/vsl/min)",
  },
  {
    value: "traffic.asm_short_rate_per_vessel_per_min",
    label: "ASM Short Msg Rate (/vsl/min)",
  },
  {
    value: "traffic.vde_sat_ul_short_rate_per_vessel_per_min",
    label: "VDE-SAT UL Short Rate (/vsl/min)",
  },
  { value: "traffic.storm_msgs_per_vessel", label: "Storm Burst Msgs/Vessel" },
];

export function ScenarioPanel({
  presets,
  selectedScenarioId,
  scenario,
  plugins,
  bounds,
  sweepConfig,
  isRunning,
  onSelectPreset,
  onUpdateScenario,
  onUpdateSweepConfig,
  onRunSimulation,
  onRunSweep,
  onOpenYamlModal,
}: ScenarioPanelProps) {
  const [openSections, setOpenSections] = useState({
    topology: true,
    protocols: true,
    traffic: true,
    sla: true,
  });

  const toggleSection = (key: keyof typeof openSections) => {
    setOpenSections((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const inputCls =
    "w-full rounded bg-slate-950 border border-slate-700 px-2 py-1 text-xs font-mono text-slate-100 focus:border-sky-500 focus:outline-none";

  return (
    <aside className="w-full lg:w-[360px] xl:w-[390px] shrink-0 border-r border-slate-800 bg-slate-900/50 flex flex-col overflow-y-auto">
      {/* Preset Scenario Cards */}
      <section className="p-4 border-b border-slate-800 space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Preset Scenarios (SPEC § 5.2)
          </h2>
          <button
            type="button"
            onClick={onOpenYamlModal}
            disabled={!scenario}
            className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-sky-300 border border-slate-700 disabled:opacity-40"
          >
            YAML / JSON
          </button>
        </div>

        <div className="grid grid-cols-1 gap-2">
          {presets.map((p) => {
            const active = p.id === selectedScenarioId;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => onSelectPreset(p.id)}
                className={`text-left rounded-lg border p-2.5 transition-colors ${
                  active
                    ? "border-sky-500/70 bg-sky-500/10"
                    : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-slate-100">{p.name}</span>
                  <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-900 text-slate-300 border border-slate-800">
                    {p.num_vessels} vsl
                  </span>
                </div>
                <p className="text-[11px] text-slate-400 mt-1 line-clamp-2">{p.description}</p>
                <div className="flex items-center gap-1 mt-1.5 flex-wrap">
                  {p.active_subsystems.map((sub) => (
                    <span
                      key={sub}
                      className="text-[10px] font-mono uppercase px-1.5 py-0.2 rounded bg-slate-800/90 text-sky-300"
                    >
                      {sub}
                    </span>
                  ))}
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {!scenario ? (
        <div className="p-6 text-xs text-slate-400 font-mono">Loading scenario configuration...</div>
      ) : (
        <div className="flex-1 divide-y divide-slate-800">
          {/* Execution Mode + Run Buttons */}
          <section className="p-4 space-y-3 bg-slate-900/70">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Execution Mode
              </span>
              <div className="inline-flex rounded border border-slate-700 bg-slate-950 p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() =>
                    onUpdateScenario((prev) => ({
                      ...prev,
                      mode: "coupled",
                      standalone_subsystem: null,
                    }))
                  }
                  className={`px-2 py-0.5 rounded ${
                    scenario.mode === "coupled"
                      ? "bg-sky-500/25 text-sky-300"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  Coupled
                </button>
                <button
                  type="button"
                  onClick={() =>
                    onUpdateScenario((prev) => ({
                      ...prev,
                      mode: "standalone",
                      standalone_subsystem:
                        prev.standalone_subsystem ??
                        (prev.ais.enabled
                          ? "ais"
                          : prev.asm.enabled
                            ? "asm"
                            : prev.vde_ter.enabled
                              ? "vde_ter"
                              : "vde_sat"),
                    }))
                  }
                  className={`px-2 py-0.5 rounded ${
                    scenario.mode === "standalone"
                      ? "bg-indigo-500/25 text-indigo-300"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  Standalone
                </button>
              </div>
            </div>

            {scenario.mode === "standalone" && (
              <label className="block">
                <span className="text-[11px] text-slate-400">Standalone Subsystem</span>
                <select
                  aria-label="Standalone Subsystem"
                  value={scenario.standalone_subsystem ?? "ais"}
                  onChange={(e) =>
                    onUpdateScenario((prev) => ({
                      ...prev,
                      standalone_subsystem: e.target.value as SubsystemType,
                    }))
                  }
                  className={inputCls}
                >
                  <option value="ais">AIS (ITU-R M.1371-6)</option>
                  <option value="asm">ASM (M.2092-2 Annex 3)</option>
                  <option value="vde_ter">VDE-TER (M.2092-2 Annex 4)</option>
                  <option value="vde_sat">VDE-SAT (M.2092-2 Annex 5)</option>
                </select>
              </label>
            )}

            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={isRunning}
                onClick={onRunSimulation}
                className="rounded-lg bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-semibold text-xs py-2 px-3 transition-colors"
              >
                Run Simulation
              </button>
              <button
                type="button"
                disabled={isRunning}
                onClick={onRunSweep}
                className="rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 disabled:opacity-50 text-emerald-300 border border-emerald-500/50 font-semibold text-xs py-2 px-3 transition-colors"
              >
                Run Sweep
              </button>
            </div>
          </section>

          {/* Section 1: Topology & Fleet */}
          <section className="p-4 space-y-2.5">
            <button
              type="button"
              onClick={() => toggleSection("topology")}
              className="w-full flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-slate-300"
            >
              <span>Topology &amp; Fleet</span>
              <span className="font-mono text-slate-500">{openSections.topology ? "−" : "+"}</span>
            </button>
            {openSections.topology && (
              <div className="grid grid-cols-2 gap-2.5 pt-1">
                <label className="block">
                  <span className="text-[11px] text-slate-400">Vessels</span>
                  <input
                    aria-label="Number of Vessels"
                    type="number"
                    min={1}
                    max={10000}
                    value={scenario.topology.num_vessels}
                    onChange={(e) =>
                      onUpdateScenario((prev) => ({
                        ...prev,
                        topology: {
                          ...prev.topology,
                          num_vessels: Math.max(1, Number(e.target.value) || 1),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-[11px] text-slate-400">Duration (min)</span>
                  <input
                    aria-label="Duration Frames"
                    type="number"
                    min={1}
                    max={120}
                    value={scenario.duration_frames}
                    onChange={(e) =>
                      onUpdateScenario((prev) => ({
                        ...prev,
                        duration_frames: Math.max(1, Number(e.target.value) || 1),
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-[11px] text-slate-400">Area Radius (NM)</span>
                  <input
                    aria-label="Area Radius NM"
                    type="number"
                    step="1"
                    min={1}
                    value={scenario.topology.area_radius_nm}
                    onChange={(e) =>
                      onUpdateScenario((prev) => ({
                        ...prev,
                        topology: {
                          ...prev.topology,
                          area_radius_nm: Math.max(1, Number(e.target.value) || 1),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-[11px] text-slate-400">Random Seed</span>
                  <input
                    aria-label="Random Seed"
                    type="number"
                    value={scenario.seed}
                    onChange={(e) =>
                      onUpdateScenario((prev) => ({
                        ...prev,
                        seed: Number(e.target.value) || 0,
                      }))
                    }
                    className={inputCls}
                  />
                </label>
              </div>
            )}
          </section>

          {/* Section 2: Subsystems & Protocol Switches */}
          <section className="p-4 space-y-3">
            <button
              type="button"
              onClick={() => toggleSection("protocols")}
              className="w-full flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-slate-300"
            >
              <span>Subsystems &amp; Protocol Controls</span>
              <span className="font-mono text-slate-500">{openSections.protocols ? "−" : "+"}</span>
            </button>
            {openSections.protocols && (
              <div className="space-y-3 pt-1">
                {/* Subsystem Enable Checkboxes */}
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <label className="flex items-center gap-2 rounded border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
                    <input
                      type="checkbox"
                      checked={scenario.ais.enabled}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          ais: { ...prev.ais, enabled: e.target.checked },
                        }))
                      }
                    />
                    <span>AIS (P1)</span>
                  </label>
                  <label className="flex items-center gap-2 rounded border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
                    <input
                      type="checkbox"
                      checked={scenario.asm.enabled}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          asm: { ...prev.asm, enabled: e.target.checked },
                        }))
                      }
                    />
                    <span>ASM (P2)</span>
                  </label>
                  <label className="flex items-center gap-2 rounded border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
                    <input
                      type="checkbox"
                      checked={scenario.vde_ter.enabled}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          vde_ter: { ...prev.vde_ter, enabled: e.target.checked },
                        }))
                      }
                    />
                    <span>VDE-TER (P3)</span>
                  </label>
                  <label className="flex items-center gap-2 rounded border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
                    <input
                      type="checkbox"
                      checked={scenario.vde_sat.enabled}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          vde_sat: { ...prev.vde_sat, enabled: e.target.checked },
                        }))
                      }
                    />
                    <span>VDE-SAT (P4)</span>
                  </label>
                </div>

                {/* VDE-TER Protocol Controls */}
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 space-y-2">
                  <div className="text-[11px] font-mono text-sky-400">VDE-TER (Annex 4)</div>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="block">
                      <span className="text-[11px] text-slate-400">Bandwidth</span>
                      <select
                        aria-label="VDE-TER Bandwidth"
                        value={scenario.vde_ter.bandwidth_khz}
                        onChange={(e) =>
                          onUpdateScenario((prev) => ({
                            ...prev,
                            vde_ter: {
                              ...prev.vde_ter,
                              bandwidth_khz: Number(e.target.value) as VdeTerBandwidthKhz,
                            },
                          }))
                        }
                        className={inputCls}
                      >
                        <option value={25}>25 kHz (LID 11–13)</option>
                        <option value={50}>50 kHz (LID 14–16)</option>
                        <option value={100}>100 kHz (LID 17–19)</option>
                      </select>
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-400">Scheduler Plugin</span>
                      <select
                        aria-label="VDE-TER Scheduler"
                        value={scenario.vde_ter.scheduler}
                        onChange={(e) =>
                          onUpdateScenario((prev) => ({
                            ...prev,
                            vde_ter: { ...prev.vde_ter, scheduler: e.target.value },
                          }))
                        }
                        className={inputCls}
                      >
                        {(plugins.scheduler ?? ["fifo"]).map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label className="flex items-center justify-between gap-2 text-xs pt-0.5 cursor-pointer">
                    <span className="text-slate-300">Idle LC Borrowing as RAC (§ A4-4.25)</span>
                    <input
                      aria-label="Idle LC Borrowing"
                      type="checkbox"
                      checked={scenario.vde_ter.enable_idle_lc_borrowing}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          vde_ter: {
                            ...prev.vde_ter,
                            enable_idle_lc_borrowing: e.target.checked,
                          },
                        }))
                      }
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 text-xs cursor-pointer">
                    <span className="text-slate-300">Duplex Mode (Lower/Upper Legs)</span>
                    <input
                      aria-label="VDE-TER Duplex"
                      type="checkbox"
                      checked={scenario.vde_ter.duplex}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          vde_ter: { ...prev.vde_ter, duplex: e.target.checked },
                        }))
                      }
                    />
                  </label>
                </div>

                {/* VDE-SAT Protocol Controls */}
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 space-y-2">
                  <div className="text-[11px] font-mono text-cyan-400">VDE-SAT (Annex 5)</div>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="block">
                      <span className="text-[11px] text-slate-400">Channel Pair (Table 64)</span>
                      <select
                        aria-label="VDE-SAT Channel Pair"
                        value={scenario.vde_sat.pair_id}
                        onChange={(e) =>
                          onUpdateScenario((prev) => ({
                            ...prev,
                            vde_sat: {
                              ...prev.vde_sat,
                              pair_id: e.target.value as ChannelPairId,
                            },
                          }))
                        }
                        className={inputCls}
                      >
                        {(["A", "B", "C", "D", "E", "F"] as const).map((pair) => (
                          <option key={pair} value={pair}>
                            Pair {pair} {pair === "A" || pair === "B" ? "(Dedicated)" : "(Shared)"}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-400">RAC Backoff Plugin</span>
                      <select
                        aria-label="VDE-SAT RAC Backoff"
                        value={scenario.vde_sat.rac_backoff_policy}
                        onChange={(e) =>
                          onUpdateScenario((prev) => ({
                            ...prev,
                            vde_sat: { ...prev.vde_sat, rac_backoff_policy: e.target.value },
                          }))
                        }
                        className={inputCls}
                      >
                        {(plugins.rac_backoff ?? ["sat_load_adaptive_mac_si"]).map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label className="flex items-center justify-between gap-2 text-xs pt-0.5 cursor-pointer">
                    <span className="text-slate-300">
                      #37/#38 Variable Short Msgs (M.2092-2)
                    </span>
                    <input
                      aria-label="#37/#38 Variable Short"
                      type="checkbox"
                      checked={scenario.vde_sat.enable_variable_short_messages}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          vde_sat: {
                            ...prev.vde_sat,
                            enable_variable_short_messages: e.target.checked,
                          },
                        }))
                      }
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 text-xs cursor-pointer">
                    <span className="text-slate-300">Half-Duplex UL→DL Guard Slot</span>
                    <input
                      aria-label="VDE-SAT Half Duplex"
                      type="checkbox"
                      checked={scenario.vde_sat.half_duplex}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          vde_sat: { ...prev.vde_sat, half_duplex: e.target.checked },
                        }))
                      }
                    />
                  </label>
                </div>
              </div>
            )}
          </section>

          {/* Section 3: Traffic & Monte Carlo Sweep */}
          <section className="p-4 space-y-2.5">
            <button
              type="button"
              onClick={() => toggleSection("traffic")}
              className="w-full flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-slate-300"
            >
              <span>Traffic &amp; Monte Carlo Sweep</span>
              <span className="font-mono text-slate-500">{openSections.traffic ? "−" : "+"}</span>
            </button>
            {openSections.traffic && (
              <div className="space-y-2.5 pt-1">
                <label className="block">
                  <span className="text-[11px] text-slate-400">Traffic Generator</span>
                  <select
                    aria-label="Traffic Generator"
                    value={scenario.traffic.generator}
                    onChange={(e) =>
                      onUpdateScenario((prev) => ({
                        ...prev,
                        traffic: {
                          ...prev.traffic,
                          generator: e.target.value as TrafficGeneratorKind,
                        },
                      }))
                    }
                    className={inputCls}
                  >
                    {(plugins.traffic ?? ["poisson", "periodic", "burst_storm"]).map((name) => (
                      <option key={name} value={name}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block">
                  <span className="text-[11px] text-slate-400">Sweep Parameter</span>
                  <select
                    aria-label="Sweep Parameter"
                    value={sweepConfig.parameterPath}
                    onChange={(e) => onUpdateSweepConfig({ parameterPath: e.target.value })}
                    className={inputCls}
                  >
                    {SWEEP_PARAM_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>

                <div className="grid grid-cols-2 gap-2">
                  <label className="block">
                    <span className="text-[11px] text-slate-400">Sweep Values (CSV)</span>
                    <input
                      aria-label="Sweep Values"
                      type="text"
                      value={sweepConfig.valuesInput}
                      onChange={(e) => onUpdateSweepConfig({ valuesInput: e.target.value })}
                      className={inputCls}
                    />
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-400">MC Seeds (CSV)</span>
                    <input
                      aria-label="Sweep Seeds"
                      type="text"
                      value={sweepConfig.seedsInput}
                      onChange={(e) => onUpdateSweepConfig({ seedsInput: e.target.value })}
                      className={inputCls}
                    />
                  </label>
                </div>
              </div>
            )}
          </section>

          {/* Section 4: SLA Thresholds & Live Analytical Bounds */}
          <section className="p-4 space-y-2.5">
            <button
              type="button"
              onClick={() => toggleSection("sla")}
              className="w-full flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-slate-300"
            >
              <span>SLA Thresholds &amp; ITU Bounds</span>
              <span className="font-mono text-slate-500">{openSections.sla ? "−" : "+"}</span>
            </button>
            {openSections.sla && (
              <div className="pt-1">
                <SlaConfigPanel
                  sla={scenario.sla}
                  bounds={bounds}
                  onChange={(nextSla) =>
                    onUpdateScenario((prev) => ({
                      ...prev,
                      sla: nextSla,
                    }))
                  }
                />
              </div>
            )}
          </section>
        </div>
      )}
    </aside>
  );
}
