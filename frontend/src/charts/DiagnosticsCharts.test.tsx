import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  DiagnosticsCharts,
  buildVdeSatLinkIdOption,
  buildVdeSatMsgTypeOption,
} from "./DiagnosticsCharts";
import type { ProtocolDiagnostics } from "../api/types";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  })),
}));

const MOCK_DIAGNOSTICS: ProtocolDiagnostics = {
  ais_load_ch1: 0.17,
  ais_load_ch2: 0.18,
  ais_goodput_scope: "satellite_single_receiver",
  ais_spatial_aggregate_goodput_kbps: 2.1,
  ais_spatial_reuse_factor: 1.1,
  ais_class_b_so_congested_frames: 0,
  ais_intentional_reuse_count: 0,
  ais_msg27_tx_count: 118,
  ais_msg27_rx_decoded: 116,
  ais_msg27_goodput_kbps: 0.0619,
  ais_msg27_ch75_tx_count: 59,
  ais_msg27_ch76_tx_count: 59,
  ais_msg27_ch75_decoded: 58,
  ais_msg27_ch76_decoded: 58,
  asm_load_ch1: 0.03,
  asm_load_ch2: 0.025,
  asm_quiet_time_triggers: 120,
  asm_rate_limit_blocks: 0,
  asm_sat_link4_tx_count: 129,
  asm_sat_link4_rx_decoded: 126,
  asm_goodput_scope: "satellite_single_receiver",
  vde_ter_acm_link_changes: 0,
  vde_ter_borrowed_lc_rac_tx: 0,
  vde_ter_short_92_pdr: 1.0,
  vde_ter_long_sessions_completed: 0,
  vde_ter_s2s_relayed: 0,
  vde_ter_s2s_direct: 0,
  vde_ter_link_id_counts: {},
  vde_sat_pfd_clamped_tx: 3478,
  vde_sat_rac_rate_limited: 12,
  vde_sat_ul_var_short_tx: 165,
  vde_sat_ul_sessions_completed: 10,
  vde_sat_ul_sessions_failed: 0,
  vde_sat_dl_sessions_completed: 2,
  vde_sat_acm_link_changes: 3,
  vde_sat_ul_link_id_counts: { "20": 23, "21": 40, "22": 34, "23": 41, "24": 68 },
  vde_sat_dl_link_id_counts: { "25": 2, "26": 6, "27": 4, "32": 62 },
  vde_sat_ul_msg_type_counts: { "#20": 15, "#29": 8, "#30": 10, "#37": 95, "#38": 70 },
  vde_sat_dl_msg_type_counts: { "#10": 9, "#12": 9, "#13": 12, "#34": 14, "#30": 2, "#32": 2 },
  vde_sat_elevation_samples: [
    { time_s: 10, elevation_deg: 55.0, c_n0_i0_db_hz: 56.2, pfd_margin_db: -0.8, link_id: 27 },
    { time_s: 60, elevation_deg: 35.0, c_n0_i0_db_hz: 52.4, pfd_margin_db: -1.2, link_id: 26 },
  ],
};

describe("DiagnosticsCharts VDE-SAT Link ID 与 LAIS/ASM 卫星诊断", () => {
  it("buildVdeSatLinkIdOption 正确构建上行 (20-24) 与下行 (25-29/32-34) 分组柱状图", () => {
    const opt = buildVdeSatLinkIdOption(
      MOCK_DIAGNOSTICS.vde_sat_ul_link_id_counts ?? {},
      MOCK_DIAGNOSTICS.vde_sat_dl_link_id_counts ?? {}
    );
    const xAxis = opt.xAxis as { data?: string[] };
    const series = (opt.series as Array<{ name?: string; data?: number[] }>) ?? [];
    expect(xAxis.data).toContain("Link ID 20");
    expect(xAxis.data).toContain("Link ID 24");
    expect(xAxis.data).toContain("Link ID 32");
    expect(series.length).toBe(2);
    expect(series[0].name).toContain("上行");
    expect(series[1].name).toContain("下行");
  });

  it("buildVdeSatMsgTypeOption 正确构建 VDE-SAT 上/下行消息类型分布", () => {
    const opt = buildVdeSatMsgTypeOption(
      MOCK_DIAGNOSTICS.vde_sat_ul_msg_type_counts ?? {},
      MOCK_DIAGNOSTICS.vde_sat_dl_msg_type_counts ?? {}
    );
    const xAxis = opt.xAxis as { data?: string[] };
    expect((xAxis.data ?? []).length).toBeGreaterThanOrEqual(4);
  });

  it("渲染 LAIS CH75/CH76 独立统计卡片、ASM Link ID 4 卡片及 VDE-SAT Link ID 分布图", () => {
    render(<DiagnosticsCharts diagnostics={MOCK_DIAGNOSTICS} />);

    expect(screen.getByText(/LAIS 长距 Msg 27（CH 75 \/ CH 76）/i)).toBeInTheDocument();
    expect(screen.getByText(/CH75: 58\/59/i)).toBeInTheDocument();
    expect(screen.getByText(/CH76: 58\/59/i)).toBeInTheDocument();
    expect(screen.getByText(/ASM 卫星上行（Link ID 4）/i)).toBeInTheDocument();
    expect(screen.getByText(/126 \/ 129/i)).toBeInTheDocument();
    expect(screen.getByText(/VDE-SAT 上\/下行 Link ID 与消息类型分布/i)).toBeInTheDocument();
    expect(screen.getByText(/上行会话 10 完成/i)).toBeInTheDocument();
  });
});
