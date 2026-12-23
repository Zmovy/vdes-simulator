import { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import type { SlotWaterfallEvent, WaterfallData, WaterfallEventStatus } from "../api/types";
import type { ThemeMode } from "../utils/labels";
import { buildBaseTooltip, getChartPalette } from "./chartTheme";
import { EChartBox } from "./EChartBox";

export const WATERFALL_LANES = [
  "ais1",
  "ais2",
  "ch75_76",
  "asm1",
  "asm2",
  "vde_ter_lower",
  "vde_ter_upper",
  "vde_sat_ul",
  "vde_sat_dl",
] as const;

export const WATERFALL_LANE_LABELS: Record<string, string> = {
  ais1: "AIS 1 (161.975 MHz)",
  ais2: "AIS 2 (162.025 MHz)",
  ch75_76: "CH 75/76 (长距 Msg 27)",
  asm1: "ASM 1 (161.950 MHz)",
  asm2: "ASM 2 (162.000 MHz)",
  vde_ter_lower: "VDE-TER 下行/低频段",
  vde_ter_upper: "VDE-TER 上行/高频段",
  vde_sat_ul: "VDE-SAT 卫星上行",
  vde_sat_dl: "VDE-SAT 卫星下行",
};

export const WATERFALL_STATUS_META: Record<
  WaterfallEventStatus,
  { label: string; color: string }
> = {
  success: { label: "成功发射", color: "#059669" },
  collision: { label: "同频冲突", color: "#dc2626" },
  retransmit: { label: "ARQ 重传", color: "#d97706" },
  signaling: { label: "控制信令 (BBSC/ASC/DSCH)", color: "#2563eb" },
  quiet: { label: "强制静默期", color: "#64748b" },
  preempted: { label: "跨系统抢占 (P1>P4)", color: "#7c3aed" },
  self_interference: { label: "半双工自干扰", color: "#be185d" },
};

function getStatusColor(status: WaterfallEventStatus, theme: ThemeMode): string {
  const p = getChartPalette(theme);
  switch (status) {
    case "success":
      return p.wfSuccess;
    case "collision":
      return p.wfCollision;
    case "retransmit":
      return p.wfRetransmit;
    case "signaling":
      return p.wfSignaling;
    case "quiet":
      return p.wfQuiet;
    case "preempted":
      return p.wfPreempted;
    case "self_interference":
      return p.wfSelfInterference;
  }
}

const ALL_STATUSES = Object.keys(WATERFALL_STATUS_META) as WaterfallEventStatus[];

export interface SlotWaterfallChartProps {
  waterfall: WaterfallData | null;
  theme?: ThemeMode;
}

export function buildSlotWaterfallOption(
  waterfall: WaterfallData,
  selectedFrame: number,
  enabledStatuses: ReadonlySet<WaterfallEventStatus> = new Set(ALL_STATUSES),
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const lanes = waterfall.lanes.length > 0 ? waterfall.lanes : [...WATERFALL_LANES];
  const laneIdxByName = new Map(lanes.map((lane, idx) => [lane, idx]));

  const byStatus = new Map<WaterfallEventStatus, SlotWaterfallEvent[]>();
  for (const st of ALL_STATUSES) {
    byStatus.set(st, []);
  }
  for (const ev of waterfall.events) {
    if (ev.frame !== selectedFrame) continue;
    if (!enabledStatuses.has(ev.status)) continue;
    if (!laneIdxByName.has(ev.lane)) continue;
    byStatus.get(ev.status)?.push(ev);
  }

  const series = ALL_STATUSES.map((status) => {
    const meta = WATERFALL_STATUS_META[status];
    const items = byStatus.get(status) ?? [];
    return {
      name: meta.label,
      type: "scatter" as const,
      symbol: "rect",
      symbolSize: (val: number[]) => [Math.max(4, Math.min(28, (val[2] || 1) * 4)), 14],
      itemStyle: { color: getStatusColor(status, theme), opacity: 0.92 },
      large: true,
      largeThreshold: 500,
      data: items.map((ev) => ({
        value: [ev.slot, laneIdxByName.get(ev.lane) ?? 0, ev.num_slots],
        meta: ev,
      })),
    };
  });

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "item",
      formatter: (params: unknown) => {
        const param = params as { data?: { meta?: SlotWaterfallEvent } };
        const ev = param.data?.meta;
        if (!ev) return "";
        const hexslot = Math.floor(ev.slot / 6);
        const tdmaCh = ev.slot % 6;
        return [
          `<div style="font-weight:600;margin-bottom:4px">${WATERFALL_LANE_LABELS[ev.lane] ?? ev.lane} · ${WATERFALL_STATUS_META[ev.status].label}</div>`,
          `<div>UTC 第 ${ev.frame} 帧 · 时隙 ${ev.slot} / 2249（Hexslot ${hexslot}，TDMA 信道 ${tdmaCh}）</div>`,
          `<div>发射节点：#${ev.tx_node_id}（MMSI ${ev.mmsi}）· 占槽 ${ev.num_slots} 个</div>`,
          `<div>Link ID：${ev.link_id ?? "—"} · SINR：${ev.sinr_db !== null ? `${ev.sinr_db} dB` : "—"}</div>`,
          `<div>消息类型：${ev.msg_type || ev.subsystem}</div>`,
        ].join("");
      },
    },
    grid: { left: 158, right: 24, top: 18, bottom: 74 },
    xAxis: {
      type: "value",
      min: 0,
      max: 2249,
      name: "UTC 帧时隙编号（0 – 2249 · 26.67 ms/槽）",
      nameLocation: "middle",
      nameGap: 28,
      nameTextStyle: { color: p.textSecondary, fontSize: 11 },
      axisLine: { lineStyle: { color: p.axisLine } },
      splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    yAxis: {
      type: "category",
      data: lanes.map((l) => WATERFALL_LANE_LABELS[l] ?? l),
      axisLine: { lineStyle: { color: p.axisLine } },
      axisTick: { show: false },
      splitArea: {
        show: true,
        areaStyle: { color: [p.splitAreaEven, p.splitAreaOdd] },
      },
      axisLabel: { color: p.textPrimary, fontSize: 11 },
    },
    dataZoom: [
      {
        type: "slider",
        xAxisIndex: 0,
        bottom: 8,
        height: 22,
        borderColor: p.dataZoomBorder,
        backgroundColor: p.dataZoomBg,
        fillerColor: p.dataZoomFiller,
        textStyle: { color: p.textSecondary, fontSize: 11 },
      },
      {
        type: "inside",
        xAxisIndex: 0,
      },
    ],
    series,
  };
}

