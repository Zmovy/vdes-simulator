import { useState } from "react";
import type { EChartsOption } from "echarts";
import type { ProtocolDiagnostics } from "../api/types";
import type { ThemeMode } from "../utils/labels";
import { buildBaseTooltip, getChartPalette } from "./chartTheme";
import { EChartBox } from "./EChartBox";

export interface DiagnosticsChartsProps {
  diagnostics: ProtocolDiagnostics | null;
  theme?: ThemeMode;
}

const VDE_SAT_MSG_LABELS: Record<string, string> = {
  "#1": "#1 SBB1",
  "#2": "#2 SBB2",
  "#3": "#3 SBB3",
  "#4": "#4 SBB4",
  "#5": "#5 SBB5",
  "#6": "#6 SBB6",
  "#10": "#10 MAC",
  "#12": "#12 分配",
  "#13": "#13 上行ACK",
  "#14": "#14 下行短(ACK)",
  "#16": "#16 下行短",
  "#20": "#20 资源请求",
  "#23": "#23 上行短",
  "#24": "#24 上行5B",
  "#29": "#29 下行ACK",
  "#30": "#30 起始分片",
  "#31": "#31 续传分片",
  "#32": "#32 结束分片",
  "#33": "#33 上行短(ACK)",
  "#34": "#34 短消息ACK",
  "#36": "#36 下行短ACK",
  "#37": "#37 变长短(ACK)",
  "#38": "#38 变长短",
};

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

export function buildVdeSatLinkIdOption(
  ulLinkCounts: Record<string, number>,
  dlLinkCounts: Record<string, number>,
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const allKeys = Array.from(
    new Set([...Object.keys(ulLinkCounts), ...Object.keys(dlLinkCounts)])
  ).sort((a, b) => Number(a) - Number(b));

  const ulData = allKeys.map((k) => ulLinkCounts[k] ?? 0);
  const dlData = allKeys.map((k) => dlLinkCounts[k] ?? 0);

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: p.shadowPointer },
      },
    },
    legend: {
      top: 0,
      right: 8,
      textStyle: { color: p.textSecondary, fontSize: 11 },
    },
    grid: { left: 54, right: 24, top: 44, bottom: 48 },
    xAxis: {
      type: "category",
      data: allKeys.map((k) => `Link ID ${k}`),
      axisLine: { lineStyle: { color: p.axisLine } },
      axisTick: { show: false },
      axisLabel: {
        color: p.textPrimary,
        fontSize: 10,
        interval: 0,
        rotate: allKeys.length > 5 ? 20 : 0,
      },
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
        name: "卫星上行 (UL 20–24)",
        type: "bar",
        stack: "sat_lid",
        barMaxWidth: 28,
        data: ulData,
        itemStyle: { color: p.primary, borderRadius: [4, 4, 0, 0] },
      },
      {
        name: "卫星下行 (DL 25–29 / 32–34)",
        type: "bar",
        stack: "sat_lid",
        barMaxWidth: 28,
        data: dlData,
        itemStyle: { color: p.secondary, borderRadius: [4, 4, 0, 0] },
      },
    ],
  };
}

