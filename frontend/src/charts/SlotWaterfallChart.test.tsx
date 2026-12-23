import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  SlotWaterfallChart,
  WATERFALL_LANES,
  WATERFALL_STATUS_META,
  buildSlotWaterfallOption,
} from "./SlotWaterfallChart";
import type { WaterfallData } from "../api/types";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  })),
  graphic: {
    clipRectByRect: (
      target: { x: number; y: number; width: number; height: number },
      rect: { x: number; y: number; width: number; height: number }
    ) => {
      const x = Math.max(target.x, rect.x);
      const x2 = Math.min(target.x + target.width, rect.x + rect.width);
      const y = Math.max(target.y, rect.y);
      const y2 = Math.min(target.y + target.height, rect.y + rect.height);
      if (x2 >= x && y2 >= y) {
        return { x, y, width: x2 - x, height: y2 - y };
      }
      return undefined;
    },
  },
}));

const MOCK_WATERFALL: WaterfallData = {
  total_frames: 3,
  captured_frames: [0, 1, 2],
  frame_event_counts: { "0": 4, "1": 1, "2": 0 },
  lanes: [...WATERFALL_LANES],
  events: [
    {
      frame: 0,
      slot: 12,
      lane: "ais1",
      status: "success",
      subsystem: "ais",
      tx_node_id: 1,
      mmsi: 200000001,
      link_id: null,
      sinr_db: 24.5,
      msg_type: "Msg1",
      num_slots: 1,
    },
    {
      frame: 0,
      slot: 18,
      lane: "asm1",
      status: "collision",
      subsystem: "asm",
      tx_node_id: 2,
      mmsi: 200000002,
      link_id: 7,
      sinr_db: 1.2,
      msg_type: "ASM_ADDR",
      num_slots: 3,
    },
    {
      frame: 0,
      slot: 0,
      lane: "vde_sat_dl",
      status: "signaling",
      subsystem: "vde_sat",
      tx_node_id: 20000,
      mmsi: 900000001,
      link_id: 32,
      sinr_db: 31.0,
      msg_type: "BBSC_#1",
      num_slots: 30,
    },
    {
      frame: 0,
      slot: 630,
      lane: "vde_sat_ul",
      status: "preempted",
      subsystem: "vde_sat",
      tx_node_id: 3,
      mmsi: 200000003,
      link_id: 20,
      sinr_db: null,
      msg_type: "RAC_#20",
      num_slots: 5,
    },
    {
      frame: 1,
      slot: 2248,
      lane: "vde_sat_dl",
      status: "retransmit",
      subsystem: "vde_sat",
      tx_node_id: 20000,
      mmsi: 900000001,
      link_id: 27,
      sinr_db: 15.8,
      msg_type: "DL_#31",
      num_slots: 1,
    },
  ],
};

type CustomRenderItemFn = (
  params: { coordSys: { x: number; y: number; width: number; height: number } },
  api: {
    value: (dim: number) => number;
    coord: (val: [number, number]) => [number, number];
    size: (val: [number, number]) => [number, number];
  }
) => { shape?: { x: number; y: number; width: number; height: number } } | null | undefined;

