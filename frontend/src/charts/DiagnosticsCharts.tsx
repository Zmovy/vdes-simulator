import type { EChartsOption } from "echarts";
import type { ProtocolDiagnostics } from "../api/types";
import { EChartBox } from "./EChartBox";

export interface DiagnosticsChartsProps {
  diagnostics: ProtocolDiagnostics | null;
}

export function buildVdeTerAcmOption(linkCounts: Record<string, number>): EChartsOption {
  const keys = Object.keys(linkCounts).sort((a, b) => Number(a) - Number(b));
  const values = keys.map((k) => linkCounts[k]);

  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#e2e8f0", fontSize: 12 },
    },
    grid: { left: 48, right: 16, top: 24, bottom: 32 },
    xAxis: {
      type: "category",
      data: keys.map((k) => `LID ${k}`),
      axisLine: { lineStyle: { color: "#334155" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      name: "Bursts",
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
      axisLabel: { color: "#cbd5e1", fontSize: 11 },
    },
    series: [
      {
        name: "VDE-TER Bursts",
        type: "bar",
        data: values,
        itemStyle: { color: "#38bdf8", borderRadius: [4, 4, 0, 0] },
      },
    ],
  };
}

export function buildVdeSatElevationOption(
  samples: ProtocolDiagnostics["vde_sat_elevation_samples"]
): EChartsOption {
  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      backgroundColor: "#0f172a",
      borderColor: "#334155",
      textStyle: { color: "#e2e8f0", fontSize: 12 },
    },
    legend: { top: 2, textStyle: { color: "#94a3b8", fontSize: 11 } },
    grid: { left: 52, right: 52, top: 38, bottom: 36 },
    xAxis: {
      type: "category",
      data: samples.map((s) => `${s.elevation_deg.toFixed(1)}°`),
      name: "LEO Elevation (°)",
      nameLocation: "middle",
      nameGap: 22,
      nameTextStyle: { color: "#94a3b8", fontSize: 11 },
      axisLabel: { color: "#cbd5e1", fontSize: 10 },
    },
    yAxis: [
      {
        type: "value",
        name: "C/(N0+I0) dB·Hz",
        nameTextStyle: { color: "#38bdf8", fontSize: 10 },
        splitLine: { lineStyle: { color: "#1e293b", type: "dashed" } },
        axisLabel: { color: "#cbd5e1", fontSize: 10 },
      },
      {
        type: "value",
        name: "PFD Margin (dB)",
        nameTextStyle: { color: "#f59e0b", fontSize: 10 },
        splitLine: { show: false },
        axisLabel: { color: "#fbbf24", fontSize: 10 },
      },
    ],
    series: [
      {
        name: "C/(N0+I0) (dB·Hz)",
        type: "line",
        yAxisIndex: 0,
        data: samples.map((s) => s.c_n0_i0_db_hz),
        itemStyle: { color: "#38bdf8" },
        lineStyle: { color: "#38bdf8", width: 2 },
      },
      {
        name: "PFD Mask Margin (dB)",
        type: "line",
        yAxisIndex: 1,
        data: samples.map((s) => s.pfd_margin_db),
        itemStyle: { color: "#f59e0b" },
        lineStyle: { color: "#f59e0b", type: "dashed", width: 2 },
      },
    ],
  };
}

export function DiagnosticsCharts({ diagnostics }: DiagnosticsChartsProps) {
  if (!diagnostics) {
    return (
      <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-8 text-center text-xs font-mono text-slate-400">
        Run a single simulation to inspect deep protocol diagnostics (AIS CH1/CH2 load, ASM quiet
        time, VDE-TER ACM Link ID distribution, and VDE-SAT LEO elevation/PFD telemetry).
      </div>
    );
  }

  const statCard = (label: string, value: string, accent = "text-slate-100") => (
    <div className="rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wider text-slate-400">{label}</div>
      <div className={`text-sm font-mono font-semibold mt-0.5 ${accent}`}>{value}</div>
    </div>
  );

  return (
    <div className="space-y-4">
      {/* AIS & ASM Diagnostic KPI Strip */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {statCard(
          "AIS CH1 / CH2 Load",
          `${(diagnostics.ais_load_ch1 * 100).toFixed(1)}% / ${(diagnostics.ais_load_ch2 * 100).toFixed(1)}%`,
          "text-sky-300"
        )}
        {statCard(
          "AIS Reuse / Class B Congested",
          `${diagnostics.ais_intentional_reuse_count} / ${diagnostics.ais_class_b_so_congested_frames} fr`,
          "text-amber-300"
        )}
        {statCard(
          "ASM Quiet Triggers / Rate Blocks",
          `${diagnostics.asm_quiet_time_triggers} / ${diagnostics.asm_rate_limit_blocks}`,
          "text-purple-300"
        )}
        {statCard(
          "VDE-TER Borrowed LC / ACM Shifts",
          `${diagnostics.vde_ter_borrowed_lc_rac_tx} / ${diagnostics.vde_ter_acm_link_changes}`,
          "text-emerald-300"
        )}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {/* VDE-TER ACM Link ID Distribution */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              VDE-TER Link ID Usage &amp; Session Breakdown
            </h3>
            <span className="text-[11px] font-mono text-slate-400">
              #92 PDR {(diagnostics.vde_ter_short_92_pdr * 100).toFixed(1)}% · S2S{" "}
              {diagnostics.vde_ter_s2s_relayed} relay / {diagnostics.vde_ter_s2s_direct} direct
            </span>
          </div>
          {Object.keys(diagnostics.vde_ter_link_id_counts).length === 0 ? (
            <div className="h-[240px] flex items-center justify-center text-xs font-mono text-slate-500">
              No VDE-TER bursts recorded in this run.
            </div>
          ) : (
            <EChartBox
              option={buildVdeTerAcmOption(diagnostics.vde_ter_link_id_counts)}
              height={240}
            />
          )}
        </div>

        {/* VDE-SAT Elevation vs C/(N0+I0) & PFD Margin */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              VDE-SAT 600 km LEO Elevation vs. Link Quality &amp; PFD Margin
            </h3>
            <span className="text-[11px] font-mono text-cyan-300">
              PFD Clamped: {diagnostics.vde_sat_pfd_clamped_tx} · #37/#38:{" "}
              {diagnostics.vde_sat_ul_var_short_tx}
            </span>
          </div>
          {diagnostics.vde_sat_elevation_samples.length === 0 ? (
            <div className="h-[240px] flex items-center justify-center text-xs font-mono text-slate-500">
              No VDE-SAT LEO pass telemetry recorded in this run.
            </div>
          ) : (
            <EChartBox
              option={buildVdeSatElevationOption(diagnostics.vde_sat_elevation_samples)}
              height={240}
            />
          )}
        </div>
      </div>
    </div>
  );
}
