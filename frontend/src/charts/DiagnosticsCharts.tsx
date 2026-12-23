import type { EChartsOption } from "echarts";
import type { ProtocolDiagnostics } from "../api/types";
import type { ThemeMode } from "../utils/labels";
import { buildBaseTooltip, getChartPalette } from "./chartTheme";
import { EChartBox } from "./EChartBox";

export interface DiagnosticsChartsProps {
  diagnostics: ProtocolDiagnostics | null;
  theme?: ThemeMode;
}

export function buildVdeTerAcmOption(
  linkCounts: Record<string, number>,
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const keys = Object.keys(linkCounts).sort((a, b) => Number(a) - Number(b));
  const values = keys.map((k) => linkCounts[k]);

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
        const first = list[0] as { name?: string; value?: number } | undefined;
        if (!first) return "";
        return `<b>${first.name}</b><br/>发射突发数：<b>${first.value ?? 0} 次</b>`;
      },
    },
    grid: { left: 52, right: 20, top: 28, bottom: 34 },
    xAxis: {
      type: "category",
      data: keys.map((k) => `Link ID ${k}`),
      axisLine: { lineStyle: { color: p.axisLine } },
      axisTick: { show: false },
      axisLabel: { color: p.textPrimary, fontSize: 11 },
    },
    yAxis: {
      type: "value",
      name: "突发次数",
      nameTextStyle: { color: p.textSecondary, fontSize: 11 },
      splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
      axisLabel: { color: p.textSecondary, fontSize: 11 },
    },
    series: [
      {
        name: "VDE-TER 发射突发数",
        type: "bar",
        barMaxWidth: 36,
        data: values,
        label: {
          show: true,
          position: "top",
          color: p.textPrimary,
          fontSize: 11,
        },
        itemStyle: { color: p.primary, borderRadius: [4, 4, 0, 0] },
      },
    ],
  };
}

export function buildVdeSatElevationOption(
  samples: ProtocolDiagnostics["vde_sat_elevation_samples"],
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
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
    grid: { left: 58, right: 58, top: 42, bottom: 42 },
    xAxis: {
      type: "category",
      data: samples.map((s) => `${s.elevation_deg.toFixed(1)}°`),
      name: "LEO 卫星仰角 (°)",
      nameLocation: "middle",
      nameGap: 26,
      nameTextStyle: { color: p.textSecondary, fontSize: 11 },
      axisLine: { lineStyle: { color: p.axisLine } },
      axisLabel: { color: p.textSecondary, fontSize: 10 },
    },
    yAxis: [
      {
        type: "value",
        name: "C/(N0+I0) dB·Hz",
        nameTextStyle: { color: p.primary, fontSize: 10 },
        splitLine: { lineStyle: { color: p.splitLine, type: "dashed" } },
        axisLabel: { color: p.textSecondary, fontSize: 10 },
      },
      {
        type: "value",
        name: "PFD 余量 (dB)",
        nameTextStyle: { color: p.warning, fontSize: 10 },
        splitLine: { show: false },
        axisLabel: { color: p.warning, fontSize: 10 },
      },
    ],
    series: [
      {
        name: "载噪干扰比 C/(N0+I0) (dB·Hz)",
        type: "line",
        yAxisIndex: 0,
        smooth: 0.15,
        data: samples.map((s) => s.c_n0_i0_db_hz),
        itemStyle: { color: p.primary },
        lineStyle: { color: p.primary, width: 2.2 },
      },
      {
        name: "PFD 掩模余量 (dB)",
        type: "line",
        yAxisIndex: 1,
        smooth: 0.15,
        data: samples.map((s) => s.pfd_margin_db),
        itemStyle: { color: p.warning },
        lineStyle: { color: p.warning, type: "dashed", width: 2 },
      },
    ],
  };
}

