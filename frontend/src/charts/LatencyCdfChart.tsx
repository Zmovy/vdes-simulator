import type { EChartsOption } from "echarts";
import type { LatencyCdfPoint } from "../api/types";
import { EChartBox } from "./EChartBox";

export interface LatencyCdfChartProps {
  points: LatencyCdfPoint[];
}

export function buildLatencyCdfOption(points: LatencyCdfPoint[]): EChartsOption {
  const data = points.map((p) => [p.latency_s, Number((p.cdf * 100).toFixed(2))]);
  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#e2e8f0", fontSize: 12 },
    },
    grid: { left: 52, right: 24, top: 28, bottom: 42 },
    xAxis: {
      type: "value",
      name: "Latency (s)",
      nameLocation: "middle",
      nameGap: 26,
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      axisLine: { lineStyle: { color: "#334155" } },
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      min: 0,
      max: 100,
      name: "CDF (%)",
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    series: [
      {
        name: "Empirical Latency CDF",
        type: "line",
        data,
        smooth: 0.1,
        symbol: "circle",
        symbolSize: 5,
        itemStyle: { color: "#a78bfa" },
        lineStyle: { color: "#a78bfa", width: 2.2 },
        areaStyle: { color: "rgba(167, 139, 250, 0.14)" },
        markLine: {
          silent: true,
          symbol: ["none", "none"],
          data: [
            {
              yAxis: 50,
              lineStyle: { color: "#64748b", type: "dotted" },
              label: { color: "#94a3b8", formatter: "P50" },
            },
            {
              yAxis: 95,
              lineStyle: { color: "#f59e0b", type: "dashed" },
              label: { color: "#fbbf24", formatter: "P95" },
            },
          ],
        },
      },
    ],
  };
}

export function LatencyCdfChart({ points }: LatencyCdfChartProps) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Empirical Access / End-to-End Latency CDF
        </h3>
        <span className="text-[11px] font-mono text-slate-400">{points.length} quantiles</span>
      </div>
      {points.length === 0 ? (
        <div className="h-[240px] flex items-center justify-center text-xs font-mono text-slate-500">
          No latency samples recorded for this run.
        </div>
      ) : (
        <EChartBox option={buildLatencyCdfOption(points)} height={240} />
      )}
    </div>
  );
}
