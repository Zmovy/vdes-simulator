import type { EChartsOption } from "echarts";
import type { LatencyCdfPoint } from "../api/types";
import type { ThemeMode } from "../utils/labels";
import { buildBaseTooltip, getChartPalette } from "./chartTheme";
import { EChartBox } from "./EChartBox";

export interface LatencyCdfChartProps {
  points: LatencyCdfPoint[];
  p50Override?: number | null;
  p95Override?: number | null;
  theme?: ThemeMode;
}

function interpolatePercentile(points: LatencyCdfPoint[], targetCdf: number): number | null {
  if (points.length === 0) return null;
  if (targetCdf <= points[0].cdf) return points[0].latency_s;
  for (let i = 1; i < points.length; i++) {
    const prev = points[i - 1];
    const curr = points[i];
    if (curr.cdf >= targetCdf) {
      const span = curr.cdf - prev.cdf;
      if (span <= 1e-9) return curr.latency_s;
      const ratio = (targetCdf - prev.cdf) / span;
      return prev.latency_s + ratio * (curr.latency_s - prev.latency_s);
    }
  }
  return points[points.length - 1]?.latency_s ?? null;
}

export function buildLatencyCdfOption(
  points: LatencyCdfPoint[],
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const data = points.map((pt) => [pt.latency_s, Number((pt.cdf * 100).toFixed(2))]);
  const p50Val = interpolatePercentile(points, 0.5);
  const p95Val = interpolatePercentile(points, 0.95);

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "axis",
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [];
        const val = (list[0] as { value?: [number, number] } | undefined)?.value;
        if (!val) return "";
        return [
          `<div style="font-weight:600;margin-bottom:3px">端到端时延分位点</div>`,
          `<div>端到端时延：<b>${Number(val[0]).toFixed(3)} s</b></div>`,
          `<div>累积分布概率 (CDF)：<b>${Number(val[1]).toFixed(1)}%</b></div>`,
        ].join("");
      },
    },
    // Generous right margin + insideEndTop labels prevent P50/P95 clipping at any viewport width
    grid: { left: 54, right: 64, top: 28, bottom: 44 },
    xAxis: {
      type: "value",
      name: "端到端时延 (s)",
      nameLocation: "middle",
      nameGap: 28,
      nameTextStyle: { color: p.textSecondary, fontSize: 11 },
      axisLine: { lineStyle: { color: p.axisLine } },
      splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    yAxis: {
      type: "value",
      min: 0,
      max: 100,
      name: "累积概率 (%)",
      nameTextStyle: { color: p.textSecondary, fontSize: 11 },
      splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    series: [
      {
        name: "实测时延 CDF",
        type: "line",
        data,
        smooth: 0.1,
        symbol: "circle",
        symbolSize: 4,
        showSymbol: false,
        itemStyle: { color: p.secondary },
        lineStyle: { color: p.secondary, width: 2.2 },
        areaStyle: { color: p.secondaryArea },
        markLine: {
          silent: true,
          animation: false,
          symbol: ["none", "none"],
          data: [
            {
              yAxis: 50,
              lineStyle: { color: p.neutral, type: "dotted", width: 1.4 },
              label: {
                show: true,
                position: "end",
                distance: 6,
                color: p.textSecondary,
                fontSize: 11,
                formatter: p50Val !== null ? `P50` : "P50",
              },
            },
            {
              yAxis: 95,
              lineStyle: { color: p.warning, type: "dashed", width: 1.5 },
              label: {
                show: true,
                position: "end",
                distance: 6,
                color: p.warning,
                fontSize: 11,
                fontWeight: 600,
                formatter: p95Val !== null ? `P95` : "P95",
              },
            },
          ],
        },
      },
    ],
  };
}

export function LatencyCdfChart({
  points,
  p50Override = null,
  p95Override = null,
  theme = "light",
}: LatencyCdfChartProps) {
  const p50 = p50Override ?? interpolatePercentile(points, 0.5);
  const p95 = p95Override ?? interpolatePercentile(points, 0.95);

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] flex flex-col">
      <div className="flex flex-wrap items-baseline justify-between gap-2 mb-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            端到端时延累积分布 (CDF)
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
            {p50 !== null && p95 !== null
              ? `中位时延 P50 = ${p50.toFixed(2)} s · 尾时延 P95 = ${p95.toFixed(2)} s`
              : "反映各分组接入与传输时延的整体分布特征"}
          </p>
        </div>
        <span className="text-[11px] font-mono text-slate-500 dark:text-slate-400 tabular-nums shrink-0">
          共 {points.length} 个分位点
        </span>
      </div>

      {points.length === 0 ? (
        <div className="flex-1 min-h-[240px] flex items-center justify-center text-xs text-slate-500 dark:text-slate-400">
          当前运行尚未记录到有效分组时延样本。
        </div>
      ) : (
        <EChartBox option={buildLatencyCdfOption(points, theme)} height={250} />
      )}
    </div>
  );
}
