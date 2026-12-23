import { useEffect, useState } from "react";
import type {
  ChannelPairId,
  LeoSatelliteSpec,
  PerModelType,
  PluginCatalog,
  ScenarioConfig,
  ScenarioValidationResult,
  ShipNoiseMode,
  ShoreStationSpec,
  SubsystemType,
  TrafficGeneratorKind,
  VdeTerBandwidthKhz,
} from "../api/types";
import { applySmartSubsystemToggle } from "../stores/workbenchStore";
import {
  CHANNEL_PAIR_LABELS,
  SUBSYSTEM_FULL_LABELS,
  formatPluginName,
} from "../utils/labels";

export type ScenarioEditorMode = "create" | "save_as" | "edit_custom" | "edit_builtin";

type EditorSection = "basic" | "topology" | "protocols" | "traffic" | "phy_sla" | "source";

const SECTIONS: Array<{ id: EditorSection; label: string }> = [
  { id: "basic", label: "基础与模式" },
  { id: "topology", label: "海域拓扑与设施" },
  { id: "protocols", label: "子系统协议" },
  { id: "traffic", label: "业务流量模型" },
  { id: "phy_sla", label: "物理层与 SLA" },
  { id: "source", label: "YAML / JSON 源码" },
];

const CUSTOM_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;

export interface ScenarioEditorModalProps {
  open: boolean;
  mode: ScenarioEditorMode;
  initialScenario: ScenarioConfig | null;
  plugins: PluginCatalog;
  onClose: () => void;
  onValidateRaw: (raw: string) => Promise<ScenarioValidationResult>;
  onSaveNew: (cfg: ScenarioConfig, overwrite?: boolean) => Promise<boolean>;
  onSaveExisting: (cfg: ScenarioConfig) => Promise<boolean>;
  onApplyTemporary: (cfg: ScenarioConfig) => void;
}