describe("SlotWaterfallChart 中文时隙瀑布图", () => {
  it("使用 custom 系列左对齐绘制、启用绘图区裁剪并保持 1-slot 最小可见宽度", () => {
    const option = buildSlotWaterfallOption(MOCK_WATERFALL, 0);
    const xAxis = option.xAxis as Record<string, unknown>;
    const yAxis = option.yAxis as Record<string, unknown>;
    const grid = option.grid as Record<string, number>;
    const dataZoom = option.dataZoom as Array<Record<string, unknown>>;

    expect(xAxis.min).toBe(0);
    expect(xAxis.max).toBe(2250);
    expect((yAxis.data as string[]).length).toBe(WATERFALL_LANES.length);
    expect(grid.left).toBeGreaterThanOrEqual(168);
    expect(((yAxis.axisLabel as Record<string, unknown>)?.margin as number) ?? 0).toBeGreaterThanOrEqual(10);

    // dataZoom 必须设置 filterMode: 'none'，避免跨边界多时隙突发被意外过滤
    for (const dz of dataZoom) {
      expect(dz.filterMode).toBe("none");
    }

    const series = (option.series as Array<Record<string, unknown>>) ?? [];
    expect(series.length).toBe(7);

    // 全部系列均为 custom 且启用 clip: true
    for (const s of series) {
      expect(s.type).toBe("custom");
      expect(s.clip).toBe(true);
    }

    const totalFrame0Points = series.reduce(
      (acc, s) => acc + ((s.data as unknown[] | undefined)?.length ?? 0),
      0
    );
    expect(totalFrame0Points).toBe(4);

    // 异常/关键事件 z 层级必须严格高于普通绿色成功发射
    const zByName = new Map(series.map((s) => [String(s.name), Number(s.z ?? 0)]));
    const successZ = zByName.get(WATERFALL_STATUS_META.success.label) ?? 0;
    expect(zByName.get(WATERFALL_STATUS_META.collision.label) ?? 0).toBeGreaterThan(successZ);
    expect(zByName.get(WATERFALL_STATUS_META.preempted.label) ?? 0).toBeGreaterThan(successZ);
    expect(zByName.get(WATERFALL_STATUS_META.self_interference.label) ?? 0).toBeGreaterThan(successZ);
    expect(zByName.get(WATERFALL_STATUS_META.retransmit.label) ?? 0).toBeGreaterThan(successZ);

    // 模拟全帧视图（0–2250 映射到 900px 绘图区，1 slot = 0.4px）
    const coordSys = { x: 176, y: 18, width: 900, height: 340 };
    const fullViewApi = (tuple: [number, number, number]) => ({
      value: (dim: number) => tuple[dim],
      coord: ([slot, lane]: [number, number]): [number, number] => [
        coordSys.x + (slot / 2250) * coordSys.width,
        coordSys.y + (lane + 0.5) * (coordSys.height / 9),
      ],
      size: (): [number, number] => [coordSys.width / 2250, coordSys.height / 9],
    });

    // 1) slot = 0, num_slots = 30 的蓝色控制信令必须从 coordSys.x 向右延伸，严禁向左越界
    const signalingSeries = series.find((s) => s.name === WATERFALL_STATUS_META.signaling.label)!;
    const renderSignaling = signalingSeries.renderItem as CustomRenderItemFn;
    const slot0Rect = renderSignaling({ coordSys }, fullViewApi([0, 8, 30]));
    expect(slot0Rect?.shape?.x).toBeCloseTo(coordSys.x, 4);
    expect(slot0Rect?.shape?.x).toBeGreaterThanOrEqual(coordSys.x);
    expect(slot0Rect?.shape?.width).toBeCloseTo((30 / 2250) * coordSys.width, 2);

    // 2) 1-slot 绿色成功发射在全帧视图（单槽仅 0.4px）下仍须具备 >= 1.8px 最小可见宽度
    const successSeries = series.find((s) => s.name === WATERFALL_STATUS_META.success.label)!;
    const renderSuccess = successSeries.renderItem as CustomRenderItemFn;
    const oneSlotRect = renderSuccess({ coordSys }, fullViewApi([12, 0, 1]));
    expect(oneSlotRect?.shape?.x).toBeCloseTo(coordSys.x + (12 / 2250) * coordSys.width, 4);
    expect(oneSlotRect?.shape?.width).toBeGreaterThanOrEqual(1.8);

    // 3) 缩放导致突发起点位于左边界之外时，clipRectByRect 将矩形严格裁剪在 coordSys 内
    const zoomedOutLeftApi = {
      value: (dim: number) => [0, 8, 30][dim],
      coord: ([slot, lane]: [number, number]): [number, number] => [
        coordSys.x + ((slot - 10) / 100) * coordSys.width,
        coordSys.y + (lane + 0.5) * (coordSys.height / 9),
      ],
      size: (): [number, number] => [coordSys.width / 100, coordSys.height / 9],
    };
    const clippedRect = renderSignaling({ coordSys }, zoomedOutLeftApi);
    expect(clippedRect?.shape?.x).toBe(coordSys.x);
    expect((clippedRect?.shape?.width ?? 0)).toBeGreaterThan(0);

    const statuses = [
      "success",
      "collision",
      "retransmit",
      "signaling",
      "quiet",
      "preempted",
      "self_interference",
    ] as const;
    for (const status of statuses) {
      expect(WATERFALL_STATUS_META[status].label.length).toBeGreaterThan(0);
    }
  });

  it("支持多帧（含时间区间与空帧）切换与 7 种语义状态图例筛选", () => {
    render(<SlotWaterfallChart waterfall={MOCK_WATERFALL} />);

    expect(screen.getByText(/每帧 = 1 分钟 UTC（2250 时隙）/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /第 0 帧 \(00:00–01:00\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /第 1 帧 \(01:00–02:00\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /第 2 帧 \(02:00–03:00\)/i })).toBeInTheDocument();
    expect(screen.getByText(/第 0 帧共 4 条射频事件/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /第 1 帧 \(01:00–02:00\)/i }));
    expect(screen.getByText(/第 1 帧共 1 条射频事件/i)).toBeInTheDocument();

    // 切换至事件数为 0 的第 2 帧：仍正常可选并提示“本帧无射频事件”
    fireEvent.click(screen.getByRole("button", { name: /第 2 帧 \(02:00–03:00\)/i }));
    expect(screen.getByText(/本帧无射频事件/i)).toBeInTheDocument();
  });

  it("帧数较多（>5 帧）时提供下拉选择器与上一帧/下一帧快捷切换", () => {
    const manyFramesWaterfall: WaterfallData = {
      total_frames: 7,
      captured_frames: [0, 1, 2, 3, 4, 5, 6],
      frame_event_counts: { "0": 1, "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6": 1 },
      lanes: [...WATERFALL_LANES],
      events: [
        MOCK_WATERFALL.events[0],
        { ...MOCK_WATERFALL.events[4], frame: 6 },
      ],
    };

    render(<SlotWaterfallChart waterfall={manyFramesWaterfall} />);
    const select = screen.getByLabelText(/选择 UTC 帧/i) as HTMLSelectElement;
    expect(select.options.length).toBe(7);

    fireEvent.click(screen.getByRole("button", { name: /下一帧/i }));
    expect(select.value).toBe("1");
    expect(screen.getByText(/本帧无射频事件/i)).toBeInTheDocument();

    fireEvent.change(select, { target: { value: "6" } });
    expect(screen.getByText(/第 6 帧共 1 条射频事件/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /上一帧/i }));
    expect(select.value).toBe("5");
  });

  it("聚合槽位 tx_count > 1 时在 Tooltip 展示并发发射与冲突统计，副标题展示聚合数与原始事件总数", () => {
    const aggWaterfall: WaterfallData = {
      total_frames: 1,
      captured_frames: [0],
      frame_event_counts: { "0": 2 },
      frame_raw_event_counts: { "0": 14500 },
      lanes: [...WATERFALL_LANES],
      events: [
        {
          frame: 0,
          slot: 1850,
          lane: "ais1",
          status: "collision",
          subsystem: "ais",
          tx_node_id: 42,
          mmsi: 200000042,
          link_id: null,
          sinr_db: -2.4,
          sinr_avg_db: 3.1,
          msg_type: "1",
          num_slots: 1,
          tx_count: 5,
          collision_count: 3,
          preempted_count: 0,
        },
        {
          frame: 0,
          slot: 2100,
          lane: "vde_sat_ul",
          status: "preempted",
          subsystem: "vde_sat",
          tx_node_id: 88,
          mmsi: 200000088,
          link_id: 21,
          sinr_db: null,
          msg_type: "37",
          num_slots: 1,
          tx_count: 2,
          collision_count: 0,
          preempted_count: 1,
        },
      ],
    };

    const option = buildSlotWaterfallOption(aggWaterfall, 0);
    const tooltip = option.tooltip as { formatter?: (p: unknown) => string };
    const html = tooltip.formatter?.({ data: { meta: aggWaterfall.events[0] } }) ?? "";
    expect(html).toContain("并发发射");
    expect(html).toContain("5");
    expect(html).toContain("冲突");
    expect(html).toContain("3");

    render(<SlotWaterfallChart waterfall={aggWaterfall} />);
    expect(screen.getByText(/全帧 0–2249 完整统计/i)).toBeInTheDocument();
    expect(screen.getByText(/2 个聚合时隙单元/i)).toBeInTheDocument();
    expect(screen.getByText(/14,500 条原始射频事件|14500 条原始射频事件/i)).toBeInTheDocument();
  });
});