export function SlotWaterfallChart({ waterfall, theme = "light" }: SlotWaterfallChartProps) {
  const frames = waterfall?.captured_frames.length ? waterfall.captured_frames : [0];
  const [selectedFrame, setSelectedFrame] = useState<number>(frames[0]);
  const [enabledStatuses, setEnabledStatuses] = useState<Set<WaterfallEventStatus>>(
    () => new Set(ALL_STATUSES)
  );

  const activeFrame = frames.includes(selectedFrame) ? selectedFrame : frames[0];

  const frameEventCount = useMemo(() => {
    if (!waterfall) return 0;
    return waterfall.events.filter(
      (ev) => ev.frame === activeFrame && enabledStatuses.has(ev.status)
    ).length;
  }, [waterfall, activeFrame, enabledStatuses]);

  const toggleStatus = (status: WaterfallEventStatus) => {
    setEnabledStatuses((prev) => {
      const next = new Set(prev);
      if (next.has(status)) {
        next.delete(status);
      } else {
        next.add(status);
      }
      return next;
    });
  };

  if (!waterfall) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-white/70 dark:bg-surface-dark/40 p-10 text-center text-xs text-slate-500 dark:text-slate-400">
        尚未采集到 2250 时隙瀑布数据。请先运行单次仿真或扫参分析以查看多通道射频时隙占用。
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            2250 时隙多信道占用瀑布图（60 s UTC 帧）
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
            第 {activeFrame} 帧共 {frameEventCount} 条射频事件 · 支持鼠标滚轮或拖动底部滑块缩放至单
            Hexslot（6 时隙）或单时隙（26.67 ms）
          </p>
        </div>

        {/* Frame selector */}
        <div className="flex items-center gap-1.5" role="group" aria-label="选择已采集 UTC 帧">
          {frames.map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => setSelectedFrame(f)}
              className={`px-2.5 py-1 rounded-md text-xs font-medium border transition-colors tabular-nums ${
                f === activeFrame
                  ? "border-blue-600 dark:border-blue-400 bg-blue-50 dark:bg-blue-500/15 text-blue-700 dark:text-blue-300"
                  : "border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-subtle-dark text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
              }`}
            >
              第 {f} 帧
            </button>
          ))}
        </div>
      </div>

      {/* Semantic Status Filter Legend */}
      <div className="flex flex-wrap items-center gap-1.5">
        {ALL_STATUSES.map((status) => {
          const meta = WATERFALL_STATUS_META[status];
          const active = enabledStatuses.has(status);
          return (
            <button
              key={status}
              type="button"
              onClick={() => toggleStatus(status)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs border transition-all ${
                active
                  ? "border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-subtle-dark text-slate-800 dark:text-slate-200"
                  : "border-slate-200/60 dark:border-slate-800 bg-transparent text-slate-400 dark:text-slate-500 opacity-55"
              }`}
            >
              <span
                className="h-2.5 w-2.5 rounded-sm inline-block shrink-0"
                style={{ backgroundColor: getStatusColor(status, theme) }}
              />
              {meta.label}
            </button>
          );
        })}
      </div>

      <EChartBox
        option={buildSlotWaterfallOption(waterfall, activeFrame, enabledStatuses, theme)}
        height={440}
      />
    </div>
  );
}
