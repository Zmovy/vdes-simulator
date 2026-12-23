import { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import type { SlotWaterfallEvent, WaterfallData, WaterfallEventStatus } from "../api/types";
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
  ais1: "AIS 1 (161.975)",
  ais2: "AIS 2 (162.025)",
  ch75_76: "CH 75/76 (Msg 27)",
  asm1: "ASM 1 (161.950)",
  asm2: "ASM 2 (162.000)",
  vde_ter_lower: "VDE-TER Lower",
  vde_ter_upper: "VDE-TER Upper",
  vde_sat_ul: "VDE-SAT UL",
  vde_sat_dl: "VDE-SAT DL",
};

export const WATERFALL_STATUS_META: Record<
  WaterfallEventStatus,
  { label: string; color: string }
> = {
  success: { label: "Success TX", color: "#10b981" },
  collision: { label: "Collision", color: "#f43f5e" },
  retransmit: { label: "ARQ Retransmit", color: "#f59e0b" },
  signaling: { label: "BBSC / ASC / DSCH", color: "#38bdf8" },
  quiet: { label: "Quiet Time", color: "#94a3b8" },
  preempted: { label: "Preempted (P1>P4)", color: "#c084fc" },
  self_interference: { label: "Self-Interference", color: "#fb7185" },
};

const ALL_STATUSES = Object.keys(WATERFALL_STATUS_META) as WaterfallEventStatus[];

export interface SlotWaterfallChartProps {
  waterfall: WaterfallData | null;
}

export function buildSlotWaterfallOption(
  waterfall: WaterfallData,
  selectedFrame: number,
  enabledStatuses: ReadonlySet<WaterfallEventStatus> = new Set(ALL_STATUSES)
): EChartsOption {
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
      itemStyle: { color: meta.color, opacity: 0.9 },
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
      trigger: "item",
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#e2e8f0", fontSize: 11, fontFamily: "monospace" },
      formatter: (params: unknown) => {
        const p = params as { data?: { meta?: SlotWaterfallEvent } };
        const ev = p.data?.meta;
        if (!ev) return "";
        const hexslot = Math.floor(ev.slot / 6);
        const tdmaCh = ev.slot % 6;
        return [
          `<b>${WATERFALL_LANE_LABELS[ev.lane] ?? ev.lane}</b> · ${WATERFALL_STATUS_META[ev.status].label}`,
          `Frame ${ev.frame} | Slot ${ev.slot} / 2249 (Hex ${hexslot}, TDMA ${tdmaCh})`,
          `TX Node: ${ev.tx_node_id} (MMSI ${ev.mmsi}) | Len: ${ev.num_slots} slot(s)`,
          `Link ID: ${ev.link_id ?? "N/A"} | SINR: ${ev.sinr_db !== null ? `${ev.sinr_db} dB` : "N/A"}`,
          `Msg: ${ev.msg_type || ev.subsystem}`,
        ].join("<br/>");
      },
    },
    grid: { left: 132, right: 24, top: 20, bottom: 68 },
    xAxis: {
      type: "value",
      min: 0,
      max: 2249,
      name: "UTC Frame Slot Index (0 .. 2249 · 26.67 ms/slot)",
      nameLocation: "middle",
      nameGap: 26,
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      axisLine: { lineStyle: { color: "#334155" } },
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    yAxis: {
      type: "category",
      data: lanes.map((l) => WATERFALL_LANE_LABELS[l] ?? l),
      axisLine: { lineStyle: { color: "#334155" } },
      splitArea: {
        show: true,
        areaStyle: { color: ["rgba(15, 23, 42, 0.45)", "rgba(30, 41, 59, 0.25)"] },
      },
      axisLabel: { color: "#cbd5e1", fontSize: 11, fontFamily: "monospace" },
    },
    dataZoom: [
      {
        type: "slider",
        xAxisIndex: 0,
        bottom: 8,
        height: 20,
        borderColor: "#334155",
        backgroundColor: "#0f172a",
        fillerColor: "rgba(56, 189, 248, 0.2)",
        textStyle: { color: "#94a3b8" },
      },
      {
        type: "inside",
        xAxisIndex: 0,
      },
    ],
    series,
  };
}

export function SlotWaterfallChart({ waterfall }: SlotWaterfallChartProps) {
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
      <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-8 text-center text-xs font-mono text-slate-400">
        No 2250-slot waterfall telemetry captured yet. Run a simulation or sweep with
        capture_waterfall_frames &gt;= 1.
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            2250-Slot Multi-Channel RF Occupancy Waterfall (60 s UTC Frame)
          </h3>
          <p className="text-[11px] font-mono text-slate-400 mt-0.5">
            {frameEventCount} events in Frame {activeFrame} · Scroll / drag slider to zoom down to
            single Hexslot (6 slots) or 26.67 ms slot
          </p>
        </div>

        {/* Frame selector */}
        <div className="flex items-center gap-1.5" role="group" aria-label="Captured UTC frame">
          {frames.map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => setSelectedFrame(f)}
              className={`px-2.5 py-1 rounded text-xs font-mono border transition-colors ${
                f === activeFrame
                  ? "border-sky-500 bg-sky-500/20 text-sky-300"
                  : "border-slate-700 bg-slate-950 text-slate-400 hover:text-slate-200"
              }`}
            >
              Frame {f}
            </button>
          ))}
        </div>
      </div>

      {/* Semantic Status Filter Legend */}
      <div className="flex flex-wrap items-center gap-2">
        {ALL_STATUSES.map((status) => {
          const meta = WATERFALL_STATUS_META[status];
          const active = enabledStatuses.has(status);
          return (
            <button
              key={status}
              type="button"
              onClick={() => toggleStatus(status)}
              className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-mono border transition-opacity ${
                active
                  ? "border-slate-700 bg-slate-950 text-slate-200"
                  : "border-slate-800 bg-slate-950/40 text-slate-500 opacity-50"
              }`}
            >
              <span
                className="h-2.5 w-2.5 rounded-sm inline-block"
                style={{ backgroundColor: meta.color }}
              />
              {meta.label}
            </button>
          );
        })}
      </div>

      <EChartBox
        option={buildSlotWaterfallOption(waterfall, activeFrame, enabledStatuses)}
        height={420}
      />
    </div>
  );
}
