import { useState } from "react";
import type {
  AnalyticalBoundsSummary,
  ChannelPairId,
  PluginCatalog,
  ScenarioConfig,
  ScenarioSource,
  ScenarioSummary,
  SubsystemType,
  SweepFormConfig,
  TrafficGeneratorKind,
  VdeTerBandwidthKhz,
} from "../api/types";
import {
  CHANNEL_PAIR_LABELS,
  SUBSYSTEM_FULL_LABELS,
  SUBSYSTEM_LABELS,
  SWEEP_PARAMETER_LABELS,
  formatPluginName,
} from "../utils/labels";
import { SlaConfigPanel } from "./SlaConfigPanel";

export interface ScenarioPanelProps {
  presets: ScenarioSummary[];
  selectedScenarioId: string | null;
  selectedScenarioSource?: ScenarioSource;
  scenario: ScenarioConfig | null;
  isDirty?: boolean;
  plugins: PluginCatalog;
  bounds: AnalyticalBoundsSummary | null;
  sweepConfig: SweepFormConfig;
  isRunning: boolean;
  onSelectPreset: (scenarioId: string) => void;
  onUpdateScenario: (updater: (prev: ScenarioConfig) => ScenarioConfig) => void;
  onToggleSubsystem?: (subsystem: SubsystemType, enabled: boolean) => void;
  onUpdateSweepConfig: (patch: Partial<SweepFormConfig>) => void;
  onRunSimulation: () => void;
  onRunSweep: () => void;
  onOpenYamlModal: () => void;
  onOpenCreateScenario?: () => void;
  onOpenVisualEditor?: () => void;
  onOpenSaveAsCustom?: () => void;
  onSaveCustomChanges?: () => void;
  onRevertChanges?: () => void;
  onDeleteCustomScenario?: (scenarioId: string) => void;
}

const SWEEP_PARAM_KEYS = Object.keys(SWEEP_PARAMETER_LABELS);

