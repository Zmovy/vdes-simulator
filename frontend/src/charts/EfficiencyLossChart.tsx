import type { EChartsOption } from "echarts";
import type { EfficiencyLossAttribution } from "../api/types";
import { EChartBox } from "./EChartBox";

export interface EfficiencyLossChartProps {
  attribution: EfficiencyLossAttribution | null;
}

export function buildEfficiencyLossOption(attribution: EfficiencyLossAttribution): EChartsOption {
  const mkSeries = (name: string, val: number, color: string) => ({
    name,
    type: "bar" as const,
    stack: "capacity",
    barWidth: 42,
    data: [Number(val.toFixed(3))],
    itemStyle: { color },
  });

  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#e2e8f0", fontSize: 12 },
    },
    legend: {
      bottom: 0,
      textStyle: { color: "#94a3b8", fontSize: 10 },
    },
    grid: { left: 20, right: 24, top: 20, bottom: 64, containLabel: true },
    xAxis: {
      type: "value",
      name: "Equivalent Rate (kbps)",
      nameLocation: "middle",
      nameGap: 24,
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      max: Number(attribution.theoretical_upper_bound_kbps.toFixed(2)),
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    yAxis: {
      type: "category",
      data: ["Capacity Budget"],
      axisLine: { lineStyle: { color: "#334155" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    series: [
      mkSeries("Measured Goodput", attribution.measured_throughput_kbps, "#10b981"),
      mkSeries("Signaling & Headers", attribution.signaling_overhead_kbps, "#38bdf8"),
      mkSeries("Collisions & Backoff", attribution.collision_and_backoff_loss_kbps, "#f43f5e"),
      mkSeries("PHY Errors & ARQ", attribution.phy_error_and_arq_loss_kbps, "#f59e0b"),
      mkSeries("Quiet Time & Preemption", attribution.quiet_and_preemption_loss_kbps, "#c084fc"),
      mkSeries("Idle / Underload Gap", attribution.idle_or_underload_gap_kbps, "#475569"),
    ],
  };
}

export function EfficiencyLossChart({ attribution }: EfficiencyLossChartProps) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Efficiency Loss Attribution (SPEC § 5.3)
        </h3>
        {attribution && (
          <span className="text-[11px] font-mono text-emerald-300">
            Efficiency: {(attribution.efficiency_ratio * 100).toFixed(2)}% of{" "}
            {attribution.theoretical_upper_bound_kbps.toFixed(1)} kbps
          </span>
        )}
      </div>
      {!attribution ? (
        <div className="h-[240px] flex items-center justify-center text-xs font-mono text-slate-500">
          Run a simulation or sweep to decompose theoretical capacity losses.
        </div>
      ) : (
        <EChartBox option={buildEfficiencyLossOption(attribution)} height={240} />
      )}
    </div>
  );
}
