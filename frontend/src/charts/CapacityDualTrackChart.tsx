import { useState } from "react";
import type { EChartsOption } from "echarts";
import type { SimulationResult, SweepPointMetrics, SweepResult } from "../api/types";
import {
  SUBSYSTEM_LABELS,
  formatBottleneckMetric,
  formatSweepParameter,
  type ThemeMode,
} from "../utils/labels";
import { buildBaseTooltip, getChartPalette } from "./chartTheme";
import { EChartBox } from "./EChartBox";

export type AxisScaleMode = "linear" | "log";

export interface CapacityDualTrackChartProps {
  sweepResult: SweepResult | null;
  simulationResult: SimulationResult | null;
  livePoints?: SweepPointMetrics[];
  theme?: ThemeMode;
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

export function buildCapacityDualTrackOption(
  sweepResult: SweepResult,
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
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
  const bottleneckText = formatBottleneckMetric(sweepResult.sla_knee.bottleneck_metric);

  const kneeMarkLineData =
    kneeVal !== null && kneeCoord !== null
      ? [
          {
            xAxis: kneeCoord,
            lineStyle: { color: p.warning, type: "dashed" as const, width: 1.8 },
            label: {
              show: true,
              position: "insideEndTop" as const,
              distance: 6,
              color: p.warning,
              backgroundColor: p.tooltipBg,
              borderColor: p.warning,
              borderWidth: 1,
              borderRadius: 4,
              padding: [3, 7],
              fontSize: 11,
              formatter: `SLA 拐点: ${kneeVal.toFixed(2)}（${bottleneckText}）`,
            },
          },
        ]
      : [];

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "axis",
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [];
        const idx = (list[0] as { dataIndex?: number } | undefined)?.dataIndex ?? 0;
        const pt = sweepResult.points[idx];
        if (!pt) return "";
        return [
          `<div style="font-weight:600;margin-bottom:4px">${formatSweepParameter(
            sweepResult.parameter_path
          )}：${pt.parameter_value}</div>`,
          `<div>实测有效吞吐均值：<b>${pt.throughput_kbps.mean.toFixed(2)} kbps</b></div>`,
          `<div>95% 置信区间：[${pt.throughput_kbps.ci_low.toFixed(2)}, ${pt.throughput_kbps.ci_high.toFixed(2)}] kbps</div>`,
          `<div>理论解析上限：<b>${theoKbps.toFixed(2)} kbps</b></div>`,
          `<div>协议有效利用率：${(pt.efficiency_ratio * 100).toFixed(1)}%</div>`,
        ].join("");
      },
    },
    legend: {
      top: 4,
      itemWidth: 14,
      itemHeight: 8,
      textStyle: { color: p.textSecondary, fontSize: 11 },
      data: ["实测有效吞吐均值", "95% 置信区间", "理论解析上限"],
    },
    grid: { left: 58, right: 28, top: 48, bottom: 48 },
    xAxis: {
      type: "category",
      name: formatSweepParameter(sweepResult.parameter_path),
      nameLocation: "middle",
      nameGap: 30,
      nameTextStyle: { color: p.textSecondary, fontSize: 11 },
      data: xLabels,
      axisLine: { lineStyle: { color: p.axisLine } },
      axisTick: { lineStyle: { color: p.axisLine } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    yAxis: {
      type: "value",
      name: "有效吞吐量 (kbps)",
      nameTextStyle: { color: p.textSecondary, fontSize: 11, padding: [0, 0, 4, 0] },
      axisLine: { show: false },
      splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    series: [
      {
        name: "95% 置信下界",
        type: "line",
        data: ciLow,
        stack: "ci-band",
        symbol: "none",
        lineStyle: { opacity: 0 },
        tooltip: { show: false },
        silent: true,
      },
      {
        name: "95% 置信区间",
        type: "line",
        data: ciBand,
        stack: "ci-band",
        symbol: "none",
        lineStyle: { opacity: 0 },
        itemStyle: { color: p.primary },
        areaStyle: { color: p.primaryBand },
      },
      {
        name: "实测有效吞吐均值",
        type: "line",
        data: meanVals,
        smooth: 0.15,
        symbol: "circle",
        symbolSize: 7,
        itemStyle: { color: p.primary },
        lineStyle: { color: p.primary, width: 2.5 },
        markLine: {
          silent: true,
          animation: false,
          symbol: ["none", "none"],
          data: kneeMarkLineData,
        },
      },
      {
        name: "理论解析上限",
        type: "line",
        data: theoLine,
        symbol: "none",
        itemStyle: { color: p.theoretical },
        lineStyle: { color: p.theoretical, type: "dashed", width: 2 },
      },
    ],
  };
}

export function buildPdrAndLoadOption(
  sweepResult: SweepResult,
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const xLabels = sweepResult.points.map((pt) => String(pt.parameter_value));
  const pdrPct = sweepResult.points.map((pt) => Number((pt.pdr.mean * 100).toFixed(2)));
  const aisLoadPct = sweepResult.points.map((pt) =>
    Number((pt.ais_channel_load.mean * 100).toFixed(2))
  );

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "axis",
    },
    legend: {
      top: 2,
      textStyle: { color: p.textSecondary, fontSize: 11 },
    },
    grid: { left: 54, right: 24, top: 56, bottom: 42 },
    xAxis: {
      type: "category",
      data: xLabels,
      axisLine: { lineStyle: { color: p.axisLine } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    yAxis: {
      type: "value",
      min: 0,
      max: 100,
      name: "百分比 (%)",
      nameGap: 14,
      nameTextStyle: { color: p.textSecondary, fontSize: 11 },
      splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    series: [
      {
        name: "综合分组投递率 PDR (%)",
        type: "line",
        data: pdrPct,
        smooth: 0.15,
        symbol: "circle",
        symbolSize: 6,
        itemStyle: { color: p.theoretical },
        lineStyle: { color: p.theoretical, width: 2.3 },
        markLine: {
          silent: true,
          animation: false,
          symbol: ["none", "none"],
          data: [
            {
              yAxis: Number((sweepResult.sla.min_pdr * 100).toFixed(1)),
              lineStyle: { color: p.danger, type: "dashed", width: 1.5 },
              label: {
                position: "insideEndTop",
                color: p.danger,
                fontSize: 11,
                formatter: `SLA 最低 PDR (${(sweepResult.sla.min_pdr * 100).toFixed(0)}%)`,
              },
            },
          ],
        },
      },
      {
        name: "AIS 平均信道负载 (%)",
        type: "line",
        data: aisLoadPct,
        smooth: 0.15,
        symbol: "diamond",
        symbolSize: 6,
        itemStyle: { color: p.warning },
        lineStyle: { color: p.warning, width: 2 },
        markLine: {
          silent: true,
          animation: false,
          symbol: ["none", "none"],
          data: [
            {
              yAxis: Number((sweepResult.sla.max_ais_channel_load * 100).toFixed(1)),
              lineStyle: { color: p.warning, type: "dotted", width: 1.5 },
              label: {
                position: "insideEndTop",
                color: p.warning,
                fontSize: 11,
                formatter: `AIS 负载红线 (${(sweepResult.sla.max_ais_channel_load * 100).toFixed(0)}%)`,
              },
            },
          ],
        },
      },
    ],
  };
}

export function buildLatencySweepOption(
  sweepResult: SweepResult,
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const xLabels = sweepResult.points.map((pt) => String(pt.parameter_value));
  const avgLat = sweepResult.points.map((pt) => Number(pt.latency_avg_s.mean.toFixed(3)));
  const p95Lat = sweepResult.points.map((pt) => Number(pt.latency_p95_s.mean.toFixed(3)));

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "axis",
    },
    legend: {
      top: 2,
      textStyle: { color: p.textSecondary, fontSize: 11 },
    },
    grid: { left: 54, right: 24, top: 56, bottom: 42 },
    xAxis: {
      type: "category",
      data: xLabels,
      axisLine: { lineStyle: { color: p.axisLine } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    yAxis: {
      type: "value",
      name: "时延 (s)",
      nameGap: 14,
      nameTextStyle: { color: p.textSecondary, fontSize: 11 },
      splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    series: [
      {
        name: "平均时延 (s)",
        type: "line",
        data: avgLat,
        smooth: 0.15,
        symbol: "circle",
        symbolSize: 6,
        itemStyle: { color: p.primary },
        lineStyle: { color: p.primary, width: 2 },
      },
      {
        name: "P95 分位时延 (s)",
        type: "line",
        data: p95Lat,
        smooth: 0.15,
        symbol: "circle",
        symbolSize: 6,
        itemStyle: { color: p.secondary },
        lineStyle: { color: p.secondary, width: 2.3 },
        markLine: {
          silent: true,
          animation: false,
          symbol: ["none", "none"],
          data: [
            {
              yAxis: sweepResult.sla.max_p95_latency_s,
              lineStyle: { color: p.danger, type: "dashed", width: 1.5 },
              label: {
                position: "insideEndTop",
                color: p.danger,
                fontSize: 11,
                formatter: `SLA P95 上限 ≤ ${sweepResult.sla.max_p95_latency_s} s`,
              },
            },
          ],
        },
      },
    ],
  };
}

function getSubsystemTheoreticalKbps(sim: SimulationResult, subKey: string): number {
  if (subKey === "ais") return sim.theoretical_bounds.ais.ideal_throughput_kbps;
  if (subKey === "asm") return sim.theoretical_bounds.asm.ideal_throughput_kbps;
  if (subKey === "vde_ter") return sim.theoretical_bounds.vde_ter.total_throughput_kbps;
  return (
    sim.theoretical_bounds.vde_sat.uplink_throughput_kbps +
    sim.theoretical_bounds.vde_sat.downlink_throughput_kbps
  );
}

export function buildSingleRunComparisonOption(
  sim: SimulationResult,
  scale: AxisScaleMode = "linear",
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const subs = Object.keys(sim.subsystems);
  const measuredRaw = subs.map((s) => Number(sim.subsystems[s].throughput_kbps.toFixed(3)));
  const theoreticalRaw = subs.map((s) => Number(getSubsystemTheoreticalKbps(sim, s).toFixed(2)));

  // Shifted log10 transform anchored at 0.1 kbps (0 -> 0.1, 1 -> 1, 2 -> 10, 3 -> 100, 4 -> 1000)
  // so bars < 1 kbps always grow upward cleanly from the 0.1 kbps floor rather than downward from 1.
  const LOG_FLOOR_EXP = -1; // 10^-1 = 0.1 kbps
  const maxRaw = Math.max(...measuredRaw, ...theoreticalRaw, 10);
  const logMaxSteps = Math.max(3, Math.ceil(Math.log10(maxRaw)) - LOG_FLOOR_EXP);
  const toChartVal = (v: number) =>
    scale === "log" ? Number((Math.log10(Math.max(0.1, v)) - LOG_FLOOR_EXP).toFixed(4)) : v;

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: p.shadowPointer },
      },
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [];
        const idx = (list[0] as { dataIndex?: number } | undefined)?.dataIndex ?? 0;
        const subKey = subs[idx];
        if (!subKey) return "";
        const m = measuredRaw[idx] ?? 0;
        const t = theoreticalRaw[idx] ?? 0;
        const subMetrics = sim.subsystems[subKey];
        const utilPct = t > 0 ? (m / t) * 100 : 0;
        const pdrPct = (subMetrics?.pdr ?? 0) * 100;
        const scopeLabel =
          subMetrics?.goodput_scope === "satellite_single_receiver"
            ? "星载单接收机碰撞域"
            : subMetrics?.goodput_scope === "terrestrial_single_cell"
              ? "地面单小区碰撞域"
              : null;
        const rows = [
          `<div style="font-weight:600;margin-bottom:4px">${SUBSYSTEM_LABELS[subKey] ?? subKey} 子系统${scopeLabel ? `（${scopeLabel}）` : ""}</div>`,
          `<div>实测有效吞吐：<b>${m.toFixed(2)} kbps</b></div>`,
          `<div>理论解析上限：<b>${t.toFixed(2)} kbps</b></div>`,
          `<div>协议有效利用率：<b>${utilPct.toFixed(1)}%</b></div>`,
          `<div>子系统投递率 (PDR)：${pdrPct.toFixed(1)}%</div>`,
        ];
        if (
          subMetrics?.spatial_aggregate_goodput_kbps !== undefined &&
          subMetrics.spatial_aggregate_goodput_kbps !== null &&
          subMetrics.spatial_reuse_factor !== undefined &&
          subMetrics.spatial_reuse_factor !== null &&
          subMetrics.spatial_reuse_factor > 1.05
        ) {
          rows.push(
            `<div>广域多小区空间复用总吞吐：<b>${subMetrics.spatial_aggregate_goodput_kbps.toFixed(2)} kbps</b>（等效 ${subMetrics.spatial_reuse_factor.toFixed(1)}×）</div>`
          );
        }
        return rows.join("");
      },
    },
    legend: {
      top: 4,
      itemWidth: 14,
      itemHeight: 8,
      textStyle: { color: p.textSecondary, fontSize: 11 },
    },
    grid: { left: 58, right: 24, top: 52, bottom: 34 },
    xAxis: {
      type: "category",
      data: subs.map((s) => SUBSYSTEM_LABELS[s] ?? s.toUpperCase()),
      axisLabel: { color: p.textPrimary, fontSize: 12, fontWeight: 500 },
      axisLine: { lineStyle: { color: p.axisLine } },
      axisTick: { show: false },
    },
    yAxis:
      scale === "log"
        ? {
            type: "value",
            min: 0,
            max: logMaxSteps,
            interval: 1,
            name: "吞吐量 (kbps, 对数)",
            nameGap: 14,
            nameTextStyle: { color: p.textSecondary, fontSize: 11 },
            splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
            axisLabel: {
              color: p.textSecondary,
              fontSize: 11,
              formatter: (val: number) => {
                const actual = Math.pow(10, val + LOG_FLOOR_EXP);
                return actual >= 1 ? String(Math.round(actual)) : actual.toFixed(1);
              },
            },
          }
        : {
            type: "value",
            min: 0,
            name: "吞吐量 (kbps)",
            nameGap: 14,
            nameTextStyle: { color: p.textSecondary, fontSize: 11 },
            splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
            axisLabel: { color: p.textSecondary, fontSize: 11 },
          },
    series: [
      {
        name: "实测有效吞吐 (kbps)",
        type: "bar",
        barMaxWidth: 28,
        barGap: "26%",
        barCategoryGap: "46%",
        data: measuredRaw.map((v) => ({
          value: toChartVal(v),
          rawValue: v,
        })),
        label: {
          show: true,
          position: "top",
          distance: 4,
          color: p.textPrimary,
          fontSize: 11,
          formatter: (param: unknown) => {
            const raw = (param as { data?: { rawValue?: number } })?.data?.rawValue ?? 0;
            return raw >= 10 ? raw.toFixed(1) : raw.toFixed(2);
          },
        },
        itemStyle: {
          color: p.primary,
          borderRadius: [4, 4, 0, 0],
        },
      },
      {
        name: "理论解析上限 (kbps)",
        type: "bar",
        barMaxWidth: 28,
        data: theoreticalRaw.map((v) => ({
          value: toChartVal(v),
          rawValue: v,
        })),
        label: {
          show: true,
          position: "top",
          distance: 4,
          color: p.textSecondary,
          fontSize: 11,
          formatter: (param: unknown) => {
            const raw = (param as { data?: { rawValue?: number } })?.data?.rawValue ?? 0;
            return raw.toFixed(1);
          },
        },
        itemStyle: {
          color: p.theoreticalBarFill,
          borderColor: p.theoretical,
          borderWidth: 1.4,
          borderRadius: [4, 4, 0, 0],
        },
      },
    ],
  };
}