export function ScenarioPanel({
  presets,
  selectedScenarioId,
  selectedScenarioSource = "builtin",
  scenario,
  isDirty = false,
  plugins,
  bounds,
  sweepConfig,
  isRunning,
  onSelectPreset,
  onUpdateScenario,
  onToggleSubsystem,
  onUpdateSweepConfig,
  onRunSimulation,
  onRunSweep,
  onOpenYamlModal,
  onOpenCreateScenario,
  onOpenVisualEditor,
  onOpenSaveAsCustom,
  onSaveCustomChanges,
  onRevertChanges,
  onDeleteCustomScenario,
}: ScenarioPanelProps) {
  const [openAdvanced, setOpenAdvanced] = useState({
    protocols: false,
    sla: false,
  });

  const toggleAdvanced = (key: keyof typeof openAdvanced) => {
    setOpenAdvanced((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleToggleSub = (sub: SubsystemType, checked: boolean) => {
    if (onToggleSubsystem) {
      onToggleSubsystem(sub, checked);
      return;
    }
    onUpdateScenario((prev) => ({
      ...prev,
      [sub]: { ...prev[sub], enabled: checked },
    }));
  };

  const builtinPresets = presets.filter((p) => (p.source ?? "builtin") === "builtin");
  const customScenarios = presets.filter((p) => p.source === "custom");

  const inputCls =
    "mt-1 w-full rounded-md bg-white dark:bg-canvas-dark border border-slate-300 dark:border-slate-700 px-2.5 py-1 text-xs font-mono tabular-nums text-slate-900 dark:text-slate-100 focus:border-blue-500 focus:ring-1 focus:ring-blue-500/20 focus:outline-none";

  const selectCls =
    "mt-1 w-full rounded-md bg-white dark:bg-canvas-dark border border-slate-300 dark:border-slate-700 px-2 py-1 text-xs text-slate-900 dark:text-slate-100 focus:border-blue-500 focus:ring-1 focus:ring-blue-500/20 focus:outline-none";

  const enabledSubsystemCount = scenario
    ? [
        scenario.ais.enabled,
        scenario.asm.enabled,
        scenario.vde_ter.enabled,
        scenario.vde_sat.enabled,
      ].filter(Boolean).length
    : 0;

  return (
    <aside className="w-full lg:w-[356px] xl:w-[380px] shrink-0 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark flex flex-col lg:overflow-y-auto">
      {/* 1. Built-in Presets & Custom Scenarios Management */}
      <section className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 space-y-2.5">
        <div className="flex items-center justify-between gap-1.5 flex-wrap">
          <h2 className="text-xs font-semibold text-slate-800 dark:text-slate-200">
            内置预设场景
          </h2>
          <div className="flex items-center gap-1">
            {onOpenCreateScenario && (
              <button
                type="button"
                onClick={onOpenCreateScenario}
                className="text-[11px] font-medium px-2 py-0.5 rounded-md border border-blue-500/40 bg-blue-50 dark:bg-blue-500/15 text-blue-700 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-500/25 transition-colors"
              >
                + 新建场景
              </button>
            )}
            {onOpenVisualEditor && (
              <button
                type="button"
                onClick={onOpenVisualEditor}
                disabled={!scenario}
                className="text-[11px] font-medium px-2 py-0.5 rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-subtle-dark text-slate-700 dark:text-slate-200 hover:border-blue-400 transition-colors disabled:opacity-40"
              >
                完整编辑器
              </button>
            )}
            <button
              type="button"
              onClick={onOpenYamlModal}
              disabled={!scenario}
              className="text-[11px] font-medium px-2 py-0.5 rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-subtle-dark text-blue-700 dark:text-blue-400 hover:border-blue-400 transition-colors disabled:opacity-40"
            >
              YAML
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-1.5">
          {builtinPresets.map((p) => {
            const active = p.id === selectedScenarioId;
            return (
              <button
                key={p.id}
                type="button"
                title={p.description}
                onClick={() => onSelectPreset(p.id)}
                className={`text-left rounded-lg border px-2.5 py-2 transition-all ${
                  active
                    ? "border-blue-600 dark:border-blue-400 bg-blue-50/80 dark:bg-blue-500/15 shadow-sm"
                    : "border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-subtle-dark/60 hover:border-slate-300 dark:hover:border-slate-700"
                }`}
              >
                <div
                  className={`text-[12px] font-medium leading-tight truncate ${
                    active
                      ? "text-blue-800 dark:text-blue-300"
                      : "text-slate-800 dark:text-slate-200"
                  }`}
                >
                  {p.name}
                </div>
                <div className="mt-1 flex items-center justify-between gap-1 text-[10px] tabular-nums">
                  <span className="font-mono text-slate-600 dark:text-slate-400 whitespace-nowrap">
                    {p.num_vessels} 艘 · {p.duration_frames} 分钟
                  </span>
                </div>
                <div className="mt-1 flex items-center gap-1 flex-wrap">
                  {p.active_subsystems.map((s) => (
                    <span
                      key={s}
                      className={`px-1 py-0.5 rounded text-[9px] font-mono leading-none ${
                        active
                          ? "bg-blue-100/80 dark:bg-blue-500/20 text-blue-700 dark:text-blue-300"
                          : "bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-400"
                      }`}
                    >
                      {s === "vde_ter" ? "TER" : s === "vde_sat" ? "SAT" : SUBSYSTEM_LABELS[s] ?? s}
                    </span>
                  ))}
                </div>
              </button>
            );
          })}
        </div>

        {/* My Custom Scenarios Section */}
        <div className="pt-1 border-t border-slate-100 dark:border-slate-800/80 space-y-1.5">
          <div className="flex items-center justify-between">
            <h3 className="text-[11px] font-semibold text-slate-700 dark:text-slate-300">
              我的自定义场景（{customScenarios.length}）
            </h3>
            {onOpenSaveAsCustom && scenario && !isDirty && (
              <button
                type="button"
                onClick={onOpenSaveAsCustom}
                className="text-[11px] font-medium text-teal-700 dark:text-teal-400 hover:underline"
              >
                另存为自定义
              </button>
            )}
          </div>

          {customScenarios.length === 0 ? (
            <div className="rounded-md border border-dashed border-slate-200 dark:border-slate-800 px-2.5 py-1.5 text-[11px] text-slate-500 dark:text-slate-400">
              暂无保存的自定义场景，可点击「+ 新建场景」或修改预设后「另存为自定义」。
            </div>
          ) : (
            <div className="space-y-1 max-h-36 overflow-y-auto pr-0.5">
              {customScenarios.map((c) => {
                const active = c.id === selectedScenarioId;
                return (
                  <div
                    key={c.id}
                    className={`flex items-center justify-between gap-1.5 rounded-lg border px-2.5 py-1.5 transition-all ${
                      active
                        ? "border-teal-600 dark:border-teal-400 bg-teal-50/70 dark:bg-teal-500/15"
                        : "border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-subtle-dark/60 hover:border-slate-300"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => onSelectPreset(c.id)}
                      title={c.description}
                      className="flex-1 min-w-0 text-left"
                    >
                      <div className="text-xs font-medium text-slate-800 dark:text-slate-200 truncate">
                        {c.name}
                      </div>
                      <div className="text-[10px] font-mono text-slate-500 dark:text-slate-400 tabular-nums">
                        {c.num_vessels} 艘 · {c.duration_frames} 分钟 ·{" "}
                        {c.active_subsystems.map((s) => SUBSYSTEM_LABELS[s] ?? s).join("/")}
                      </div>
                    </button>
                    {onDeleteCustomScenario && (
                      <button
                        type="button"
                        aria-label={`删除自定义场景 ${c.name}`}
                        title="删除此自定义场景"
                        onClick={() => onDeleteCustomScenario(c.id)}
                        className="shrink-0 px-1.5 py-0.5 rounded text-[11px] text-slate-400 hover:text-red-600 dark:hover:text-red-400 hover:bg-red-50 dark:hover:bg-red-500/10"
                      >
                        删除
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Dirty / Unsaved Banner */}
        {isDirty && scenario && (
          <div className="rounded-lg border border-amber-200 dark:border-amber-500/40 bg-amber-50/80 dark:bg-amber-500/10 px-2.5 py-2 space-y-1.5">
            <div className="flex items-center justify-between gap-2 text-[11px]">
              <span className="font-semibold text-amber-800 dark:text-amber-300">
                已修改 · 未保存
              </span>
              {onRevertChanges && (
                <button
                  type="button"
                  onClick={onRevertChanges}
                  className="text-slate-600 dark:text-slate-300 hover:underline"
                >
                  还原默认
                </button>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              {selectedScenarioSource === "custom" && onSaveCustomChanges && (
                <button
                  type="button"
                  onClick={onSaveCustomChanges}
                  className="flex-1 py-1 px-2 rounded-md text-[11px] font-medium bg-amber-600 hover:bg-amber-700 text-white"
                >
                  保存修改
                </button>
              )}
              {onOpenSaveAsCustom && (
                <button
                  type="button"
                  onClick={onOpenSaveAsCustom}
                  className="flex-1 py-1 px-2 rounded-md text-[11px] font-medium border border-amber-400/60 bg-white dark:bg-surface-dark text-amber-800 dark:text-amber-200 hover:bg-amber-50"
                >
                  另存为自定义
                </button>
              )}
            </div>
          </div>
        )}
      </section>

      {!scenario ? (
        <div className="p-5 text-xs text-slate-500 dark:text-slate-400">
          正在加载场景配置...
        </div>
      ) : (
        <div className="flex-1 divide-y divide-slate-200 dark:divide-slate-800">
          {/* 2. Core Controls: Single Global Mode Switch + Key Params + Primary Actions */}
          <section className="px-4 py-3.5 space-y-3 bg-slate-50/50 dark:bg-subtle-dark/30">
            {/* Single Global Mode Switch */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                  仿真运行模式
                </span>
                <span className="text-[10px] text-slate-500 dark:text-slate-400">
                  {scenario.mode === "coupled" ? "多模共存仲裁 P1>P4" : "单协议隔离评估"}
                </span>
              </div>
              <div
                className="grid grid-cols-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-100/90 dark:bg-canvas-dark p-0.5 text-xs"
                role="group"
                aria-label="仿真运行模式"
              >
                <button
                  type="button"
                  onClick={() =>
                    onUpdateScenario((prev) => ({
                      ...prev,
                      mode: "coupled",
                      standalone_subsystem: null,
                    }))
                  }
                  className={`py-1.5 px-2 rounded-md font-medium transition-all ${
                    scenario.mode === "coupled"
                      ? "bg-white dark:bg-surface-dark text-blue-700 dark:text-blue-300 shadow-sm"
                      : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
                  }`}
                >
                  全栈耦合模式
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
                  className={`py-1.5 px-2 rounded-md font-medium transition-all ${
                    scenario.mode === "standalone"
                      ? "bg-white dark:bg-surface-dark text-blue-700 dark:text-blue-300 shadow-sm"
                      : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
                  }`}
                >
                  单子系统独立模式
                </button>
              </div>
            </div>

            {scenario.mode === "standalone" && (
              <label className="block">
                <span className="text-[11px] font-medium text-slate-600 dark:text-slate-400">
                  独立仿真子系统
                </span>
                <select
                  aria-label="独立仿真子系统"
                  value={scenario.standalone_subsystem ?? "ais"}
                  onChange={(e) =>
                    onUpdateScenario((prev) => ({
                      ...prev,
                      standalone_subsystem: e.target.value as SubsystemType,
                    }))
                  }
                  className={selectCls}
                >
                  {(["ais", "asm", "vde_ter", "vde_sat"] as const).map((sub) => (
                    <option key={sub} value={sub}>
                      {SUBSYSTEM_FULL_LABELS[sub]}
                    </option>
                  ))}
                </select>
              </label>
            )}

            {/* Core Topology & Duration Inputs */}
            <div className="grid grid-cols-2 gap-2.5">
              <label className="block">
                <span className="text-[11px] text-slate-600 dark:text-slate-400">船只总数（艘）</span>
                <input
                  aria-label="船只总数"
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
                <span className="text-[11px] text-slate-600 dark:text-slate-400">
                  仿真时长（分钟）
                </span>
                <input
                  aria-label="仿真时长"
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
                <span className="text-[11px] text-slate-600 dark:text-slate-400">
                  覆盖半径（NM）
                </span>
                <input
                  aria-label="覆盖半径"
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
                <span className="text-[11px] text-slate-600 dark:text-slate-400">随机种子</span>
                <input
                  aria-label="随机种子"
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

            {/* Primary CTA Buttons */}
            <div className="grid grid-cols-2 gap-2 pt-0.5">
              <button
                type="button"
                disabled={isRunning}
                onClick={onRunSimulation}
                className="rounded-lg bg-blue-600 hover:bg-blue-700 dark:bg-blue-600 dark:hover:bg-blue-500 disabled:opacity-50 text-white font-medium text-xs py-2 px-3 shadow-sm transition-colors"
              >
                {isRunning ? "计算中..." : "运行单次仿真"}
              </button>
              <button
                type="button"
                disabled={isRunning}
                onClick={onRunSweep}
                className="rounded-lg bg-white dark:bg-surface-dark hover:bg-teal-50 dark:hover:bg-teal-500/10 disabled:opacity-50 text-teal-700 dark:text-teal-300 border border-teal-600/50 dark:border-teal-500/50 font-medium text-xs py-2 px-3 transition-colors"
              >
                运行扫参分析
              </button>
            </div>
          </section>

          {/* 3. Sweep Parameters */}
          <section className="px-4 py-3 space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                蒙特卡洛扫参设置
              </h3>
              <span className="text-[10px] text-slate-500 dark:text-slate-400">多进程并行</span>
            </div>
            <label className="block">
              <span className="text-[11px] text-slate-600 dark:text-slate-400">扫描变量</span>
              <select
                aria-label="扫描变量"
                value={sweepConfig.parameterPath}
                onChange={(e) => onUpdateSweepConfig({ parameterPath: e.target.value })}
                className={selectCls}
              >
                {SWEEP_PARAM_KEYS.map((key) => (
                  <option key={key} value={key}>
                    {SWEEP_PARAMETER_LABELS[key]}
                  </option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block">
                <span className="text-[11px] text-slate-600 dark:text-slate-400">
                  扫描取值（逗号分隔）
                </span>
                <input
                  aria-label="扫描取值"
                  type="text"
                  value={sweepConfig.valuesInput}
                  onChange={(e) => onUpdateSweepConfig({ valuesInput: e.target.value })}
                  className={inputCls}
                />
              </label>
              <label className="block">
                <span className="text-[11px] text-slate-600 dark:text-slate-400">
                  随机种子列表
                </span>
                <input
                  aria-label="随机种子列表"
                  type="text"
                  value={sweepConfig.seedsInput}
                  onChange={(e) => onUpdateSweepConfig({ seedsInput: e.target.value })}
                  className={inputCls}
                />
              </label>
            </div>
          </section>

          {/* 4. Collapsible Advanced Protocol & Plugin Controls */}
          <section className="px-4 py-3">
            <button
              type="button"
              onClick={() => toggleAdvanced("protocols")}
              className="w-full flex items-center justify-between text-left gap-2"
            >
              <div>
                <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                  子系统与高级协议参数
                </div>
                <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
                  已启用 {enabledSubsystemCount} 个子系统 · VDE-TER {scenario.vde_ter.bandwidth_khz} kHz ·{" "}
                  {formatPluginName(scenario.traffic.generator)}
                </div>
              </div>
              <span className="text-xs font-mono text-slate-400 shrink-0">
                {openAdvanced.protocols ? "收起" : "展开"}
              </span>
            </button>

            {openAdvanced.protocols && (
              <div className="space-y-3 pt-3">
                {/* Subsystem Enable Checkboxes with Smart Auto-Wiring */}
                <div className="grid grid-cols-2 gap-1.5 text-xs">
                  <label
                    title="最高优先级 P1：船位安全广播与 SOTDMA"
                    className="flex items-center gap-2 rounded-md border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-subtle-dark px-2.5 py-1.5 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={scenario.ais.enabled}
                      onChange={(e) => handleToggleSub("ais", e.target.checked)}
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span className="text-slate-700 dark:text-slate-200">AIS（P1）</span>
                  </label>
                  <label
                    title="次高优先级 P2：应用特定短消息与静默期控制（勾选启用时自动补全默认业务速率）"
                    className="flex items-center gap-2 rounded-md border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-subtle-dark px-2.5 py-1.5 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={scenario.asm.enabled}
                      onChange={(e) => handleToggleSub("asm", e.target.checked)}
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span className="text-slate-700 dark:text-slate-200">ASM（P2）</span>
                  </label>
                  <label
                    title="优先级 P3：岸站控制区地面高速数据交换（勾选启用时自动补全默认速率与岸站）"
                    className="flex items-center gap-2 rounded-md border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-subtle-dark px-2.5 py-1.5 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={scenario.vde_ter.enabled}
                      onChange={(e) => handleToggleSub("vde_ter", e.target.checked)}
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span className="text-slate-700 dark:text-slate-200">VDE-TER（P3）</span>
                  </label>
                  <label
                    title="优先级 P4：600 km 低轨卫星通信链路（勾选启用时自动补全默认速率与 LEO 卫星）"
                    className="flex items-center gap-2 rounded-md border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-subtle-dark px-2.5 py-1.5 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={scenario.vde_sat.enabled}
                      onChange={(e) => handleToggleSub("vde_sat", e.target.checked)}
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span className="text-slate-700 dark:text-slate-200">VDE-SAT（P4）</span>
                  </label>
                </div>

                {/* Quick LAIS & ASM Satellite Uplink switches */}
                <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-canvas-dark/60 p-2.5 space-y-1.5 text-xs">
                  <label className="flex items-center justify-between gap-2 cursor-pointer">
                    <span className="text-slate-700 dark:text-slate-300">
                      LAIS 长距 Msg 27（CH 75/76）
                    </span>
                    <input
                      type="checkbox"
                      checked={scenario.ais.enable_msg27}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          ais: { ...prev.ais, enable_msg27: e.target.checked },
                        }))
                      }
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 cursor-pointer">
                    <span className="text-slate-700 dark:text-slate-300">
                      ASM 卫星上行（Link ID 4）
                    </span>
                    <input
                      type="checkbox"
                      checked={Boolean(scenario.asm.enable_satellite_uplink)}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          asm: {
                            ...prev.asm,
                            enable_satellite_uplink: e.target.checked,
                            default_link_id: e.target.checked ? 4 : prev.asm.default_link_id,
                          },
                        }))
                      }
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                  </label>
                </div>

                {/* Traffic Generator */}
                <label className="block">
                  <span className="text-[11px] text-slate-600 dark:text-slate-400">业务到达模型</span>
                  <select
                    aria-label="业务到达模型"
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
                    className={selectCls}
                  >
                    {(plugins.traffic ?? ["poisson", "periodic", "burst_storm"]).map((name) => (
                      <option key={name} value={name}>
                        {formatPluginName(name)}
                      </option>
                    ))}
                  </select>
                </label>

                {/* VDE-TER Group */}
                <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-canvas-dark/60 p-2.5 space-y-2">
                  <div className="text-[11px] font-semibold text-slate-700 dark:text-slate-300">
                    VDE-TER 地面数据链路
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="block">
                      <span className="text-[11px] text-slate-600 dark:text-slate-400">信道带宽</span>
                      <select
                        aria-label="VDE-TER 信道带宽"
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
                        className={selectCls}
                      >
                        <option value={25}>25 kHz（Link ID 11–13）</option>
                        <option value={50}>50 kHz（Link ID 14–16）</option>
                        <option value={100}>100 kHz（Link ID 17–19）</option>
                      </select>
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-600 dark:text-slate-400">调度策略</span>
                      <select
                        aria-label="VDE-TER 调度策略"
                        value={scenario.vde_ter.scheduler}
                        onChange={(e) =>
                          onUpdateScenario((prev) => ({
                            ...prev,
                            vde_ter: { ...prev.vde_ter, scheduler: e.target.value },
                          }))
                        }
                        className={selectCls}
                      >
                        {(plugins.scheduler ?? ["fifo"]).map((name) => (
                          <option key={name} value={name}>
                            {formatPluginName(name)}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label
                    title="允许将当前 TDMA 帧内空闲逻辑信道 (LC) 的数据槽借用作随机接入 (RAC)（ITU-R M.2092-2 § A4-4.25）"
                    className="flex items-center justify-between gap-2 text-xs pt-0.5 cursor-pointer"
                  >
                    <span className="text-slate-700 dark:text-slate-300">空闲 LC 借用作 RAC</span>
                    <input
                      aria-label="空闲 LC 借用作 RAC"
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
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 text-xs cursor-pointer">
                    <span className="text-slate-700 dark:text-slate-300">双工模式（上下行分离）</span>
                    <input
                      aria-label="VDE-TER 双工模式"
                      type="checkbox"
                      checked={scenario.vde_ter.duplex}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          vde_ter: { ...prev.vde_ter, duplex: e.target.checked },
                        }))
                      }
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                  </label>
                </div>

                {/* VDE-SAT Group */}
                <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-canvas-dark/60 p-2.5 space-y-2">
                  <div className="text-[11px] font-semibold text-slate-700 dark:text-slate-300">
                    VDE-SAT 卫星数据链路
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="block">
                      <span className="text-[11px] text-slate-600 dark:text-slate-400">卫星频道对</span>
                      <select
                        aria-label="VDE-SAT 卫星频道对"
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
                        className={selectCls}
                      >
                        {(["A", "B", "C", "D", "E", "F"] as const).map((pair) => (
                          <option key={pair} value={pair}>
                            {CHANNEL_PAIR_LABELS[pair]}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-600 dark:text-slate-400">
                        RAC 退避策略
                      </span>
                      <select
                        aria-label="VDE-SAT RAC 退避策略"
                        value={scenario.vde_sat.rac_backoff_policy}
                        onChange={(e) =>
                          onUpdateScenario((prev) => ({
                            ...prev,
                            vde_sat: { ...prev.vde_sat, rac_backoff_policy: e.target.value },
                          }))
                        }
                        className={selectCls}
                      >
                        {(plugins.rac_backoff ?? ["sat_load_adaptive_mac_si"]).map((name) => (
                          <option key={name} value={name}>
                            {formatPluginName(name)}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label
                    title="启用 ITU-R M.2092-2 新增的 #37/#38 变长随机接入短消息（支持 1/3 时隙 Link ID 21–24）"
                    className="flex items-center justify-between gap-2 text-xs pt-0.5 cursor-pointer"
                  >
                    <span className="text-slate-700 dark:text-slate-300">
                      启用 #37/#38 变长短消息
                    </span>
                    <input
                      aria-label="启用 #37/#38 变长短消息"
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
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 text-xs cursor-pointer">
                    <span className="text-slate-700 dark:text-slate-300">
                      半双工保护时隙（UL→DL）
                    </span>
                    <input
                      aria-label="半双工保护时隙"
                      type="checkbox"
                      checked={scenario.vde_sat.half_duplex}
                      onChange={(e) =>
                        onUpdateScenario((prev) => ({
                          ...prev,
                          vde_sat: { ...prev.vde_sat, half_duplex: e.target.checked },
                        }))
                      }
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                  </label>
                </div>
              </div>
            )}
          </section>

          {/* 5. Collapsible SLA Thresholds & Live Analytical Bounds */}
          <section className="px-4 py-3">
            <button
              type="button"
              onClick={() => toggleAdvanced("sla")}
              className="w-full flex items-center justify-between text-left gap-2"
            >
              <div>
                <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                  SLA 门限与理论上限
                </div>
                <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
                  PDR ≥ {(scenario.sla.min_pdr * 100).toFixed(0)}% · AIS 负载 ≤{" "}
                  {(scenario.sla.max_ais_channel_load * 100).toFixed(0)}% · P95 ≤{" "}
                  {scenario.sla.max_p95_latency_s} s
                </div>
              </div>
              <span className="text-xs font-mono text-slate-400 shrink-0">
                {openAdvanced.sla ? "收起" : "展开"}
              </span>
            </button>
            {openAdvanced.sla && (
              <div className="pt-3">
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