export function DiagnosticsCharts({ diagnostics, theme = "light" }: DiagnosticsChartsProps) {
  if (!diagnostics) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-white/70 dark:bg-surface-dark/40 p-10 text-center text-xs text-slate-500 dark:text-slate-400">
        请运行单次仿真以查看各子系统深度协议诊断（AIS 双信道负载、ASM 静默期触发、VDE-TER ACM
        调阶分布与 VDE-SAT 低轨卫星仰角/PFD 余量）。
      </div>
    );
  }

  const aisOverRedline = diagnostics.ais_load_ch1 > 0.5 || diagnostics.ais_load_ch2 > 0.5;
  const hasCongestion =
    diagnostics.ais_class_b_so_congested_frames > 0 || diagnostics.asm_rate_limit_blocks > 0;

  const statCard = (label: string, value: string, hint: string, alert = false) => (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <div className="text-xs font-medium text-slate-500 dark:text-slate-400">{label}</div>
      <div
        className={`text-base font-mono font-semibold mt-1 tabular-nums ${
          alert
            ? "text-amber-700 dark:text-amber-400"
            : "text-slate-900 dark:text-slate-100"
        }`}
      >
        {value}
      </div>
      <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">{hint}</div>
    </div>
  );

  return (
    <div className="space-y-4">
      {/* AIS & ASM & VDE-TER Diagnostic KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        {statCard(
          "AIS 信道 1 / 信道 2 负载",
          `${(diagnostics.ais_load_ch1 * 100).toFixed(1)}% / ${(diagnostics.ais_load_ch2 * 100).toFixed(1)}%`,
          "双信道安全负载红线 50%",
          aisOverRedline
        )}
        {statCard(
          "AIS 意定复用 / Class B 拥塞帧",
          `${diagnostics.ais_intentional_reuse_count} 次 / ${diagnostics.ais_class_b_so_congested_frames} 帧`,
          diagnostics.ais_spatial_aggregate_goodput_kbps !== undefined &&
            diagnostics.ais_spatial_aggregate_goodput_kbps > 0
            ? `广域复用 ${diagnostics.ais_spatial_aggregate_goodput_kbps.toFixed(2)} kbps (${(
                diagnostics.ais_spatial_reuse_factor ?? 1
              ).toFixed(1)}×) · Msg 27 ${(diagnostics.ais_msg27_goodput_kbps ?? 0).toFixed(2)} kbps`
            : "120 NM 规则复用与 Class B SO 降频统计",
          diagnostics.ais_class_b_so_congested_frames > 0
        )}
        {statCard(
          "ASM 静默期触发 / 限流拦截",
          `${diagnostics.asm_quiet_time_triggers} 次 / ${diagnostics.asm_rate_limit_blocks} 次`,
          "强制静默期倍率与单信道 50+22 槽/分限流",
          hasCongestion
        )}
        {statCard(
          "VDE-TER 借用空闲 LC / ACM 调阶",
          `${diagnostics.vde_ter_borrowed_lc_rac_tx} / ${diagnostics.vde_ter_acm_link_changes}`,
          "空闲逻辑信道借用与自适应编码调制切换次数"
        )}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {/* VDE-TER ACM Link ID Distribution */}
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] space-y-2">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                VDE-TER 自适应编码调制 (ACM) 分布
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
                #92 短消息投递率 {(diagnostics.vde_ter_short_92_pdr * 100).toFixed(1)}% · 船间通信{" "}
                {diagnostics.vde_ter_s2s_relayed} 次中继 / {diagnostics.vde_ter_s2s_direct} 次直连
              </p>
            </div>
          </div>
          {Object.keys(diagnostics.vde_ter_link_id_counts).length === 0 ? (
            <div className="h-[250px] flex items-center justify-center text-xs text-slate-500 dark:text-slate-400">
              当前仿真未记录到 VDE-TER 突发发射。
            </div>
          ) : (
            <EChartBox
              option={buildVdeTerAcmOption(diagnostics.vde_ter_link_id_counts, theme)}
              height={250}
            />
          )}
        </div>

        {/* VDE-SAT Elevation vs C/(N0+I0) & PFD Margin */}
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] space-y-2">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                VDE-SAT 600 km 低轨卫星仰角与链路质量 / PFD 余量
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
                PFD 钳位 {diagnostics.vde_sat_pfd_clamped_tx} 次 · #37/#38 变长短消息{" "}
                {diagnostics.vde_sat_ul_var_short_tx} 条
              </p>
            </div>
          </div>
          {diagnostics.vde_sat_elevation_samples.length === 0 ? (
            <div className="h-[250px] flex items-center justify-center text-xs text-slate-500 dark:text-slate-400">
              当前仿真未记录到 VDE-SAT 卫星过境遥测（可切换至「远洋开阔海域卫星覆盖」场景）。
            </div>
          ) : (
            <EChartBox
              option={buildVdeSatElevationOption(diagnostics.vde_sat_elevation_samples, theme)}
              height={250}
            />
          )}
        </div>
      </div>
    </div>
  );
}
