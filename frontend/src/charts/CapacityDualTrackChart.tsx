import type { EChartsOption } from "echarts";
import type { SimulationResult, SweepPointMetrics, SweepResult } from "../api/types";
import { EChartBox } from "./EChartBox";

export interface CapacityDualTrackChartProps {
  sweepResult: SweepResult | null;
  simulationResult: SimulationResult | null;
  livePoints?: SweepPointMetrics[];
}

function resolveTheoreticalUpperBoundKbps(sweepResult: SweepResult): number {
  if (sweepResult.representative_attribution) {
    return sweepResult.representative_attribution.theoretical_upper_bound_kbps;
  }
  const b = sweepResult.theoretical_bounds;
  return (
    b.ais.ideal_throughput_kbps +
    b.asm.ideal_throughput_kbps +
    b.vde_ter.total_throughput_kbps
  );
}

function findNearestCategoryIndex(
  labels: string[],
  numericTarget: number | null
): number | string | null {
  if (numericTarget === null || labels.length === 0) return null;
  let bestIdx = 0;
  let bestDist = Infinity;
  for (let i = 0; i < labels.length; i++) {
    const num = Number(labels[i]);
    if (Number.isFinite(num)) {
      const dist = Math.abs(num - numericTarget);
      if (dist < bestDist) {
        bestDist = dist;
        bestIdx = i;
      }
    }
  }
  return labels[bestIdx];
}

