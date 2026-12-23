import { useMemo, useState } from "react";
import * as echarts from "echarts";
import type {
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemParams,
  EChartsOption,
} from "echarts";
import type { SlotWaterfallEvent, WaterfallData, WaterfallEventStatus } from "../api/types";
import type { ThemeMode } from "../utils/labels";
import { buildBaseTooltip, getChartPalette } from "./chartTheme";
import { EChartBox } from "./EChartBox";

export const WATERFALL_LANES = [
  "ais1",
  "ais2",
  "ch75",
  "ch76",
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
  ch75: "CH 75 (长距 Msg 27)",
  ch76: "CH 76 (长距 Msg 27)",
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

/**
 * Draw order from bottom (lowest z) to top (highest z):
 * abnormal/critical events render on top of green success bursts so dense full-frame
 * views never hide collisions, preemptions, self-interference, or ARQ retransmissions.
 */
export const WATERFALL_DRAW_ORDER: readonly WaterfallEventStatus[] = [
  "quiet",
  "success",
  "signaling",
  "retransmit",
  "preempted",
  "self_interference",
  "collision",
];

const STATUS_Z_INDEX: Record<WaterfallEventStatus, number> = {
  quiet: 2,
  success: 3,
  signaling: 4,
  retransmit: 5,
  preempted: 6,
  self_interference: 7,
  collision: 8,
};

const MIN_VISIBLE_BAR_PX = 1.8;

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

export function formatFrameTimeRange(frameIndex: number): string {
  const pad = (val: number) => String(Math.max(0, val)).padStart(2, "0");
  return `${pad(frameIndex)}:00–${pad(frameIndex + 1)}:00`;
}

const ALL_STATUSES = Object.keys(WATERFALL_STATUS_META) as WaterfallEventStatus[];

export interface SlotWaterfallChartProps {
  waterfall: WaterfallData | null;
  theme?: ThemeMode;
}

interface CoordRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

function clipRectToCoordSys(target: CoordRect, bounds: CoordRect): CoordRect | undefined {
  if (typeof echarts.graphic?.clipRectByRect === "function") {
    return echarts.graphic.clipRectByRect(target, bounds);
  }
  const x = Math.max(target.x, bounds.x);
  const x2 = Math.min(target.x + target.width, bounds.x + bounds.width);
  const y = Math.max(target.y, bounds.y);
  const y2 = Math.min(target.y + target.height, bounds.y + bounds.height);
  if (x2 >= x && y2 >= y) {
    return { x, y, width: x2 - x, height: y2 - y };
  }
  return undefined;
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

  const series = WATERFALL_DRAW_ORDER.map((status) => {
    const meta = WATERFALL_STATUS_META[status];
    const items = byStatus.get(status) ?? [];
    const fillColor = getStatusColor(status, theme);

    return {
      name: meta.label,
      type: "custom" as const,
      clip: true,
      z: STATUS_Z_INDEX[status],
      progressive: 0,
      encode: {
        x: [0, 3],
        y: 1,
      },
      renderItem: (
        params: CustomSeriesRenderItemParams,
        api: CustomSeriesRenderItemAPI
      ) => {
        const startSlot = Number(api.value(0));
        const laneIdx = Number(api.value(1));
        const numSlots = Math.max(1, Number(api.value(2)) || 1);
        const endSlot = startSlot + numSlots;

        // Left-aligned [start_slot, start_slot + num_slots] in pixel space
        const startCoord = api.coord([startSlot, laneIdx]);
        const endCoord = api.coord([endSlot, laneIdx]);
        const rawStartX = startCoord[0];
        const rawEndX = endCoord[0];
        const rawSpan = Math.max(0, rawEndX - rawStartX);
        const oneSlotPx = rawSpan / numSlots;
        const gap = oneSlotPx >= 6 ? 1 : oneSlotPx >= 3 ? 0.5 : 0;
        const width = Math.max(MIN_VISIBLE_BAR_PX, rawSpan - gap);

        const bandSize = api.size ? api.size([0, 1]) : [0, 32];
        const bandHeight = Array.isArray(bandSize) ? Number(bandSize[1]) : 32;
        const barHeight = Math.max(10, Math.min(20, bandHeight * 0.54));
        const y = startCoord[1] - barHeight / 2;

        const coordSys = params.coordSys as unknown as CoordRect | undefined;
        const rawRect: CoordRect = { x: rawStartX, y, width, height: barHeight };
        const clipped = coordSys ? clipRectToCoordSys(rawRect, coordSys) : rawRect;

        if (!clipped || clipped.width <= 0 || clipped.height <= 0) {
          return;
        }

        return {
          type: "rect" as const,
          shape: {
            x: clipped.x,
            y: clipped.y,
            width: clipped.width,
            height: clipped.height,
            r: clipped.width >= 4 ? 1.5 : 0,
          },
          style: {
            fill: fillColor,
            opacity: 0.92,
          },
        };
      },
      data: items.map((ev) => {
        const span = Math.max(1, ev.num_slots || 1);
        return {
          value: [ev.slot, laneIdxByName.get(ev.lane) ?? 0, span, ev.slot + span],
          meta: ev,
        };
      }),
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
        const span = Math.max(1, ev.num_slots || 1);
        const endSlot = Math.min(2249, ev.slot + span - 1);
        const slotDesc = span > 1 ? `${ev.slot}–${endSlot}` : `${ev.slot}`;
        const hexslot = Math.floor(ev.slot / 6);
        const tdmaCh = ev.slot % 6;
        const txCount = Math.max(1, ev.tx_count ?? 1);
        const collisionCount = Math.max(0, ev.collision_count ?? 0);
        const preemptedCount = Math.max(0, ev.preempted_count ?? 0);
        const sinrText =
          ev.sinr_db !== null
            ? ev.sinr_avg_db !== undefined &&
              ev.sinr_avg_db !== null &&
              txCount > 1 &&
              Math.abs(ev.sinr_avg_db - ev.sinr_db) >= 0.05
              ? `最差 ${ev.sinr_db} dB / 均值 ${ev.sinr_avg_db} dB`
              : `${ev.sinr_db} dB`
            : "—";

        const lines = [
          `<div style="font-weight:600;margin-bottom:4px">${WATERFALL_LANE_LABELS[ev.lane] ?? ev.lane} · ${WATERFALL_STATUS_META[ev.status].label}</div>`,
          `<div>UTC 第 ${ev.frame} 帧（${formatFrameTimeRange(ev.frame)}）· 时隙 ${slotDesc} / 2249（Hexslot ${hexslot}，TDMA 信道 ${tdmaCh}）</div>`,
        ];
        if (txCount > 1 || collisionCount > 0 || preemptedCount > 0) {
          const detailParts = [`本时隙并发发射：<b>${txCount}</b> 次`];
          if (collisionCount > 0) {
            detailParts.push(`冲突：<b>${collisionCount}</b> 次`);
          }
          if (preemptedCount > 0) {
            detailParts.push(`抢占：<b>${preemptedCount}</b> 次`);
          }
          lines.push(`<div>${detailParts.join(" · ")}</div>`);
        }
        lines.push(
          `<div>${txCount > 1 ? "代表发射节点" : "发射节点"}：#${ev.tx_node_id}（MMSI ${ev.mmsi}）· 占槽 ${span} 个</div>`,
          `<div>Link ID：${ev.link_id ?? "—"} · SINR：${sinrText}</div>`,
          `<div>消息类型：${ev.msg_type || ev.subsystem}</div>`
        );
        return lines.join("");
      },
    },
    grid: { left: 176, right: 24, top: 18, bottom: 76 },
    xAxis: {
      type: "value",
      min: 0,
      max: 2250,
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
      axisLabel: { color: p.textPrimary, fontSize: 11, margin: 12 },
    },
    dataZoom: [
      {
        type: "slider",
        xAxisIndex: 0,
        filterMode: "none",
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
        filterMode: "none",
      },
    ],
    series,
  };
}

export function SlotWaterfallChart({ waterfall, theme = "light" }: SlotWaterfallChartProps) {
  const frames = useMemo(() => {
    if (!waterfall) return [0];
    if (waterfall.captured_frames.length > 0) {
      return waterfall.captured_frames;
    }
    const total = waterfall.total_frames ?? 1;
    return total > 0 ? Array.from({ length: total }, (_, idx) => idx) : [0];
  }, [waterfall]);

  const [selectedFrame, setSelectedFrame] = useState<number>(frames[0]);
  const [enabledStatuses, setEnabledStatuses] = useState<Set<WaterfallEventStatus>>(
    () => new Set(ALL_STATUSES)
  );

  const activeFrame = frames.includes(selectedFrame) ? selectedFrame : frames[0];
  const activeFrameIdx = frames.indexOf(activeFrame);

  const eventCountByFrame = useMemo(() => {
    const counts = new Map<number, number>();
    for (const f of frames) {
      counts.set(f, 0);
    }
    if (!waterfall) return counts;
    if (waterfall.frame_event_counts) {
      for (const [k, v] of Object.entries(waterfall.frame_event_counts)) {
        const parsed = Number(k);
        if (!Number.isNaN(parsed)) {
          counts.set(parsed, v);
        }
      }
      return counts;
    }
    for (const ev of waterfall.events) {
      counts.set(ev.frame, (counts.get(ev.frame) ?? 0) + 1);
    }
    return counts;
  }, [waterfall, frames]);

  const rawRfCountByFrame = useMemo(() => {
    const counts = new Map<number, number>();
    if (!waterfall?.frame_raw_event_counts) return counts;
    for (const [k, v] of Object.entries(waterfall.frame_raw_event_counts)) {
      const parsed = Number(k);
      if (!Number.isNaN(parsed)) {
        counts.set(parsed, v);
      }
    }
    return counts;
  }, [waterfall]);

  const hasRawEventCounts = Boolean(
    waterfall?.frame_raw_event_counts &&
      Object.keys(waterfall.frame_raw_event_counts).length > 0
  );
  const rawFrameEventCount = eventCountByFrame.get(activeFrame) ?? 0;
  const totalRawRfEventsInFrame = rawRfCountByFrame.get(activeFrame) ?? rawFrameEventCount;

  const frameEventCount = useMemo(() => {
    if (!waterfall) return 0;
    return waterfall.events.filter(
      (ev) => ev.frame === activeFrame && enabledStatuses.has(ev.status)
    ).length;
  }, [waterfall, activeFrame, enabledStatuses]);

  const chartOption = useMemo(() => {
    if (!waterfall) return null;
    return buildSlotWaterfallOption(waterfall, activeFrame, enabledStatuses, theme);
  }, [waterfall, activeFrame, enabledStatuses, theme]);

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

  if (!waterfall || !chartOption) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-white/70 dark:bg-surface-dark/40 p-10 text-center text-xs text-slate-500 dark:text-slate-400">
        尚未采集到 2250 时隙瀑布数据。请先运行单次仿真或扫参分析以查看多通道射频时隙占用。
      </div>
    );
  }

  const totalFrames = waterfall.total_frames ?? frames.length;
  const useCompactSelect = frames.length > 5;

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            2250 时隙多信道占用瀑布图（60 s UTC 帧）
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
            {hasRawEventCounts
              ? `全帧 0–2249 完整统计 · 第 ${activeFrame} 帧（${formatFrameTimeRange(
                  activeFrame
                )}）共 ${frameEventCount.toLocaleString()} 个聚合时隙单元 / ${totalRawRfEventsInFrame.toLocaleString()} 条原始射频事件 · 支持滚轮或滑块缩放至单 Hexslot（6 时隙）或单时隙`
              : `第 ${activeFrame} 帧共 ${frameEventCount} 条射频事件（${formatFrameTimeRange(
                  activeFrame
                )}）· 支持鼠标滚轮或拖动底部滑块缩放至单 Hexslot（6 时隙）或单时隙（26.67 ms）`}
          </p>
        </div>

        {/* Multi-frame UTC switcher + semantic explanation */}
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-slate-500 dark:text-slate-400 whitespace-nowrap tabular-nums">
            每帧 = 1 分钟 UTC（2250 时隙）
            {totalFrames > frames.length ? ` · 已采集前 ${frames.length}/${totalFrames} 帧` : ""}
          </span>

          {useCompactSelect ? (
            <div className="flex items-center gap-1" role="group" aria-label="选择已采集 UTC 帧">
              <button
                type="button"
                disabled={activeFrameIdx <= 0}
                onClick={() => {
                  if (activeFrameIdx > 0) setSelectedFrame(frames[activeFrameIdx - 1]);
                }}
                className="px-2 py-1 rounded-md text-xs font-medium border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-subtle-dark text-slate-700 dark:text-slate-200 hover:border-blue-500 disabled:opacity-40 transition-colors"
              >
                上一帧
              </button>
              <select
                aria-label="选择 UTC 帧"
                value={activeFrame}
                onChange={(e) => setSelectedFrame(Number(e.target.value))}
                className="rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-canvas-dark px-2.5 py-1 text-xs font-medium text-slate-800 dark:text-slate-100 tabular-nums focus:border-blue-500 focus:outline-none"
              >
                {frames.map((f) => {
                  const cnt = eventCountByFrame.get(f) ?? 0;
                  return (
                    <option key={f} value={f}>
                      第 {f} 帧 ({formatFrameTimeRange(f)}) · {cnt} 条
                    </option>
                  );
                })}
              </select>
              <button
                type="button"
                disabled={activeFrameIdx < 0 || activeFrameIdx >= frames.length - 1}
                onClick={() => {
                  if (activeFrameIdx >= 0 && activeFrameIdx < frames.length - 1) {
                    setSelectedFrame(frames[activeFrameIdx + 1]);
                  }
                }}
                className="px-2 py-1 rounded-md text-xs font-medium border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-subtle-dark text-slate-700 dark:text-slate-200 hover:border-blue-500 disabled:opacity-40 transition-colors"
              >
                下一帧
              </button>
            </div>
          ) : (
            <div
              className="flex flex-wrap items-center gap-1.5"
              role="group"
              aria-label="选择已采集 UTC 帧"
            >
              {frames.map((f) => {
                const cnt = eventCountByFrame.get(f) ?? 0;
                return (
                  <button
                    key={f}
                    type="button"
                    title={`UTC 第 ${f} 帧 (${formatFrameTimeRange(f)}) · ${cnt} 条射频事件`}
                    onClick={() => setSelectedFrame(f)}
                    className={`px-2.5 py-1 rounded-md text-xs font-medium border transition-colors tabular-nums ${
                      f === activeFrame
                        ? "border-blue-600 dark:border-blue-400 bg-blue-50 dark:bg-blue-500/15 text-blue-700 dark:text-blue-300"
                        : "border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-subtle-dark text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
                    }`}
                  >
                    第 {f} 帧 ({formatFrameTimeRange(f)})
                  </button>
                );
              })}
            </div>
          )}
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

      {rawFrameEventCount === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-subtle-dark/40 px-3.5 py-2 text-xs text-slate-500 dark:text-slate-400">
          第 {activeFrame} 帧（{formatFrameTimeRange(activeFrame)}）：本帧无射频事件。
        </div>
      ) : frameEventCount === 0 ? (
        <div className="rounded-lg border border-dashed border-amber-200 dark:border-amber-500/30 bg-amber-50/60 dark:bg-amber-500/10 px-3.5 py-2 text-xs text-amber-800 dark:text-amber-300">
          当前状态筛选条件下无匹配事件（本帧共有 {rawFrameEventCount} 条原始射频事件）。
        </div>
      ) : null}

      <EChartBox option={chartOption} height={440} />
    </div>
  );
}
