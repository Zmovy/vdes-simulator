import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { YamlModal } from "./YamlModal";
import type { ScenarioConfig, ScenarioValidationResult } from "../api/types";

const SAMPLE_SCENARIO: ScenarioConfig = {
  id: "custom_port",
  name: "Custom Port Test",
  description: "Validated custom scenario",
  mode: "coupled",
  standalone_subsystem: null,
  duration_frames: 2,
  seed: 99,
  topology: {
    num_vessels: 80,
    center_lat_deg: 0,
    center_lon_deg: 0,
    area_radius_nm: 15,
    min_distance_nm: 0,
    max_distance_nm: 15,
    class_a_ratio: 0.6,
    class_b_so_ratio: 0.25,
    class_b_cs_ratio: 0.15,
    speed_min_knots: 4,
    speed_max_knots: 18,
    anchored_ratio: 0.1,
    turning_ratio: 0.15,
    shore_stations: [],
    leo_satellites: [],
  },
  phy: {
    per_model: "sigmoid",
    propagation_model: "maritime_two_ray",
    ship_noise_mode: "ship_emi",
    shadowing_std_db: 0,
    colocated_half_duplex: true,
    enforce_tbb_spectrum_sharing: true,
  },
  ais: {
    enabled: true,
    enable_msg27: true,
    enable_static_msg5: false,
    skip_init_listen: true,
    reporting_interval_ref_s: 10,
  },
  asm: {
    enabled: true,
    skip_init_listen: true,
    use_fec: true,
    default_link_id: 7,
    tx_power_w: 12.5,
  },
  vde_ter: {
    enabled: true,
    bandwidth_khz: 100,
    initial_link_id: null,
    duplex: true,
    enable_idle_lc_borrowing: true,
    max_lcs_per_vessel: 1,
    acm_policy: "threshold_hysteresis",
    scheduler: "fifo",
    rac_backoff_policy: "standard_fixed_si",
    ais_conflict_avoidance: true,
  },
  vde_sat: {
    enabled: false,
    pair_id: "A",
    half_duplex: true,
    enable_variable_short_messages: false,
    additional_rac_link_ids: [21, 22, 23, 24],
    rac_15min_access_limit: 3,
    enforce_pfd_mask: true,
    acm_policy: "sat_threshold_hysteresis",
    scheduler: "fifo",
    rac_backoff_policy: "sat_load_adaptive_mac_si",
    ul_link_id_ref: 24,
    dl_long_link_id_ref: 27,
    dl_short_link_id_ref: 34,
  },
  traffic: {
    generator: "poisson",
    ais_ratdma_rate_per_vessel_per_min: 0,
    asm_short_rate_per_vessel_per_min: 0.8,
    asm_payload_bits: 512,
    asm_addressed_ratio: 0.5,
    vde_ter_short_rate_per_vessel_per_min: 1.5,
    vde_ter_short_payload_bytes: 100,
    vde_ter_short_ack_ratio: 0.7,
    vde_ter_long_rate_per_vessel_per_min: 0.15,
    vde_ter_long_payload_bytes: 3072,
    vde_ter_s2s_ratio: 0.25,
    vde_sat_ul_short_rate_per_vessel_per_min: 0.4,
    vde_sat_ul_short_payload_bytes: 5,
    vde_sat_ul_short_ack_ratio: 0.5,
    vde_sat_ul_long_rate_per_vessel_per_min: 0.05,
    vde_sat_ul_long_payload_bytes: 2048,
    vde_sat_dl_long_rate_per_min: 0.5,
    vde_sat_dl_long_payload_bytes: 8192,
    storm_start_slot: 200,
    storm_end_slot: 950,
    storm_msgs_per_vessel: 2,
  },
  sla: {
    min_pdr: 0.95,
    max_avg_latency_s: 5,
    max_p95_latency_s: 10,
    max_ais_channel_load: 0.5,
  },
  capture_waterfall_frames: 1,
};

describe("YamlModal", () => {
  it("displays validation errors for invalid YAML/JSON and keeps Apply disabled", async () => {
    const onValidate = vi.fn(
      async (): Promise<ScenarioValidationResult> => ({
        valid: false,
        errors: ["topology.num_vessels: Input should be greater than or equal to 1"],
        normalized: null,
      })
    );
    const onApply = vi.fn();

    render(
      <YamlModal
        open={true}
        initialText={"id: broken\ntopology:\n  num_vessels: 0"}
        onClose={vi.fn()}
        onValidate={onValidate}
        onApply={onApply}
      />
    );

    const textarea = screen.getByLabelText(/Scenario YAML \/ JSON/i);
    fireEvent.change(textarea, {
      target: { value: "id: broken\ntopology:\n  num_vessels: 0" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Validate/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/topology\.num_vessels: Input should be greater than or equal to 1/i)
      ).toBeInTheDocument();
    });

    const applyBtn = screen.getByRole("button", { name: /Apply Scenario/i });
    expect(applyBtn).toBeDisabled();
    expect(onApply).not.toHaveBeenCalled();
  });

  it("validates legal YAML/JSON and applies normalized ScenarioConfig", async () => {
    const onValidate = vi.fn(
      async (): Promise<ScenarioValidationResult> => ({
        valid: true,
        errors: [],
        normalized: SAMPLE_SCENARIO,
      })
    );
    const onApply = vi.fn();
    const onClose = vi.fn();

    render(
      <YamlModal
        open={true}
        initialText={JSON.stringify(SAMPLE_SCENARIO, null, 2)}
        onClose={onClose}
        onValidate={onValidate}
        onApply={onApply}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /Validate/i }));

    await waitFor(() => {
      expect(screen.getByText(/Schema Valid/i)).toBeInTheDocument();
    });

    const applyBtn = screen.getByRole("button", { name: /Apply Scenario/i });
    expect(applyBtn).toBeEnabled();
    fireEvent.click(applyBtn);

    expect(onApply).toHaveBeenCalledWith(SAMPLE_SCENARIO);
    expect(onClose).toHaveBeenCalled();
  });
});
