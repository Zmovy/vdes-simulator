import type { EChartsOption } from "echarts";
import type { EfficiencyLossAttribution } from "../api/types";
import type { ThemeMode } from "../utils/labels";
import { buildBaseTooltip, getChartPalette } from "./chartTheme";
import { EChartBox } from "./EChartBox";

export interface EfficiencyLossChartProps {
  attribution: EfficiencyLossAttribution | null;
  theme?: ThemeMode;
}

interface LossSegment {
  key: string;
  name: string;
  desc: string;
  kbps: number;
  pct: number;
  color: string;
}

function extractLossSegments(
  attribution: EfficiencyLossAttribution,
  theme: ThemeMode = "light"
): LossSegment[] {
  const p = getChartPalette(theme);
  const total = Math.max(attribution.theoretical_upper_bound_kbps, 1e-6);
  const items = [
    {
      key: "goodput",
      name: "实际有效吞吐",
      desc: "最终成功交付应用层的有效比特率",
      kbps: attribution.measured_throughput_kbps,
      color: p.effGoodput,
    },
    {
      key: "signaling",
      name: "协议信令与帧头开销",
      desc: "BBSC/ASC/DSCH 控制信道及分片头 CRC 开销",
      kbps: attribution.signaling_overhead_kbps,
      color: p.effSignaling,
    },
    {
      key: "collision",
      name: "随机接入碰撞与退避",
      desc: "RATDMA / RAC 同频冲突及退避窗折损",
      kbps: attribution.collision_and_backoff_loss_kbps,
      color: p.effCollision,
    },
    {
      key: "phy_arq",
      name: "物理层误包与 ARQ 重传",
      desc: "低 SINR 译码失败与选择性重传占用",
      kbps: attribution.phy_error_and_arq_loss_kbps,
      color: p.effPhyArq,
    },
    {
      key: "quiet_preempt",
      name: "静默期与跨系统抢占",
      desc: "ASM 静默期及多模高优先级 P1>P4 抢占折损",
      kbps: attribution.quiet_and_preemption_loss_kbps,
      color: p.effQuietPreempt,
    },
    {
      key: "idle",
      name: "空闲与未满载余量",
      desc: "当前业务负载未占满的可用时隙余量",
      kbps: attribution.idle_or_underload_gap_kbps,
      color: p.effIdle,
    },
  ];

  return items.map((item) => ({
    ...item,
    pct: Math.max(0, (item.kbps / total) * 100),
  }));
}

export function buildEfficiencyLossOption(
  attribution: EfficiencyLossAttribution,
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const segments = extractLossSegments(attribution, theme);
  const maxVal = Number(Math.max(attribution.theoretical_upper_bound_kbps, 0.1).toFixed(2));

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: "transparent" },
      },
      formatter: () => {
        const rows = segments.map(
          (seg) =>
            `<div style="display:flex;align-items:center;justify-content:space-between;gap:14px;margin:2px 0">
              <span style="display:inline-flex;align-items:center;gap:6px">
                <span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${seg.color}"></span>
                ${seg.name}
              </span>
              <span style="font-family:monospace;font-weight:600">${seg.kbps.toFixed(2)} kbps (${seg.pct.toFixed(1)}%)</span>
            </div>`
        );
        return [
          `<div style="font-weight:600;margin-bottom:6px">理论容量预算拆解（上限 ${maxVal.toFixed(
            1
          )} kbps）</div>`,
          ...rows,
        ].join("");
      },
    },
    grid: { left: 12, right: 38, top: 14, bottom: 28, containLabel: true },
    xAxis: {
      type: "value",
      min: 0,
      max: maxVal,
      splitNumber: 4,
      splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
      axisLine: { lineStyle: { color: p.axisLine } },
      axisLabel: {
        color: p.textSecondary,
        fontSize: 11,
        formatter: (v: number) => `${v} kbps`,
      },
    },
    yAxis: {
      type: "category",
      data: ["容量构成"],
      show: false,
    },
    series: segments.map((seg) => ({
      name: seg.name,
      type: "bar" as const,
      stack: "capacity-budget",
      barWidth: 32,
      data: [Number(seg.kbps.toFixed(3))],
      itemStyle: { color: seg.color },
    })),
  };
}

export function EfficiencyLossChart({
  attribution,
  theme = "light",
}: EfficiencyLossChartProps) {
  const segments = attribution ? extractLossSegments(attribution, theme) : [];

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] flex flex-col">
      <div className="flex flex-wrap items-baseline justify-between gap-2 mb-1">
        <div>
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            容量效率折损归因
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            分解理论容量上限到实际有效吞吐之间的各类协议与物理层损耗
          </p>
        </div>
        {attribution && (
          <span className="text-xs font-mono font-medium text-teal-700 dark:text-teal-300 tabular-nums shrink-0">
            有效利用率 {(attribution.efficiency_ratio * 100).toFixed(1)}% · 上限{" "}
            {attribution.theoretical_upper_bound_kbps.toFixed(1)} kbps
          </span>
        )}
      </div>

      {!attribution ? (
        <div className="flex-1 min-h-[240px] flex items-center justify-center text-xs text-slate-500 dark:text-slate-400">
          运行单次仿真或扫参分析后，展示理论容量折损归因明细。
        </div>
      ) : (
        <div className="flex-1 flex flex-col justify-between gap-3 pt-1">
          <EChartBox option={buildEfficiencyLossOption(attribution, theme)} height={92} />

          {/* Explicit Chinese Legend + Exact kbps & Percentage Breakdown */}
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {segments.map((seg) => (
              <div
                key={seg.key}
                title={seg.desc}
                className="rounded-lg border border-slate-200/80 dark:border-slate-800 bg-slate-50/75 dark:bg-subtle-dark/60 px-2.5 py-2"
              >
                <div className="flex items-start gap-1.5 min-w-0">
                  <span
                    className="mt-1 h-2.5 w-2.5 rounded-sm shrink-0"
                    style={{ backgroundColor: seg.color }}
                  />
                  <span className="text-[11px] font-medium leading-snug text-slate-700 dark:text-slate-200">
                    {seg.name}
                  </span>
                </div>
                <div className="mt-1 flex items-baseline justify-between gap-1 font-mono tabular-nums">
                  <span className="text-xs font-semibold text-slate-900 dark:text-slate-100">
                    {seg.kbps.toFixed(2)} kbps
                  </span>
                  <span className="text-[11px] text-slate-500 dark:text-slate-400">
                    {seg.pct.toFixed(1)}%
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