export function buildCapacityDualTrackOption(sweepResult: SweepResult): EChartsOption {
  const xLabels = sweepResult.points.map((pt) => String(pt.parameter_value));
  const ciLow = sweepResult.points.map((pt) => Number(pt.throughput_kbps.ci_low.toFixed(3)));
  const ciBand = sweepResult.points.map((pt) =>
    Number(Math.max(0, pt.throughput_kbps.ci_high - pt.throughput_kbps.ci_low).toFixed(3))
  );
  const meanVals = sweepResult.points.map((pt) => Number(pt.throughput_kbps.mean.toFixed(3)));
  const theoKbps = Number(resolveTheoreticalUpperBoundKbps(sweepResult).toFixed(2));
  const theoLine = xLabels.map(() => theoKbps);

  const kneeVal = sweepResult.sla_knee.capacity_knee_value;
  const kneeCoord = findNearestCategoryIndex(xLabels, kneeVal);
  const kneeMarkLineData =
    kneeVal !== null && kneeCoord !== null
      ? [
          {
            xAxis: kneeCoord,
            lineStyle: { color: "#f59e0b", type: "dashed" as const, width: 2 },
            label: {
              show: true,
              color: "#fbbf24",
              backgroundColor: "rgba(15, 23, 42, 0.9)",
              borderColor: "#f59e0b",
              borderWidth: 1,
              borderRadius: 4,
              padding: [3, 6],
              formatter: `SLA Knee: ${kneeVal.toFixed(2)} (${
                sweepResult.sla_knee.bottleneck_metric ?? "all pass"
              })`,
            },
          },
        ]
      : [];

  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#e2e8f0", fontSize: 12 },
    },
    legend: {
      top: 4,
      textStyle: { color: "#94a3b8", fontSize: 11 },
      data: ["Empirical Goodput (Mean)", "95% CI Band", "Theoretical Upper Bound"],
    },
    grid: { left: 56, right: 24, top: 44, bottom: 44 },
    xAxis: {
      type: "category",
      name: sweepResult.parameter_path,
      nameLocation: "middle",
      nameGap: 28,
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      data: xLabels,
      axisLine: { lineStyle: { color: "#334155" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      name: "Goodput (kbps)",
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      axisLine: { lineStyle: { color: "#334155" } },
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    series: [
      {
        name: "95% CI Lower",
        type: "line",
        data: ciLow,
        stack: "ci-band",
        symbol: "none",
        lineStyle: { opacity: 0 },
        tooltip: { show: false },
        silent: true,
      },
      {
        name: "95% CI Band",
        type: "line",
        data: ciBand,
        stack: "ci-band",
        symbol: "none",
        lineStyle: { opacity: 0 },
        areaStyle: { color: "rgba(56, 189, 248, 0.22)" },
      },
      {
        name: "Empirical Goodput (Mean)",
        type: "line",
        data: meanVals,
        smooth: 0.15,
        symbol: "circle",
        symbolSize: 7,
        itemStyle: { color: "#38bdf8" },
        lineStyle: { color: "#38bdf8", width: 2.5 },
        markLine: {
          silent: true,
          symbol: ["none", "none"],
          data: kneeMarkLineData,
        },
      },
      {
        name: "Theoretical Upper Bound",
        type: "line",
        data: theoLine,
        symbol: "none",
        itemStyle: { color: "#34d399" },
        lineStyle: { color: "#34d399", type: "dashed", width: 2 },
      },
    ],
  };
}

export function buildPdrAndLoadOption(sweepResult: SweepResult): EChartsOption {
  const xLabels = sweepResult.points.map((pt) => String(pt.parameter_value));
  const pdrPct = sweepResult.points.map((pt) => Number((pt.pdr.mean * 100).toFixed(2)));
  const aisLoadPct = sweepResult.points.map((pt) =>
    Number((pt.ais_channel_load.mean * 100).toFixed(2))
  );

  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#e2e8f0", fontSize: 12 },
    },
    legend: {
      top: 4,
      textStyle: { color: "#94a3b8", fontSize: 11 },
    },
    grid: { left: 52, right: 24, top: 44, bottom: 44 },
    xAxis: {
      type: "category",
      data: xLabels,
      axisLine: { lineStyle: { color: "#334155" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      min: 0,
      max: 100,
      name: "Percent (%)",
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    series: [
      {
        name: "Aggregate PDR (%)",
        type: "line",
        data: pdrPct,
        smooth: 0.15,
        itemStyle: { color: "#10b981" },
        lineStyle: { color: "#10b981", width: 2.5 },
        markLine: {
          silent: true,
          symbol: ["none", "none"],
          data: [
            {
              yAxis: Number((sweepResult.sla.min_pdr * 100).toFixed(1)),
              lineStyle: { color: "#f43f5e", type: "dashed" },
              label: {
                color: "#fda4af",
                formatter: `SLA Min PDR (${(sweepResult.sla.min_pdr * 100).toFixed(0)}%)`,
              },
            },
          ],
        },
      },
      {
        name: "AIS Mean Channel Load (%)",
        type: "line",
        data: aisLoadPct,
        smooth: 0.15,
        itemStyle: { color: "#f59e0b" },
        lineStyle: { color: "#f59e0b", width: 2 },
        markLine: {
          silent: true,
          symbol: ["none", "none"],
          data: [
            {
              yAxis: Number((sweepResult.sla.max_ais_channel_load * 100).toFixed(1)),
              lineStyle: { color: "#fb923c", type: "dotted" },
              label: {
                color: "#fdba74",
                formatter: `AIS Redline (${(sweepResult.sla.max_ais_channel_load * 100).toFixed(0)}%)`,
              },
            },
          ],
        },
      },
    ],
  };
}

export function buildLatencySweepOption(sweepResult: SweepResult): EChartsOption {
  const xLabels = sweepResult.points.map((pt) => String(pt.parameter_value));
  const avgLat = sweepResult.points.map((pt) => Number(pt.latency_avg_s.mean.toFixed(3)));
  const p95Lat = sweepResult.points.map((pt) => Number(pt.latency_p95_s.mean.toFixed(3)));

  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#e2e8f0", fontSize: 12 },
    },
    legend: {
      top: 4,
      textStyle: { color: "#94a3b8", fontSize: 11 },
    },
    grid: { left: 52, right: 24, top: 44, bottom: 44 },
    xAxis: {
      type: "category",
      data: xLabels,
      axisLine: { lineStyle: { color: "#334155" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      name: "Latency (s)",
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    series: [
      {
        name: "Avg Latency (s)",
        type: "line",
        data: avgLat,
        itemStyle: { color: "#38bdf8" },
        lineStyle: { color: "#38bdf8", width: 2 },
      },
      {
        name: "P95 Latency (s)",
        type: "line",
        data: p95Lat,
        itemStyle: { color: "#a78bfa" },
        lineStyle: { color: "#a78bfa", width: 2.5 },
        markLine: {
          silent: true,
          symbol: ["none", "none"],
          data: [
            {
              yAxis: sweepResult.sla.max_p95_latency_s,
              lineStyle: { color: "#f43f5e", type: "dashed" },
              label: {
                color: "#fda4af",
                formatter: `SLA P95 <= ${sweepResult.sla.max_p95_latency_s}s`,
              },
            },
          ],
        },
      },
    ],
  };
}

function buildSingleRunComparisonOption(sim: SimulationResult): EChartsOption {
  const subs = Object.keys(sim.subsystems);
  const measured = subs.map((s) => Number(sim.subsystems[s].throughput_kbps.toFixed(3)));
  const theoretical = subs.map((s) => {
    if (s === "ais") return Number(sim.theoretical_bounds.ais.ideal_throughput_kbps.toFixed(2));
    if (s === "asm") return Number(sim.theoretical_bounds.asm.ideal_throughput_kbps.toFixed(2));
    if (s === "vde_ter")
      return Number(sim.theoretical_bounds.vde_ter.total_throughput_kbps.toFixed(2));
    return Number(
      (
        sim.theoretical_bounds.vde_sat.uplink_throughput_kbps +
        sim.theoretical_bounds.vde_sat.downlink_throughput_kbps
      ).toFixed(2)
    );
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
    legend: { top: 4, textStyle: { color: "#94a3b8", fontSize: 11 } },
    grid: { left: 56, right: 20, top: 44, bottom: 36 },
    xAxis: {
      type: "category",
      data: subs.map((s) => s.toUpperCase()),
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
      axisLine: { lineStyle: { color: "#334155" } },
    },
    yAxis: {
      type: "value",
      name: "kbps",
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    series: [
      {
        name: "Measured Goodput (kbps)",
        type: "bar",
        data: measured,
        itemStyle: { color: "#38bdf8", borderRadius: [4, 4, 0, 0] },
      },
      {
        name: "Theoretical Upper Bound (kbps)",
        type: "bar",
        data: theoretical,
        itemStyle: { color: "rgba(52, 211, 153, 0.45)", borderColor: "#34d399", borderWidth: 1, borderRadius: [4, 4, 0, 0] },
      },
    ],
  };
}

export function CapacityDualTrackChart({
  sweepResult,
  simulationResult,
  livePoints = [],
}: CapacityDualTrackChartProps) {
  if (sweepResult) {
    const knee = sweepResult.sla_knee;
    return (
      <div className="space-y-4">
        {/* SLA Capacity Knee Banner */}
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[11px] font-mono uppercase tracking-wider text-amber-400">
              SLA Capacity Knee ({sweepResult.parameter_path})
            </div>
            <div className="text-lg font-mono font-semibold text-slate-100 mt-0.5">
              {knee.capacity_knee_value !== null ? knee.capacity_knee_value.toFixed(2) : "No Passing Point"}
              {knee.interpolated && (
                <span className="ml-2 text-xs font-normal text-amber-300">(interpolated)</span>
              )}
            </div>
          </div>
          <div className="flex items-center gap-6 text-xs font-mono">
            <div>
              <div className="text-slate-400">Bottleneck</div>
              <div className="text-rose-300 font-semibold">{knee.bottleneck_metric ?? "None"}</div>
            </div>
            <div>
              <div className="text-slate-400">Efficiency @ Knee</div>
              <div className="text-emerald-300 font-semibold">
                {knee.efficiency_ratio_at_knee !== null
                  ? `${(knee.efficiency_ratio_at_knee * 100).toFixed(1)}%`
                  : "—"}
              </div>
            </div>
            <div>
              <div className="text-slate-400">Monte Carlo Runs</div>
              <div className="text-sky-300 font-semibold">
                {sweepResult.total_runs} ({sweepResult.seeds.length} seeds)
              </div>
            </div>
          </div>
        </div>

        {/* Main Dual-Track Throughput Chart */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Dual-Track Throughput vs. ITU Analytical Upper Bound (95% CI)
            </h3>
            <span className="text-[11px] font-mono text-slate-400">
              {sweepResult.scenario_name}
            </span>
          </div>
          <EChartBox option={buildCapacityDualTrackOption(sweepResult)} height={310} />
        </div>

        {/* Secondary PDR/Load & Latency Sweep Curves */}
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200 mb-2">
              PDR &amp; AIS Channel Load vs. SLA Redlines
            </h3>
            <EChartBox option={buildPdrAndLoadOption(sweepResult)} height={260} />
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200 mb-2">
              End-to-End Access Latency (Mean &amp; P95)
            </h3>
            <EChartBox option={buildLatencySweepOption(sweepResult)} height={260} />
          </div>
        </div>
      </div>
    );
  }

  if (simulationResult) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Single-Run Dual-Track Comparison (Measured Goodput vs. Theoretical Ceiling)
          </h3>
          <span className="text-[11px] font-mono text-slate-400">
            {simulationResult.num_vessels} vessels · {simulationResult.duration_frames} min · seed{" "}
            {simulationResult.seed}
          </span>
        </div>
        <EChartBox option={buildSingleRunComparisonOption(simulationResult)} height={300} />
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-8 text-center space-y-2">
      <div className="text-sm font-medium text-slate-300">
        No Simulation or Monte Carlo Sweep Results Yet
      </div>
      <p className="text-xs text-slate-400 max-w-md mx-auto">
        Configure a preset scenario on the left and click{" "}
        <span className="text-sky-400 font-mono">Run Simulation</span> or{" "}
        <span className="text-emerald-400 font-mono">Run Sweep</span> to render empirical vs.
        analytical dual-track capacity curves.
      </p>
      {livePoints.length > 0 && (
        <div className="text-xs font-mono text-sky-300 pt-2">
          Streaming live sweep points received: {livePoints.length}
        </div>
      )}
    </div>
  );
}