export function buildVdeSatMsgTypeOption(
  ulMsgCounts: Record<string, number>,
  dlMsgCounts: Record<string, number>,
  theme: ThemeMode = "light"
): EChartsOption {
  const p = getChartPalette(theme);
  const allKeys = Array.from(
    new Set([...Object.keys(ulMsgCounts), ...Object.keys(dlMsgCounts)])
  ).sort((a, b) => {
    const na = Number(a.replace("#", ""));
    const nb = Number(b.replace("#", ""));
    if (!Number.isNaN(na) && !Number.isNaN(nb)) return na - nb;
    return a.localeCompare(b);
  });

  return {
    backgroundColor: "transparent",
    tooltip: {
      ...buildBaseTooltip(theme),
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: p.shadowPointer },
      },
    },
    legend: {
      top: 0,
      right: 8,
      textStyle: { color: p.textSecondary, fontSize: 11 },
    },
    grid: { left: 54, right: 32, top: 44, bottom: 58 },
    xAxis: {
      type: "category",
      data: allKeys.map((k) => VDE_SAT_MSG_LABELS[k] ?? k),
      axisLine: { lineStyle: { color: p.axisLine } },
      axisTick: { show: false },
      axisLabel: {
        color: p.textPrimary,
        fontSize: 10,
        interval: 0,
        rotate: allKeys.length > 5 ? 28 : 0,
      },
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
        name: "卫星上行消息",
        type: "bar",
        stack: "sat_msg",
        barMaxWidth: 26,
        data: allKeys.map((k) => ulMsgCounts[k] ?? 0),
        itemStyle: { color: p.primary, borderRadius: [4, 4, 0, 0] },
      },
      {
        name: "卫星下行消息",
        type: "bar",
        stack: "sat_msg",
        barMaxWidth: 26,
        data: allKeys.map((k) => dlMsgCounts[k] ?? 0),
        itemStyle: { color: p.secondary, borderRadius: [4, 4, 0, 0] },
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
  const [satDistView, setSatDistView] = useState<"link_id" | "msg_type">("link_id");

  if (!diagnostics) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-white/70 dark:bg-surface-dark/40 p-10 text-center text-xs text-slate-500 dark:text-slate-400">
        请运行单次仿真以查看各子系统深度协议诊断（AIS 双信道负载、LAIS CH 75/76、ASM 静默期与卫星上行、VDE-TER ACM
        调阶分布与 VDE-SAT 上/下行 Link ID 及仰角/PFD 遥测）。
      </div>
    );
  }

  const aisOverRedline = diagnostics.ais_load_ch1 > 0.5 || diagnostics.ais_load_ch2 > 0.5;
  const hasCongestion =
    diagnostics.ais_class_b_so_congested_frames > 0 || diagnostics.asm_rate_limit_blocks > 0;

  const ulLids = diagnostics.vde_sat_ul_link_id_counts ?? {};
  const dlLids = diagnostics.vde_sat_dl_link_id_counts ?? {};
  const ulMsgs = diagnostics.vde_sat_ul_msg_type_counts ?? {};
  const dlMsgs = diagnostics.vde_sat_dl_msg_type_counts ?? {};
  const hasVdeSatDist =
    Object.keys(ulLids).length > 0 ||
    Object.keys(dlLids).length > 0 ||
    Object.keys(ulMsgs).length > 0 ||
    Object.keys(dlMsgs).length > 0;

  const ch75Tx = diagnostics.ais_msg27_ch75_tx_count ?? 0;
  const ch76Tx = diagnostics.ais_msg27_ch76_tx_count ?? 0;
  const ch75Dec = diagnostics.ais_msg27_ch75_decoded ?? 0;
  const ch76Dec = diagnostics.ais_msg27_ch76_decoded ?? 0;
  const asmSatTx = diagnostics.asm_sat_link4_tx_count ?? 0;
  const asmSatDec = diagnostics.asm_sat_link4_rx_decoded ?? 0;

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
      {/* Row 1: AIS, LAIS, ASM & VDE-TER Diagnostic KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
        {statCard(
          "AIS 信道 1 / 信道 2 负载",
          `${(diagnostics.ais_load_ch1 * 100).toFixed(1)}% / ${(diagnostics.ais_load_ch2 * 100).toFixed(1)}%`,
          diagnostics.ais_spatial_aggregate_goodput_kbps !== undefined &&
            diagnostics.ais_spatial_aggregate_goodput_kbps > 0
            ? `双信道红线 50% · 广域复用 ${diagnostics.ais_spatial_aggregate_goodput_kbps.toFixed(2)} kbps (${(
                diagnostics.ais_spatial_reuse_factor ?? 1
              ).toFixed(1)}×)`
            : "双信道安全负载红线 50%",
          aisOverRedline
        )}
        {statCard(
          "LAIS 长距 Msg 27（CH 75 / CH 76）",
          `CH75: ${ch75Dec}/${ch75Tx} · CH76: ${ch76Dec}/${ch76Tx}`,
          `星载总解码 ${diagnostics.ais_msg27_rx_decoded ?? 0}/${diagnostics.ais_msg27_tx_count} 条 · 吞吐 ${(
            diagnostics.ais_msg27_goodput_kbps ?? 0
          ).toFixed(3)} kbps`
        )}
        {statCard(
          "ASM 卫星上行（Link ID 4）",
          `${asmSatDec} / ${asmSatTx} 条`,
          `8 ms 卫星保护时隙解码/发射 · 静默触发 ${diagnostics.asm_quiet_time_triggers} 次 / 限流 ${diagnostics.asm_rate_limit_blocks} 次`,
          hasCongestion
        )}
        {statCard(
          "AIS 意定复用 / Class B 拥塞帧",
          `${diagnostics.ais_intentional_reuse_count} 次 / ${diagnostics.ais_class_b_so_congested_frames} 帧`,
          "120 NM 规则复用与 Class B SO 4 帧迟滞降频统计",
          diagnostics.ais_class_b_so_congested_frames > 0
        )}
        {statCard(
          "VDE-TER 借用空闲 LC / ACM 调阶",
          `${diagnostics.vde_ter_borrowed_lc_rac_tx} / ${diagnostics.vde_ter_acm_link_changes}`,
          `长会话完成 ${diagnostics.vde_ter_long_sessions_completed} 次 · 船间 ${diagnostics.vde_ter_s2s_relayed} 中继 / ${diagnostics.vde_ter_s2s_direct} 直连`
        )}
        {statCard(
          "VDE-SAT 会话交付与限流统计",
          `上行 ${diagnostics.vde_sat_ul_sessions_completed} / 下行 ${diagnostics.vde_sat_dl_sessions_completed}`,
          `上行会话 ${diagnostics.vde_sat_ul_sessions_completed} 完成（${diagnostics.vde_sat_ul_sessions_failed ?? 0} 超时）· 15分限流 ${diagnostics.vde_sat_rac_rate_limited} 次 · ACM ${diagnostics.vde_sat_acm_link_changes ?? 0} 次`
        )}
      </div>

      {/* Row 2: VDE-TER ACM + VDE-SAT UL/DL Link ID & Msg Type Distribution */}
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

        {/* VDE-SAT UL/DL Link ID & Message Type Distribution */}
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] space-y-2">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                VDE-SAT 上/下行 Link ID 与消息类型分布
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
                #37/#38 变长短消息 {diagnostics.vde_sat_ul_var_short_tx} 条 · PFD 钳位{" "}
                {diagnostics.vde_sat_pfd_clamped_tx} 次
              </p>
            </div>
            <div
              className="inline-flex rounded-md border border-slate-200 dark:border-slate-700 bg-slate-100/80 dark:bg-canvas-dark p-0.5 text-[11px]"
              role="group"
              aria-label="VDE-SAT 分布视图切换"
            >
              <button
                type="button"
                onClick={() => setSatDistView("link_id")}
                className={`px-2 py-0.5 rounded font-medium transition-colors ${
                  satDistView === "link_id"
                    ? "bg-white dark:bg-surface-dark text-blue-700 dark:text-blue-300 shadow-sm"
                    : "text-slate-600 dark:text-slate-400"
                }`}
              >
                Link ID
              </button>
              <button
                type="button"
                onClick={() => setSatDistView("msg_type")}
                className={`px-2 py-0.5 rounded font-medium transition-colors ${
                  satDistView === "msg_type"
                    ? "bg-white dark:bg-surface-dark text-blue-700 dark:text-blue-300 shadow-sm"
                    : "text-slate-600 dark:text-slate-400"
                }`}
              >
                消息类型
              </button>
            </div>
          </div>
          {!hasVdeSatDist ? (
            <div className="h-[250px] flex items-center justify-center text-xs text-slate-500 dark:text-slate-400">
              当前仿真未记录到 VDE-SAT 上/下行突发发射。
            </div>
          ) : (
            <EChartBox
              option={
                satDistView === "link_id"
                  ? buildVdeSatLinkIdOption(ulLids, dlLids, theme)
                  : buildVdeSatMsgTypeOption(ulMsgs, dlMsgs, theme)
              }
              height={250}
            />
          )}
        </div>
      </div>

      {/* Row 3: VDE-SAT 600 km LEO Elevation vs C/(N0+I0) & PFD Margin */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] space-y-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              VDE-SAT 600 km 低轨卫星仰角与链路质量 / PFD 余量
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
              过境仰角采样 {diagnostics.vde_sat_elevation_samples.length} 点 · PFD 掩模钳位{" "}
              {diagnostics.vde_sat_pfd_clamped_tx} 次
            </p>
          </div>
        </div>
        {diagnostics.vde_sat_elevation_samples.length === 0 ? (
          <div className="h-[240px] flex items-center justify-center text-xs text-slate-500 dark:text-slate-400">
            当前仿真未记录到 VDE-SAT 卫星过境遥测（可切换至「远洋开阔海域卫星覆盖」或「突发应急/高并发接入风暴」场景）。
          </div>
        ) : (
          <EChartBox
            option={buildVdeSatElevationOption(diagnostics.vde_sat_elevation_samples, theme)}
            height={240}
          />
        )}
      </div>
    </div>
  );
}
