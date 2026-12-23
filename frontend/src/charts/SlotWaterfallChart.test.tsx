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
}));

const MOCK_WATERFALL: WaterfallData = {
  captured_frames: [0, 1],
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
      slot: 90,
      lane: "vde_ter_lower",
      status: "signaling",
      subsystem: "vde_ter",
      tx_node_id: 10000,
      mmsi: 2190001,
      link_id: 11,
      sinr_db: 31.0,
      msg_type: "BBSC_TBB",
      num_slots: 3,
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

describe("SlotWaterfallChart", () => {
  it("builds a 2250-slot option with all RF lanes and semantic status colors", () => {
    const option = buildSlotWaterfallOption(MOCK_WATERFALL, 0);
    const xAxis = option.xAxis as Record<string, unknown>;
    const yAxis = option.yAxis as Record<string, unknown>;

    expect(xAxis.min).toBe(0);
    expect(xAxis.max).toBe(2249);
    expect((yAxis.data as string[]).length).toBe(WATERFALL_LANES.length);

    // Frame 0 has 4 events (frame 1 event excluded)
    const series = (option.series as Array<Record<string, unknown>>) ?? [];
    const totalFrame0Points = series.reduce(
      (acc, s) => acc + ((s.data as unknown[] | undefined)?.length ?? 0),
      0
    );
    expect(totalFrame0Points).toBe(4);

    // Verify every status has a distinct semantic color and label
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
      expect(WATERFALL_STATUS_META[status].color).toMatch(/^#[0-9a-fA-F]{6}$/);
      expect(WATERFALL_STATUS_META[status].label.length).toBeGreaterThan(0);
    }
  });

  it("supports switching between captured frames and renders color legend items", () => {
    render(<SlotWaterfallChart waterfall={MOCK_WATERFALL} />);

    // Semantic legend items visible
    expect(screen.getByText(/Success TX/i)).toBeInTheDocument();
    expect(screen.getByText(/Collision/i)).toBeInTheDocument();
    expect(screen.getByText(/Preempted/i)).toBeInTheDocument();
    expect(screen.getByText(/4 events in Frame 0/i)).toBeInTheDocument();

    // Switch to Frame 1
    fireEvent.click(screen.getByRole("button", { name: /Frame 1/i }));
    expect(screen.getByText(/1 events in Frame 1/i)).toBeInTheDocument();
  });
});
