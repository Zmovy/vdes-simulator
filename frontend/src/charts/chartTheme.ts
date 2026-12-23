import type { ThemeMode } from "../utils/labels";

export interface ChartPalette {
  textPrimary: string;
  textSecondary: string;
  textMuted: string;
  axisLine: string;
  splitLine: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
  shadowPointer: string;
  splitAreaEven: string;
  splitAreaOdd: string;
  dataZoomBg: string;
  dataZoomBorder: string;
  dataZoomFiller: string;
  // Muted, restrained engineering data colors
  primary: string; // Measured throughput / primary trace (cobalt blue)
  primaryBand: string; // 95% CI area
  theoretical: string; // Theoretical upper bound / nominal target (teal)
  theoreticalBarFill: string;
  secondary: string; // Latency / secondary curve (indigo/slate-violet)
  secondaryArea: string;
  warning: string; // SLA knee / AIS load / PFD margin (amber)
  danger: string; // SLA redline / collision (crimson)
  neutral: string; // Idle / reference line (slate)
  // Efficiency attribution 6-part palette
  effGoodput: string;
  effSignaling: string;
  effCollision: string;
  effPhyArq: string;
  effQuietPreempt: string;
  effIdle: string;
  // Waterfall 7-status semantic palette
  wfSuccess: string;
  wfCollision: string;
  wfRetransmit: string;
  wfSignaling: string;
  wfQuiet: string;
  wfPreempted: string;
  wfSelfInterference: string;
}

const LIGHT_PALETTE: ChartPalette = {
  textPrimary: "#0f172a",
  textSecondary: "#475569",
  textMuted: "#64748b",
  axisLine: "#cbd5e1",
  splitLine: "#e2e8f0",
  tooltipBg: "rgba(255, 255, 255, 0.97)",
  tooltipBorder: "#cbd5e1",
  tooltipText: "#0f172a",
  shadowPointer: "rgba(37, 99, 235, 0.05)",
  splitAreaEven: "rgba(248, 250, 252, 0.85)",
  splitAreaOdd: "rgba(241, 245, 249, 0.45)",
  dataZoomBg: "#f8fafc",
  dataZoomBorder: "#cbd5e1",
  dataZoomFiller: "rgba(37, 99, 235, 0.14)",
  primary: "#2563eb",
  primaryBand: "rgba(37, 99, 235, 0.14)",
  theoretical: "#0d9488",
  theoreticalBarFill: "rgba(13, 148, 136, 0.16)",
  secondary: "#6366f1",
  secondaryArea: "rgba(99, 102, 241, 0.10)",
  warning: "#d97706",
  danger: "#dc2626",
  neutral: "#94a3b8",
  effGoodput: "#0d9488",
  effSignaling: "#3b82f6",
  effCollision: "#dc2626",
  effPhyArq: "#d97706",
  effQuietPreempt: "#7c3aed",
  effIdle: "#cbd5e1",
  wfSuccess: "#059669",
  wfCollision: "#dc2626",
  wfRetransmit: "#d97706",
  wfSignaling: "#2563eb",
  wfQuiet: "#64748b",
  wfPreempted: "#7c3aed",
  wfSelfInterference: "#be185d",
};

const DARK_PALETTE: ChartPalette = {
  textPrimary: "#e6edf3",
  textSecondary: "#94a3b8",
  textMuted: "#7d8590",
  axisLine: "#30363d",
  splitLine: "#21262d",
  tooltipBg: "rgba(20, 25, 34, 0.96)",
  tooltipBorder: "#30363d",
  tooltipText: "#e6edf3",
  shadowPointer: "rgba(96, 165, 250, 0.07)",
  splitAreaEven: "rgba(22, 27, 34, 0.55)",
  splitAreaOdd: "rgba(30, 37, 48, 0.35)",
  dataZoomBg: "#141922",
  dataZoomBorder: "#30363d",
  dataZoomFiller: "rgba(96, 165, 250, 0.18)",
  primary: "#60a5fa",
  primaryBand: "rgba(96, 165, 250, 0.18)",
  theoretical: "#2dd4bf",
  theoreticalBarFill: "rgba(45, 212, 191, 0.22)",
  secondary: "#818cf8",
  secondaryArea: "rgba(129, 140, 248, 0.14)",
  warning: "#f59e0b",
  danger: "#f87171",
  neutral: "#64748b",
  effGoodput: "#2dd4bf",
  effSignaling: "#60a5fa",
  effCollision: "#f87171",
  effPhyArq: "#fbbf24",
  effQuietPreempt: "#a78bfa",
  effIdle: "#475569",
  wfSuccess: "#34d399",
  wfCollision: "#f87171",
  wfRetransmit: "#fbbf24",
  wfSignaling: "#60a5fa",
  wfQuiet: "#94a3b8",
  wfPreempted: "#a78bfa",
  wfSelfInterference: "#f472b6",
};

export function getChartPalette(theme: ThemeMode = "light"): ChartPalette {
  return theme === "dark" ? DARK_PALETTE : LIGHT_PALETTE;
}

export function buildBaseTooltip(theme: ThemeMode = "light") {
  const p = getChartPalette(theme);
  return {
    backgroundColor: p.tooltipBg,
    borderColor: p.tooltipBorder,
    borderWidth: 1,
    padding: [10, 12] as [number, number],
    textStyle: {
      color: p.tooltipText,
      fontSize: 12,
      fontFamily:
        'Inter, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif',
    },
    extraCssText:
      theme === "light"
        ? "box-shadow: 0 8px 24px rgba(15, 23, 42, 0.10); border-radius: 8px;"
        : "box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45); border-radius: 8px;",
  };
}