export function CapacityDualTrackChart({
  sweepResult,
  simulationResult,
  livePoints = [],
  theme = "light",
}: CapacityDualTrackChartProps) {
  const [scaleMode, setScaleMode] = useState<AxisScaleMode>("linear");

  if (sweepResult) {
    const knee = sweepResult.sla_knee;
    return (
      <div className="space-y-4">
        {/* SLA Capacity Knee Summary Banner */}
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark px-4 py-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.03)] flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <span className="mt-1 h-2.5 w-2.5 rounded-full bg-amber-500 shrink-0" />
            <div>
              <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                SLA 容量拐点（{formatSweepParameter(sweepResult.parameter_path)}）
              </div>
              <div className="text-xl font-mono font-semibold text-slate-900 dark:text-slate-100 mt-0.5 tabular-nums">
                {knee.capacity_knee_value !== null
                  ? knee.capacity_knee_value.toFixed(2)
                  : "未找到达标点"}
                {knee.interpolated && (
                  <span className="ml-2 text-xs font-sans font-normal text-amber-700 dark:text-amber-400 bg-amber-50 dark:bg-amber-500/10 border border-amber-200 dark:border-amber-500/30 rounded px-1.5 py-0.5">
                    线性插值
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-6 text-xs flex-wrap">
            <div>
              <div className="text-slate-500 dark:text-slate-400">受限瓶颈指标</div>
              <div className="font-medium text-slate-900 dark:text-slate-100 mt-0.5">
                {formatBottleneckMetric(knee.bottleneck_metric)}
              </div>
            </div>
            <div>
              <div className="text-slate-500 dark:text-slate-400">拐点处协议效率</div>
              <div className="font-mono font-semibold text-teal-700 dark:text-teal-300 mt-0.5 tabular-nums">
                {knee.efficiency_ratio_at_knee !== null
                  ? `${(knee.efficiency_ratio_at_knee * 100).toFixed(1)}%`
                  : "—"}
              </div>
            </div>
            <div>
              <div className="text-slate-500 dark:text-slate-400">蒙特卡洛仿真总次数</div>
              <div className="font-mono font-semibold text-slate-900 dark:text-slate-100 mt-0.5 tabular-nums">
                {sweepResult.total_runs} 次（{sweepResult.seeds.length} 组种子）
              </div>
            </div>
          </div>
        </div>

        {/* Main Dual-Track Throughput Chart */}
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                吞吐量双轨对比（实测均值 + 95% 置信区间 vs 理论解析上限）
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                场景：{sweepResult.scenario_name} · 虚线为无碰撞理想解析上限
              </p>
            </div>
          </div>
          <EChartBox option={buildCapacityDualTrackOption(sweepResult, theme)} height={310} />
        </div>

        {/* Secondary PDR/Load & Latency Sweep Curves */}
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100 mb-1">
              分组投递率 (PDR) 与 AIS 信道负载
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400 mb-2">
              对照 SLA 最低投递率门限与 AIS 50% 安全红线
            </p>
            <EChartBox option={buildPdrAndLoadOption(sweepResult, theme)} height={260} />
          </div>
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100 mb-1">
              端到端访问时延趋势（均值 / P95）
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400 mb-2">
              监控排队与随机接入退避导致的尾时延恶化
            </p>
            <EChartBox option={buildLatencySweepOption(sweepResult, theme)} height={260} />
          </div>
        </div>
      </div>
    );
  }

  if (simulationResult) {
    const subs = Object.keys(simulationResult.subsystems);
    return (
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              单次仿真双轨对比（实测有效吞吐 vs 理论解析上限）
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
              {simulationResult.num_vessels} 艘船 · 仿真 {simulationResult.duration_frames} 分钟 ·
              随机种子 {simulationResult.seed}（各子系统量级差异较大时可切换对数坐标）
            </p>
          </div>

          <div
            className="inline-flex rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-100 dark:bg-canvas-dark p-0.5 text-xs"
            role="group"
            aria-label="纵轴坐标刻度切换"
          >
            <button
              type="button"
              onClick={() => setScaleMode("linear")}
              className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
                scaleMode === "linear"
                  ? "bg-white dark:bg-surface-dark text-blue-700 dark:text-blue-300 shadow-sm"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
              }`}
            >
              线性坐标
            </button>
            <button
              type="button"
              onClick={() => setScaleMode("log")}
              className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
                scaleMode === "log"
                  ? "bg-white dark:bg-surface-dark text-blue-700 dark:text-blue-300 shadow-sm"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
              }`}
            >
              对数坐标
            </button>
          </div>
        </div>

        <EChartBox
          option={buildSingleRunComparisonOption(simulationResult, scaleMode, theme)}
          height={275}
        />

        {/* Per-subsystem Efficiency & PDR Breakdown Strip */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 pt-1 border-t border-slate-100 dark:border-slate-800/80">
          {subs.map((subKey) => {
            const metrics = simulationResult.subsystems[subKey];
            const theo = getSubsystemTheoreticalKbps(simulationResult, subKey);
            const utilPct = theo > 0 ? Math.min(100, (metrics.throughput_kbps / theo) * 100) : 0;
            return (
              <div
                key={subKey}
                className="rounded-lg bg-slate-50/80 dark:bg-subtle-dark/60 border border-slate-200/70 dark:border-slate-800 px-3 py-2 space-y-1.5"
              >
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-800 dark:text-slate-200">
                    {SUBSYSTEM_LABELS[subKey] ?? subKey}
                  </span>
                  <span className="font-mono text-[11px] text-slate-600 dark:text-slate-400 tabular-nums">
                    利用率 {utilPct.toFixed(1)}%
                  </span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-blue-600 dark:bg-blue-400"
                    style={{ width: `${Math.max(2, utilPct)}%` }}
                  />
                </div>
                <div className="flex items-center justify-between text-[11px] font-mono text-slate-600 dark:text-slate-400 tabular-nums">
                  <span>
                    {metrics.throughput_kbps.toFixed(2)} / {theo.toFixed(1)} kbps
                  </span>
                  <span>PDR {(metrics.pdr * 100).toFixed(1)}%</span>
                </div>
                {metrics.spatial_aggregate_goodput_kbps != null &&
                  metrics.spatial_reuse_factor != null &&
                  metrics.spatial_reuse_factor > 1.05 && (
                    <div className="text-[10px] text-slate-500 dark:text-slate-400 tabular-nums pt-0.5 border-t border-slate-200/60 dark:border-slate-700/60">
                      广域空间复用总吞吐 {metrics.spatial_aggregate_goodput_kbps.toFixed(2)} kbps（
                      {metrics.spatial_reuse_factor.toFixed(1)}×）
                    </div>
                  )}
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-white/70 dark:bg-surface-dark/40 p-10 text-center space-y-2">
      <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">
        尚未生成仿真或扫参结果
      </div>
      <p className="text-xs text-slate-500 dark:text-slate-400 max-w-md mx-auto leading-relaxed">
        请在左侧选择预设场景并调整参数，点击{" "}
        <span className="font-medium text-blue-700 dark:text-blue-400">运行单次仿真</span> 或{" "}
        <span className="font-medium text-teal-700 dark:text-teal-400">运行扫参分析</span>{" "}
        查看实测容量与 ITU 理论解析上限的双轨对比。
      </p>
      {livePoints.length > 0 && (
        <div className="text-xs font-mono text-blue-600 dark:text-blue-400 pt-2 tabular-nums">
          已实时接收 {livePoints.length} 个扫参点结果...
        </div>
      )}
    </div>
  );
}