export function ScenarioEditorModal({
  open,
  mode,
  initialScenario,
  plugins,
  onClose,
  onValidateRaw,
  onSaveNew,
  onSaveExisting,
  onApplyTemporary,
}: ScenarioEditorModalProps) {
  const [section, setSection] = useState<EditorSection>("basic");
  const [draft, setDraft] = useState<ScenarioConfig | null>(null);
  const [tiersText, setTiersText] = useState("");
  const [sourceText, setSourceText] = useState("");
  const [validationResult, setValidationResult] = useState<ScenarioValidationResult | null>(null);
  const [validating, setValidating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [inlineNotice, setInlineNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (open && initialScenario) {
      const cloned = JSON.parse(JSON.stringify(initialScenario)) as ScenarioConfig;
      if (mode === "save_as") {
        cloned.id = `${cloned.id}_custom`;
        cloned.name = `${cloned.name}（自定义）`;
      }
      setDraft(cloned);
      setTiersText((cloned.traffic.vde_sat_ul_short_payload_tiers ?? []).join(", "));
      setSourceText(JSON.stringify(cloned, null, 2));
      setSection("basic");
      setValidationResult(null);
      setInlineNotice(null);
      setErrorMsg(null);
    }
  }, [open, mode, initialScenario]);

  if (!open || !draft) return null;

  const isCreatingNew = mode === "create" || mode === "save_as";
  const isEditingCustom = mode === "edit_custom";
  const isEditingBuiltin = mode === "edit_builtin";

  const inputCls =
    "mt-1 w-full rounded-md bg-white dark:bg-canvas-dark border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 text-xs font-mono tabular-nums text-slate-900 dark:text-slate-100 focus:border-blue-500 focus:outline-none";
  const textInputCls =
    "mt-1 w-full rounded-md bg-white dark:bg-canvas-dark border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100 focus:border-blue-500 focus:outline-none";
  const selectCls =
    "mt-1 w-full rounded-md bg-white dark:bg-canvas-dark border border-slate-300 dark:border-slate-700 px-2 py-1.5 text-xs text-slate-900 dark:text-slate-100 focus:border-blue-500 focus:outline-none";

  const updateDraft = (updater: (prev: ScenarioConfig) => ScenarioConfig) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = updater(prev);
      setSourceText(JSON.stringify(next, null, 2));
      return next;
    });
    setErrorMsg(null);
  };

  const handleToggleSubsystem = (sub: SubsystemType, checked: boolean) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const { next, notice } = applySmartSubsystemToggle(prev, sub, checked);
      setTiersText((next.traffic.vde_sat_ul_short_payload_tiers ?? []).join(", "));
      setSourceText(JSON.stringify(next, null, 2));
      if (notice) setInlineNotice(notice);
      return next;
    });
  };

  const handleSwitchSection = (target: EditorSection) => {
    if (target === "source" && draft) {
      setSourceText(JSON.stringify(draft, null, 2));
      setValidationResult(null);
    }
    setSection(target);
  };

  const handleValidateSource = async () => {
    setValidating(true);
    setErrorMsg(null);
    try {
      const res = await onValidateRaw(sourceText);
      setValidationResult(res);
      if (res.valid && res.normalized) {
        setDraft(res.normalized);
        setTiersText((res.normalized.traffic.vde_sat_ul_short_payload_tiers ?? []).join(", "));
        setInlineNotice("源码校验通过并已同步回可视化表单。");
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setValidating(false);
    }
  };

  const buildFinalConfig = (): ScenarioConfig | null => {
    if (!draft) return null;
    if (isCreatingNew && !CUSTOM_ID_RE.test(draft.id.trim())) {
      setErrorMsg("场景标识 ID 必须以字母或数字开头，仅允许字母、数字、下划线或连字符（最长 64 字符）。");
      setSection("basic");
      return null;
    }
    if (!draft.name.trim()) {
      setErrorMsg("请填写场景名称。");
      setSection("basic");
      return null;
    }
    const parsedTiers = tiersText
      .split(",")
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isFinite(n) && n >= 1 && n <= 932)
      .map((n) => Math.round(n));
    return {
      ...draft,
      id: draft.id.trim(),
      name: draft.name.trim(),
      traffic: {
        ...draft.traffic,
        vde_sat_ul_short_payload_tiers: parsedTiers,
      },
    };
  };

  const handleSaveAsNew = async () => {
    const cfg = buildFinalConfig();
    if (!cfg) return;
    setSaving(true);
    setErrorMsg(null);
    const ok = await onSaveNew(cfg, false);
    setSaving(false);
    if (ok) {
      onClose();
    } else {
      setErrorMsg("保存失败：请检查场景 ID 是否重复或与内置预设冲突。");
    }
  };

  const handleSaveExisting = async () => {
    const cfg = buildFinalConfig();
    if (!cfg) return;
    setSaving(true);
    setErrorMsg(null);
    const ok = await onSaveExisting(cfg);
    setSaving(false);
    if (ok) {
      onClose();
    } else {
      setErrorMsg("更新自定义场景失败，请确认参数合法。");
    }
  };

  const handleApplyOnly = () => {
    const cfg = buildFinalConfig();
    if (!cfg) return;
    onApplyTemporary(cfg);
    onClose();
  };

  const addShoreStation = () => {
    updateDraft((prev) => {
      const nextId =
        prev.topology.shore_stations.reduce((m, s) => Math.max(m, s.node_id), 9999) + 1;
      const station: ShoreStationSpec = {
        node_id: nextId,
        mmsi: 4120000 + (prev.topology.shore_stations.length + 1),
        name: `ShoreVTS-${prev.topology.shore_stations.length + 1}`,
        lat_deg: prev.topology.center_lat_deg,
        lon_deg: prev.topology.center_lon_deg,
        antenna_height_m: 55.0,
        coverage_radius_nm: 25.0,
        tx_power_w: 12.5,
      };
      return {
        ...prev,
        topology: {
          ...prev.topology,
          shore_stations: [...prev.topology.shore_stations, station],
        },
      };
    });
  };

  const addLeoSatellite = () => {
    updateDraft((prev) => {
      const nextId =
        prev.topology.leo_satellites.reduce((m, s) => Math.max(m, s.node_id), 19999) + 1;
      const sat: LeoSatelliteSpec = {
        node_id: nextId,
        sat_id: prev.topology.leo_satellites.length + 1,
        subsatellite_lat_deg: Math.max(-85, prev.topology.center_lat_deg - 2.5),
        subsatellite_lon_deg: prev.topology.center_lon_deg,
        altitude_km: 600.0,
        inclination_deg: 97.8,
        ground_track_bearing_deg: 8.0,
        orbital_speed_kms: 7.56,
        half_duplex: true,
        tx_power_dbw: -7.8,
        min_elevation_deg: 5.0,
      };
      return {
        ...prev,
        topology: {
          ...prev.topology,
          leo_satellites: [...prev.topology.leo_satellites, sat],
        },
      };
    });
  };

  const titleByMode: Record<ScenarioEditorMode, string> = {
    create: "新建自定义仿真场景",
    save_as: "另存为自定义场景",
    edit_custom: `编辑自定义场景：${draft.name}`,
    edit_builtin: `高级场景配置编辑器（基于内置预设：${draft.name}）`,
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 dark:bg-black/75 backdrop-blur-sm p-3 sm:p-5"
      role="dialog"
      aria-modal="true"
      aria-label="场景可视化配置编辑器"
    >
      <div className="w-full max-w-5xl rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-surface-dark shadow-2xl flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              {titleByMode[mode]}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              可视化配置拓扑设施、四栈协议参数、业务到达模型与物理层门限，支持与 YAML/JSON 源码双向同步
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-xs font-medium text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200 px-2.5 py-1 rounded-md border border-slate-200 dark:border-slate-700"
          >
            关闭
          </button>
        </div>

        {/* Section Tabs */}
        <div className="px-5 border-b border-slate-200 dark:border-slate-800 flex items-center gap-1 overflow-x-auto bg-slate-50/70 dark:bg-subtle-dark/40">
          {SECTIONS.map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => handleSwitchSection(s.id)}
              className={`px-3 py-2.5 text-xs font-medium border-b-2 whitespace-nowrap transition-colors ${
                section === s.id
                  ? "border-blue-600 dark:border-blue-400 text-blue-700 dark:text-blue-300"
                  : "border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
              }`}
            >
              {s.label}
            </button>
          ))}
        </div>

        {/* Inline Notice / Error */}
        {(inlineNotice || errorMsg) && (
          <div className="px-5 pt-3 space-y-2">
            {inlineNotice && (
              <div className="rounded-lg border border-blue-200 dark:border-blue-500/40 bg-blue-50 dark:bg-blue-500/10 px-3 py-2 text-xs text-blue-800 dark:text-blue-300 flex items-center justify-between">
                <span>{inlineNotice}</span>
                <button
                  type="button"
                  onClick={() => setInlineNotice(null)}
                  className="text-[11px] underline ml-2"
                >
                  知道了
                </button>
              </div>
            )}
            {errorMsg && (
              <div className="rounded-lg border border-red-200 dark:border-red-500/40 bg-red-50 dark:bg-red-500/10 px-3 py-2 text-xs text-red-700 dark:text-red-300">
                {errorMsg}
              </div>
            )}
          </div>
        )}

        {/* Body */}
        <div className="p-5 flex-1 overflow-y-auto space-y-4">
          {section === "basic" && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <label className="block">
                  <span className="text-xs font-medium text-slate-700 dark:text-slate-300">
                    场景标识 ID（文件名，字母/数字/下划线/连字符）
                  </span>
                  <input
                    aria-label="场景标识 ID"
                    type="text"
                    value={draft.id}
                    disabled={!isCreatingNew}
                    onChange={(e) => updateDraft((p) => ({ ...p, id: e.target.value }))}
                    className={`${inputCls} disabled:opacity-60`}
                  />
                </label>
                <label className="block">
                  <span className="text-xs font-medium text-slate-700 dark:text-slate-300">
                    场景名称
                  </span>
                  <input
                    aria-label="场景名称"
                    type="text"
                    value={draft.name}
                    onChange={(e) => updateDraft((p) => ({ ...p, name: e.target.value }))}
                    className={textInputCls}
                  />
                </label>
              </div>

              <label className="block">
                <span className="text-xs font-medium text-slate-700 dark:text-slate-300">
                  场景说明
                </span>
                <textarea
                  aria-label="场景说明"
                  rows={2}
                  value={draft.description}
                  onChange={(e) => updateDraft((p) => ({ ...p, description: e.target.value }))}
                  className={textInputCls}
                />
              </label>

              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">运行模式</span>
                  <select
                    aria-label="编辑器运行模式"
                    value={draft.mode}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        mode: e.target.value as ScenarioConfig["mode"],
                        standalone_subsystem:
                          e.target.value === "standalone" ? p.standalone_subsystem ?? "ais" : null,
                      }))
                    }
                    className={selectCls}
                  >
                    <option value="coupled">全栈耦合模式</option>
                    <option value="standalone">单子系统独立模式</option>
                  </select>
                </label>

                {draft.mode === "standalone" && (
                  <label className="block">
                    <span className="text-xs text-slate-600 dark:text-slate-400">独立子系统</span>
                    <select
                      aria-label="编辑器独立子系统"
                      value={draft.standalone_subsystem ?? "ais"}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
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

                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">
                    仿真时长（分钟 / UTC 帧）
                  </span>
                  <input
                    type="number"
                    min={1}
                    max={120}
                    value={draft.duration_frames}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        duration_frames: Math.max(1, Number(e.target.value) || 1),
                      }))
                    }
                    className={inputCls}
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">随机种子</span>
                  <input
                    type="number"
                    value={draft.seed}
                    onChange={(e) =>
                      updateDraft((p) => ({ ...p, seed: Number(e.target.value) || 0 }))
                    }
                    className={inputCls}
                  />
                </label>
              </div>
            </div>
          )}

          {section === "topology" && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">船只总数</span>
                  <input
                    type="number"
                    min={1}
                    max={10000}
                    value={draft.topology.num_vessels}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: {
                          ...p.topology,
                          num_vessels: Math.max(1, Number(e.target.value) || 1),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">中心纬度 (°)</span>
                  <input
                    type="number"
                    step="0.1"
                    value={draft.topology.center_lat_deg}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: { ...p.topology, center_lat_deg: Number(e.target.value) || 0 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">中心经度 (°)</span>
                  <input
                    type="number"
                    step="0.1"
                    value={draft.topology.center_lon_deg}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: { ...p.topology, center_lon_deg: Number(e.target.value) || 0 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">覆盖半径 (NM)</span>
                  <input
                    type="number"
                    step="1"
                    min={1}
                    value={draft.topology.area_radius_nm}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: {
                          ...p.topology,
                          area_radius_nm: Math.max(1, Number(e.target.value) || 1),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">最小离岸距离 (NM)</span>
                  <input
                    type="number"
                    step="0.5"
                    min={0}
                    value={draft.topology.min_distance_nm}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: {
                          ...p.topology,
                          min_distance_nm: Math.max(0, Number(e.target.value) || 0),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">最大离岸距离 (NM)</span>
                  <input
                    type="number"
                    step="1"
                    min={1}
                    value={draft.topology.max_distance_nm ?? draft.topology.area_radius_nm}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: {
                          ...p.topology,
                          max_distance_nm: Math.max(1, Number(e.target.value) || 1),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">航速下限 (kn)</span>
                  <input
                    type="number"
                    step="1"
                    min={0}
                    value={draft.topology.speed_min_knots}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: {
                          ...p.topology,
                          speed_min_knots: Math.max(0, Number(e.target.value) || 0),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">航速上限 (kn)</span>
                  <input
                    type="number"
                    step="1"
                    min={0}
                    value={draft.topology.speed_max_knots}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: {
                          ...p.topology,
                          speed_max_knots: Math.max(
                            p.topology.speed_min_knots,
                            Number(e.target.value) || 0
                          ),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">Class A 比例</span>
                  <input
                    type="number"
                    step="0.05"
                    min={0}
                    max={1}
                    value={draft.topology.class_a_ratio}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: { ...p.topology, class_a_ratio: Number(e.target.value) || 0 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">Class B SO 比例</span>
                  <input
                    type="number"
                    step="0.05"
                    min={0}
                    max={1}
                    value={draft.topology.class_b_so_ratio}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: { ...p.topology, class_b_so_ratio: Number(e.target.value) || 0 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">Class B CS 比例</span>
                  <input
                    type="number"
                    step="0.05"
                    min={0}
                    max={1}
                    value={draft.topology.class_b_cs_ratio}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        topology: { ...p.topology, class_b_cs_ratio: Number(e.target.value) || 0 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
              </div>

              {/* Shore Stations List */}
              <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                    岸站设施（{draft.topology.shore_stations.length} 座）
                  </span>
                  <button
                    type="button"
                    onClick={addShoreStation}
                    className="px-2.5 py-1 rounded-md text-xs font-medium border border-blue-500/40 bg-blue-50 dark:bg-blue-500/15 text-blue-700 dark:text-blue-300 hover:bg-blue-100"
                  >
                    + 添加岸站
                  </button>
                </div>
                {draft.topology.shore_stations.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    当前无岸站（远洋或纯船间直连环境）。
                  </p>
                ) : (
                  <div className="space-y-2">
                    {draft.topology.shore_stations.map((st, idx) => (
                      <div
                        key={st.node_id}
                        className="grid grid-cols-2 md:grid-cols-6 gap-2 items-end rounded-md bg-slate-50 dark:bg-canvas-dark p-2 border border-slate-200 dark:border-slate-800"
                      >
                        <label className="block">
                          <span className="text-[11px] text-slate-500">名称</span>
                          <input
                            type="text"
                            value={st.name}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.shore_stations];
                                list[idx] = { ...list[idx], name: e.target.value };
                                return { ...p, topology: { ...p.topology, shore_stations: list } };
                              })
                            }
                            className={textInputCls}
                          />
                        </label>
                        <label className="block">
                          <span className="text-[11px] text-slate-500">纬度 (°)</span>
                          <input
                            type="number"
                            step="0.1"
                            value={st.lat_deg}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.shore_stations];
                                list[idx] = { ...list[idx], lat_deg: Number(e.target.value) || 0 };
                                return { ...p, topology: { ...p.topology, shore_stations: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <label className="block">
                          <span className="text-[11px] text-slate-500">经度 (°)</span>
                          <input
                            type="number"
                            step="0.1"
                            value={st.lon_deg}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.shore_stations];
                                list[idx] = { ...list[idx], lon_deg: Number(e.target.value) || 0 };
                                return { ...p, topology: { ...p.topology, shore_stations: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <label className="block">
                          <span className="text-[11px] text-slate-500">天线高 (m)</span>
                          <input
                            type="number"
                            min={1}
                            value={st.antenna_height_m}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.shore_stations];
                                list[idx] = {
                                  ...list[idx],
                                  antenna_height_m: Math.max(1, Number(e.target.value) || 1),
                                };
                                return { ...p, topology: { ...p.topology, shore_stations: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <label className="block">
                          <span className="text-[11px] text-slate-500">覆盖半径 (NM)</span>
                          <input
                            type="number"
                            min={1}
                            value={st.coverage_radius_nm}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.shore_stations];
                                list[idx] = {
                                  ...list[idx],
                                  coverage_radius_nm: Math.max(1, Number(e.target.value) || 1),
                                };
                                return { ...p, topology: { ...p.topology, shore_stations: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <button
                          type="button"
                          onClick={() =>
                            updateDraft((p) => ({
                              ...p,
                              topology: {
                                ...p.topology,
                                shore_stations: p.topology.shore_stations.filter((_, i) => i !== idx),
                              },
                            }))
                          }
                          className="px-2 py-1.5 rounded-md text-xs text-red-600 dark:text-red-400 border border-red-200 dark:border-red-500/30 hover:bg-red-50 dark:hover:bg-red-500/10"
                        >
                          删除
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* LEO Satellites List */}
              <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                    LEO 低轨卫星（{draft.topology.leo_satellites.length} 颗）
                  </span>
                  <button
                    type="button"
                    onClick={addLeoSatellite}
                    className="px-2.5 py-1 rounded-md text-xs font-medium border border-blue-500/40 bg-blue-50 dark:bg-blue-500/15 text-blue-700 dark:text-blue-300 hover:bg-blue-100"
                  >
                    + 添加 600 km 卫星
                  </button>
                </div>
                {draft.topology.leo_satellites.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    当前无 LEO 卫星（如需测试 VDE-SAT、LAIS Msg 27 或 ASM Link ID 4，请添加卫星）。
                  </p>
                ) : (
                  <div className="space-y-2">
                    {draft.topology.leo_satellites.map((sat, idx) => (
                      <div
                        key={sat.node_id}
                        className="grid grid-cols-2 md:grid-cols-6 gap-2 items-end rounded-md bg-slate-50 dark:bg-canvas-dark p-2 border border-slate-200 dark:border-slate-800"
                      >
                        <label className="block">
                          <span className="text-[11px] text-slate-500">初始星下点纬度</span>
                          <input
                            type="number"
                            step="0.5"
                            value={sat.subsatellite_lat_deg}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.leo_satellites];
                                list[idx] = {
                                  ...list[idx],
                                  subsatellite_lat_deg: Number(e.target.value) || 0,
                                };
                                return { ...p, topology: { ...p.topology, leo_satellites: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <label className="block">
                          <span className="text-[11px] text-slate-500">初始星下点经度</span>
                          <input
                            type="number"
                            step="0.5"
                            value={sat.subsatellite_lon_deg}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.leo_satellites];
                                list[idx] = {
                                  ...list[idx],
                                  subsatellite_lon_deg: Number(e.target.value) || 0,
                                };
                                return { ...p, topology: { ...p.topology, leo_satellites: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <label className="block">
                          <span className="text-[11px] text-slate-500">轨道高度 (km)</span>
                          <input
                            type="number"
                            min={200}
                            value={sat.altitude_km}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.leo_satellites];
                                list[idx] = {
                                  ...list[idx],
                                  altitude_km: Math.max(200, Number(e.target.value) || 600),
                                };
                                return { ...p, topology: { ...p.topology, leo_satellites: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <label className="block">
                          <span className="text-[11px] text-slate-500">发射功率 (dBW)</span>
                          <input
                            type="number"
                            step="0.2"
                            value={sat.tx_power_dbw}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.leo_satellites];
                                list[idx] = {
                                  ...list[idx],
                                  tx_power_dbw: Number(e.target.value) || -10.2,
                                };
                                return { ...p, topology: { ...p.topology, leo_satellites: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <label className="block">
                          <span className="text-[11px] text-slate-500">最小仰角 (°)</span>
                          <input
                            type="number"
                            min={0}
                            max={60}
                            value={sat.min_elevation_deg}
                            onChange={(e) =>
                              updateDraft((p) => {
                                const list = [...p.topology.leo_satellites];
                                list[idx] = {
                                  ...list[idx],
                                  min_elevation_deg: Math.max(0, Number(e.target.value) || 0),
                                };
                                return { ...p, topology: { ...p.topology, leo_satellites: list } };
                              })
                            }
                            className={inputCls}
                          />
                        </label>
                        <button
                          type="button"
                          onClick={() =>
                            updateDraft((p) => ({
                              ...p,
                              topology: {
                                ...p.topology,
                                leo_satellites: p.topology.leo_satellites.filter((_, i) => i !== idx),
                              },
                            }))
                          }
                          className="px-2 py-1.5 rounded-md text-xs text-red-600 dark:text-red-400 border border-red-200 dark:border-red-500/30 hover:bg-red-50 dark:hover:bg-red-500/10"
                        >
                          删除
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {section === "protocols" && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* AIS Card */}
              <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3.5 space-y-2.5">
                <label className="flex items-center justify-between text-xs font-semibold text-slate-800 dark:text-slate-100">
                  <span>AIS（P1 · ITU-R M.1371-6）</span>
                  <input
                    type="checkbox"
                    checked={draft.ais.enabled}
                    onChange={(e) => handleToggleSubsystem("ais", e.target.checked)}
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
                  <span>启用 LAIS 长距 Msg 27（CH 75/76）</span>
                  <input
                    type="checkbox"
                    checked={draft.ais.enable_msg27}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        ais: { ...p.ais, enable_msg27: e.target.checked },
                      }))
                    }
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
                  <span>启用静态船名/航次 Msg 5</span>
                  <input
                    type="checkbox"
                    checked={draft.ais.enable_static_msg5}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        ais: { ...p.ais, enable_static_msg5: e.target.checked },
                      }))
                    }
                  />
                </label>
              </div>

              {/* ASM Card */}
              <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3.5 space-y-2.5">
                <label className="flex items-center justify-between text-xs font-semibold text-slate-800 dark:text-slate-100">
                  <span>ASM（P2 · M.2092-2 附录 3）</span>
                  <input
                    type="checkbox"
                    checked={draft.asm.enabled}
                    onChange={(e) => handleToggleSubsystem("asm", e.target.checked)}
                  />
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="block">
                    <span className="text-[11px] text-slate-500">默认 Link ID (1–7)</span>
                    <input
                      type="number"
                      min={1}
                      max={7}
                      value={draft.asm.default_link_id}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          asm: {
                            ...p.asm,
                            default_link_id: Math.min(7, Math.max(1, Number(e.target.value) || 7)),
                          },
                        }))
                      }
                      className={inputCls}
                    />
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-500">卫星上行比例 (0–1)</span>
                    <input
                      type="number"
                      step="0.1"
                      min={0}
                      max={1}
                      value={draft.asm.satellite_uplink_ratio ?? 1.0}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          asm: {
                            ...p.asm,
                            satellite_uplink_ratio: Math.min(
                              1,
                              Math.max(0, Number(e.target.value) || 0)
                            ),
                          },
                        }))
                      }
                      className={inputCls}
                    />
                  </label>
                </div>
                <label className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
                  <span>启用卫星上行（Link ID 4 · 8 ms 保护）</span>
                  <input
                    type="checkbox"
                    checked={Boolean(draft.asm.enable_satellite_uplink)}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        asm: {
                          ...p.asm,
                          enable_satellite_uplink: e.target.checked,
                          default_link_id: e.target.checked ? 4 : p.asm.default_link_id,
                        },
                      }))
                    }
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
                  <span>启用前向纠错 (FEC)</span>
                  <input
                    type="checkbox"
                    checked={draft.asm.use_fec}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        asm: { ...p.asm, use_fec: e.target.checked },
                      }))
                    }
                  />
                </label>
              </div>

              {/* VDE-TER Card */}
              <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3.5 space-y-2.5">
                <label className="flex items-center justify-between text-xs font-semibold text-slate-800 dark:text-slate-100">
                  <span>VDE-TER（P3 · 地面高速数据）</span>
                  <input
                    type="checkbox"
                    checked={draft.vde_ter.enabled}
                    onChange={(e) => handleToggleSubsystem("vde_ter", e.target.checked)}
                  />
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="block">
                    <span className="text-[11px] text-slate-500">信道带宽</span>
                    <select
                      value={draft.vde_ter.bandwidth_khz}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          vde_ter: {
                            ...p.vde_ter,
                            bandwidth_khz: Number(e.target.value) as VdeTerBandwidthKhz,
                          },
                        }))
                      }
                      className={selectCls}
                    >
                      <option value={25}>25 kHz (Link ID 11–13)</option>
                      <option value={50}>50 kHz (Link ID 14–16)</option>
                      <option value={100}>100 kHz (Link ID 17–19)</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-500">调度策略</span>
                    <select
                      value={draft.vde_ter.scheduler}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          vde_ter: { ...p.vde_ter, scheduler: e.target.value },
                        }))
                      }
                      className={selectCls}
                    >
                      {(plugins.scheduler ?? ["fifo"]).map((n) => (
                        <option key={n} value={n}>
                          {formatPluginName(n)}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <label className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
                  <span>双工模式（上下行分离）</span>
                  <input
                    type="checkbox"
                    checked={draft.vde_ter.duplex}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        vde_ter: { ...p.vde_ter, duplex: e.target.checked },
                      }))
                    }
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
                  <span>空闲 LC 借用作 RAC（§ A4-4.25）</span>
                  <input
                    type="checkbox"
                    checked={draft.vde_ter.enable_idle_lc_borrowing}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        vde_ter: { ...p.vde_ter, enable_idle_lc_borrowing: e.target.checked },
                      }))
                    }
                  />
                </label>
              </div>

              {/* VDE-SAT Card */}
              <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3.5 space-y-2.5">
                <label className="flex items-center justify-between text-xs font-semibold text-slate-800 dark:text-slate-100">
                  <span>VDE-SAT（P4 · 低轨卫星链路）</span>
                  <input
                    type="checkbox"
                    checked={draft.vde_sat.enabled}
                    onChange={(e) => handleToggleSubsystem("vde_sat", e.target.checked)}
                  />
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="block">
                    <span className="text-[11px] text-slate-500">频道对</span>
                    <select
                      value={draft.vde_sat.pair_id}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          vde_sat: { ...p.vde_sat, pair_id: e.target.value as ChannelPairId },
                        }))
                      }
                      className={selectCls}
                    >
                      {(["A", "B", "C", "D", "E", "F"] as const).map((pr) => (
                        <option key={pr} value={pr}>
                          {CHANNEL_PAIR_LABELS[pr]}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-500">15 分钟限流次数</span>
                    <input
                      type="number"
                      min={1}
                      max={100}
                      value={draft.vde_sat.rac_15min_access_limit}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          vde_sat: {
                            ...p.vde_sat,
                            rac_15min_access_limit: Math.max(1, Number(e.target.value) || 1),
                          },
                        }))
                      }
                      className={inputCls}
                    />
                  </label>
                </div>
                <label className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
                  <span>启用 #37/#38 变长短消息（Link ID 21–24）</span>
                  <input
                    type="checkbox"
                    checked={draft.vde_sat.enable_variable_short_messages}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        vde_sat: { ...p.vde_sat, enable_variable_short_messages: e.target.checked },
                      }))
                    }
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
                  <span>半双工保护时隙 & PFD 掩模约束</span>
                  <div className="flex items-center gap-3">
                    <label className="inline-flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={draft.vde_sat.half_duplex}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            vde_sat: { ...p.vde_sat, half_duplex: e.target.checked },
                          }))
                        }
                      />
                      <span>半双工</span>
                    </label>
                    <label className="inline-flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={draft.vde_sat.enforce_pfd_mask}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            vde_sat: { ...p.vde_sat, enforce_pfd_mask: e.target.checked },
                          }))
                        }
                      />
                      <span>PFD</span>
                    </label>
                  </div>
                </label>
              </div>
            </div>
          )}

          {section === "traffic" && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">到达模型</span>
                  <select
                    value={draft.traffic.generator}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        traffic: {
                          ...p.traffic,
                          generator: e.target.value as TrafficGeneratorKind,
                        },
                      }))
                    }
                    className={selectCls}
                  >
                    {(plugins.traffic ?? ["poisson", "periodic", "burst_storm"]).map((n) => (
                      <option key={n} value={n}>
                        {formatPluginName(n)}
                      </option>
                    ))}
                  </select>
                </label>
                {draft.traffic.generator === "burst_storm" && (
                  <>
                    <label className="block">
                      <span className="text-xs text-slate-600 dark:text-slate-400">风暴起始时隙</span>
                      <input
                        type="number"
                        min={0}
                        value={draft.traffic.storm_start_slot}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: { ...p.traffic, storm_start_slot: Number(e.target.value) || 0 },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                    <label className="block">
                      <span className="text-xs text-slate-600 dark:text-slate-400">风暴结束时隙</span>
                      <input
                        type="number"
                        min={1}
                        value={draft.traffic.storm_end_slot}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              storm_end_slot: Math.max(
                                p.traffic.storm_start_slot + 1,
                                Number(e.target.value) || 1
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                    <label className="block">
                      <span className="text-xs text-slate-600 dark:text-slate-400">单船短消息突发数</span>
                      <input
                        type="number"
                        min={1}
                        max={20}
                        value={draft.traffic.storm_msgs_per_vessel}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              storm_msgs_per_vessel: Math.max(1, Number(e.target.value) || 1),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                  </>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2">
                  <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                    AIS & ASM 业务速率
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="block">
                      <span className="text-[11px] text-slate-500">AIS RATDMA (条/船·分)</span>
                      <input
                        type="number"
                        step="0.05"
                        min={0}
                        value={draft.traffic.ais_ratdma_rate_per_vessel_per_min}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              ais_ratdma_rate_per_vessel_per_min: Math.max(
                                0,
                                Number(e.target.value) || 0
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-500">ASM 短消息 (条/船·分)</span>
                      <input
                        type="number"
                        step="0.1"
                        min={0}
                        value={draft.traffic.asm_short_rate_per_vessel_per_min}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              asm_short_rate_per_vessel_per_min: Math.max(
                                0,
                                Number(e.target.value) || 0
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-500">ASM 净荷 (bits)</span>
                      <input
                        type="number"
                        min={32}
                        max={12000}
                        value={draft.traffic.asm_payload_bits}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              asm_payload_bits: Math.max(32, Number(e.target.value) || 512),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-500">ASM 寻址比例 (0–1)</span>
                      <input
                        type="number"
                        step="0.1"
                        min={0}
                        max={1}
                        value={draft.traffic.asm_addressed_ratio}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              asm_addressed_ratio: Math.min(
                                1,
                                Math.max(0, Number(e.target.value) || 0)
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                  </div>
                </div>

                <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2">
                  <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                    VDE-TER 地面业务速率
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="block">
                      <span className="text-[11px] text-slate-500">短消息率 (条/船·分)</span>
                      <input
                        type="number"
                        step="0.1"
                        min={0}
                        value={draft.traffic.vde_ter_short_rate_per_vessel_per_min}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              vde_ter_short_rate_per_vessel_per_min: Math.max(
                                0,
                                Number(e.target.value) || 0
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-500">短消息大小 (B)</span>
                      <input
                        type="number"
                        min={1}
                        max={650}
                        value={draft.traffic.vde_ter_short_payload_bytes}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              vde_ter_short_payload_bytes: Math.max(
                                1,
                                Number(e.target.value) || 120
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-500">长报文率 (次/船·分)</span>
                      <input
                        type="number"
                        step="0.05"
                        min={0}
                        value={draft.traffic.vde_ter_long_rate_per_vessel_per_min}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              vde_ter_long_rate_per_vessel_per_min: Math.max(
                                0,
                                Number(e.target.value) || 0
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                    <label className="block">
                      <span className="text-[11px] text-slate-500">长报文大小 (B)</span>
                      <input
                        type="number"
                        step="512"
                        min={64}
                        value={draft.traffic.vde_ter_long_payload_bytes}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              vde_ter_long_payload_bytes: Math.max(
                                64,
                                Number(e.target.value) || 4096
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </label>
                  </div>
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2">
                <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                  VDE-SAT 卫星上下行业务速率与变长短消息档位
                </div>
                <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
                  <label className="block">
                    <span className="text-[11px] text-slate-500">UL 短消息率 (条/船·分)</span>
                    <input
                      type="number"
                      step="0.05"
                      min={0}
                      value={draft.traffic.vde_sat_ul_short_rate_per_vessel_per_min}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          traffic: {
                            ...p.traffic,
                            vde_sat_ul_short_rate_per_vessel_per_min: Math.max(
                              0,
                              Number(e.target.value) || 0
                            ),
                          },
                        }))
                      }
                      className={inputCls}
                    />
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-500">UL 短消息标量大小 (B)</span>
                    <input
                      type="number"
                      min={1}
                      max={932}
                      value={draft.traffic.vde_sat_ul_short_payload_bytes}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          traffic: {
                            ...p.traffic,
                            vde_sat_ul_short_payload_bytes: Math.max(1, Number(e.target.value) || 5),
                          },
                        }))
                      }
                      className={inputCls}
                    />
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-500">
                      #37/#38 多档位净荷 (B, 逗号分隔)
                    </span>
                    <input
                      type="text"
                      placeholder="例如: 60, 240, 480, 800"
                      value={tiersText}
                      onChange={(e) => setTiersText(e.target.value)}
                      className={inputCls}
                    />
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-500">UL 长报文率 (次/船·分)</span>
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      value={draft.traffic.vde_sat_ul_long_rate_per_vessel_per_min}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          traffic: {
                            ...p.traffic,
                            vde_sat_ul_long_rate_per_vessel_per_min: Math.max(
                              0,
                              Number(e.target.value) || 0
                            ),
                          },
                        }))
                      }
                      className={inputCls}
                    />
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-500">UL 长报文大小 (B)</span>
                    <input
                      type="number"
                      step="512"
                      min={64}
                      value={draft.traffic.vde_sat_ul_long_payload_bytes}
                      onChange={(e) =>
                        updateDraft((p) => ({
                          ...p,
                          traffic: {
                            ...p.traffic,
                            vde_sat_ul_long_payload_bytes: Math.max(
                              64,
                              Number(e.target.value) || 2048
                            ),
                          },
                        }))
                      }
                      className={inputCls}
                    />
                  </label>
                  <label className="block">
                    <span className="text-[11px] text-slate-500">DL 长报文率 (次/分) / 大小 (B)</span>
                    <div className="grid grid-cols-2 gap-1">
                      <input
                        type="number"
                        step="0.2"
                        min={0}
                        value={draft.traffic.vde_sat_dl_long_rate_per_min}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              vde_sat_dl_long_rate_per_min: Math.max(
                                0,
                                Number(e.target.value) || 0
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                      <input
                        type="number"
                        step="1024"
                        min={64}
                        value={draft.traffic.vde_sat_dl_long_payload_bytes}
                        onChange={(e) =>
                          updateDraft((p) => ({
                            ...p,
                            traffic: {
                              ...p.traffic,
                              vde_sat_dl_long_payload_bytes: Math.max(
                                64,
                                Number(e.target.value) || 8192
                              ),
                            },
                          }))
                        }
                        className={inputCls}
                      />
                    </div>
                  </label>
                </div>
              </div>
            </div>
          )}

          {section === "phy_sla" && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">PER 物理层模型</span>
                  <select
                    value={draft.phy.per_model}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        phy: { ...p.phy, per_model: e.target.value as PerModelType },
                      }))
                    }
                    className={selectCls}
                  >
                    <option value="sigmoid">Sigmoid 平滑曲线（推荐）</option>
                    <option value="step">门限阶跃模型</option>
                  </select>
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">传播模型</span>
                  <select
                    value={draft.phy.propagation_model}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        phy: { ...p.phy, propagation_model: e.target.value },
                      }))
                    }
                    className={selectCls}
                  >
                    {(plugins.propagation ?? ["maritime_two_ray"]).map((n) => (
                      <option key={n} value={n}>
                        {formatPluginName(n)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">船载电磁噪声模式</span>
                  <select
                    value={draft.phy.ship_noise_mode}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        phy: { ...p.phy, ship_noise_mode: e.target.value as ShipNoiseMode },
                      }))
                    }
                    className={selectCls}
                  >
                    <option value="ship_emi">船载 EMI 噪底 (-161 dBm/Hz)</option>
                    <option value="clean">洁净热噪底 (-168 dBm/Hz)</option>
                  </select>
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">阴影衰落标准差 (dB)</span>
                  <input
                    type="number"
                    step="0.5"
                    min={0}
                    max={20}
                    value={draft.phy.shadowing_std_db}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        phy: {
                          ...p.phy,
                          shadowing_std_db: Math.max(0, Number(e.target.value) || 0),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">
                    星载外部同频干扰 I0 (dBW/Hz, 留空关闭)
                  </span>
                  <input
                    type="number"
                    step="1"
                    min={-230}
                    max={-140}
                    placeholder="如 -199"
                    value={draft.phy.sat_external_i0_dbw_hz ?? ""}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        phy: {
                          ...p.phy,
                          sat_external_i0_dbw_hz:
                            e.target.value.trim() === "" ? null : Number(e.target.value),
                        },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
              </div>

              <div className="flex flex-wrap gap-6 pt-1 text-xs text-slate-700 dark:text-slate-300">
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={draft.phy.colocated_half_duplex}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        phy: { ...p.phy, colocated_half_duplex: e.target.checked },
                      }))
                    }
                  />
                  <span>共址半双工自干扰阻塞</span>
                </label>
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={draft.phy.enforce_tbb_spectrum_sharing}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        phy: { ...p.phy, enforce_tbb_spectrum_sharing: e.target.checked },
                      }))
                    }
                  />
                  <span>TBB 控制区内频谱共享保护（Pair C–F）</span>
                </label>
              </div>

              <div className="border-t border-slate-200 dark:border-slate-800 pt-3 grid grid-cols-2 md:grid-cols-4 gap-3">
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">最低 PDR (0–1)</span>
                  <input
                    type="number"
                    step="0.01"
                    min={0}
                    max={1}
                    value={draft.sla.min_pdr}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        sla: { ...p.sla, min_pdr: Number(e.target.value) || 0.9 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">最大均值时延 (s)</span>
                  <input
                    type="number"
                    step="1"
                    min={0.5}
                    value={draft.sla.max_avg_latency_s}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        sla: { ...p.sla, max_avg_latency_s: Number(e.target.value) || 5 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">最大 P95 时延 (s)</span>
                  <input
                    type="number"
                    step="1"
                    min={1}
                    value={draft.sla.max_p95_latency_s}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        sla: { ...p.sla, max_p95_latency_s: Number(e.target.value) || 10 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-600 dark:text-slate-400">AIS 负载上限 (0–1)</span>
                  <input
                    type="number"
                    step="0.05"
                    min={0.1}
                    max={1}
                    value={draft.sla.max_ais_channel_load}
                    onChange={(e) =>
                      updateDraft((p) => ({
                        ...p,
                        sla: { ...p.sla, max_ais_channel_load: Number(e.target.value) || 0.5 },
                      }))
                    }
                    className={inputCls}
                  />
                </label>
              </div>
            </div>
          )}

          {section === "source" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs text-slate-600 dark:text-slate-400">
                  支持直接粘贴或修改 YAML / JSON 配置，点击校验后将同步回上方可视化表单
                </span>
                <button
                  type="button"
                  disabled={validating}
                  onClick={() => void handleValidateSource()}
                  className="px-3 py-1 rounded-md text-xs font-medium border border-blue-600/40 bg-blue-50 dark:bg-blue-500/15 text-blue-700 dark:text-blue-300"
                >
                  {validating ? "校验中..." : "校验并同步到表单"}
                </button>
              </div>
              <textarea
                aria-label="场景 YAML/JSON 源码"
                rows={15}
                spellCheck={false}
                value={sourceText}
                onChange={(e) => {
                  setSourceText(e.target.value);
                  setValidationResult(null);
                }}
                className="w-full rounded-lg bg-slate-50 dark:bg-canvas-dark border border-slate-300 dark:border-slate-700 p-3 font-mono text-xs text-slate-900 dark:text-slate-100 focus:border-blue-500 focus:outline-none"
              />
              {validationResult && !validationResult.valid && (
                <div className="rounded-lg border border-red-200 dark:border-red-500/40 bg-red-50 dark:bg-red-500/10 p-3 text-xs text-red-700 dark:text-red-300">
                  <ul className="list-disc pl-4 space-y-0.5 font-mono">
                    {validationResult.errors.map((e, i) => (
                      <li key={i}>{e}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 border-t border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 bg-slate-50/70 dark:bg-subtle-dark/40 rounded-b-xl">
          <span className="text-[11px] text-slate-500 dark:text-slate-400">
            {isEditingBuiltin
              ? "内置预设为只读：可临时应用到工作台，或另存为个人自定义场景持久化保存。"
              : "自定义场景将持久化保存在 scenarios/custom/<id>.yaml 中，刷新页面后依然保留。"}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleApplyOnly}
              className="px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-300 dark:border-slate-700 bg-white dark:bg-surface-dark text-slate-700 dark:text-slate-200 hover:border-blue-500"
            >
              仅临时应用
            </button>
            {isEditingCustom && (
              <button
                type="button"
                disabled={saving}
                onClick={() => void handleSaveExisting()}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {saving ? "保存中..." : "保存修改"}
              </button>
            )}
            {(isCreatingNew || isEditingBuiltin) && (
              <button
                type="button"
                disabled={saving}
                onClick={() => void handleSaveAsNew()}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {saving ? "保存中..." : "保存为自定义场景"}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
