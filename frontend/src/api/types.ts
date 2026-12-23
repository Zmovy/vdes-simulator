/**
 * TypeScript strict API contract definitions mirroring backend Pydantic v2 schemas.
 * Standards: ITU-R M.2092-2 (02/2026) & ITU-R M.1371-6 (02/2026).
 */

export type SimulationMode = "standalone" | "coupled";
export type ScenarioSource = "builtin" | "custom";
export type SubsystemType = "ais" | "asm" | "vde_ter" | "vde_sat";
export type PerModelType = "step" | "sigmoid";
export type ShipNoiseMode = "ship_emi" | "clean";
export type VdeTerBandwidthKhz = 25 | 50 | 100;
export type ChannelPairId = "A" | "B" | "C" | "D" | "E" | "F";
export type TrafficGeneratorKind = "poisson" | "periodic" | "burst_storm";
export type ExportFormat = "csv" | "json" | "markdown";
export type JobStatus = "queued" | "running" | "completed" | "cancelled" | "failed";
export type JobKind = "simulation" | "sweep";
export type WorkbenchTab = "capacity" | "waterfall" | "diagnostics" | "report";

export type WaterfallEventStatus =
  | "success"
  | "collision"
  | "retransmit"
  | "signaling"
  | "quiet"
  | "preempted"
  | "self_interference";

export interface HealthResponse {
  status: string;
  version: string;
  standards: string[];
}

export interface ShoreStationSpec {
  node_id: number;
  mmsi: number;
  name: string;
  lat_deg: number;
  lon_deg: number;
  antenna_height_m: number;
  coverage_radius_nm: number;
  tx_power_w: number;
}

export interface LeoSatelliteSpec {
  node_id: number;
  sat_id: number;
  subsatellite_lat_deg: number;
  subsatellite_lon_deg: number;
  altitude_km: number;
  inclination_deg: number;
  ground_track_bearing_deg: number;
  orbital_speed_kms: number;
  half_duplex: boolean;
  tx_power_dbw: number;
  min_elevation_deg: number;
}

export interface TopologyConfig {
  num_vessels: number;
  center_lat_deg: number;
  center_lon_deg: number;
  area_radius_nm: number;
  min_distance_nm: number;
  max_distance_nm: number | null;
  class_a_ratio: number;
  class_b_so_ratio: number;
  class_b_cs_ratio: number;
  speed_min_knots: number;
  speed_max_knots: number;
  anchored_ratio: number;
  turning_ratio: number;
  shore_stations: ShoreStationSpec[];
  leo_satellites: LeoSatelliteSpec[];
}

export interface PhyConfig {
  per_model: PerModelType;
  propagation_model: string;
  ship_noise_mode: ShipNoiseMode;
  shadowing_std_db: number;
  sat_external_i0_dbw_hz?: number | null;
  colocated_half_duplex: boolean;
  enforce_tbb_spectrum_sharing: boolean;
}

export interface AisConfig {
  enabled: boolean;
  enable_msg27: boolean;
  enable_static_msg5: boolean;
  skip_init_listen: boolean;
  reporting_interval_ref_s: number;
}

export interface AsmConfig {
  enabled: boolean;
  skip_init_listen: boolean;
  use_fec: boolean;
  default_link_id: number;
  tx_power_w: number;
  enable_satellite_uplink?: boolean;
  satellite_uplink_ratio?: number;
}

export interface VdeTerConfig {
  enabled: boolean;
  bandwidth_khz: VdeTerBandwidthKhz;
  initial_link_id: number | null;
  duplex: boolean;
  enable_idle_lc_borrowing: boolean;
  max_lcs_per_vessel: number;
  acm_policy: string;
  scheduler: string;
  rac_backoff_policy: string;
  ais_conflict_avoidance: boolean;
}

export interface VdeSatConfig {
  enabled: boolean;
  pair_id: ChannelPairId;
  half_duplex: boolean;
  enable_variable_short_messages: boolean;
  additional_rac_link_ids: number[];
  rac_15min_access_limit: number;
  enforce_pfd_mask: boolean;
  acm_policy: string;
  scheduler: string;
  rac_backoff_policy: string;
  ul_link_id_ref: number;
  dl_long_link_id_ref: number;
  dl_short_link_id_ref: number | null;
}

export interface TrafficConfig {
  generator: TrafficGeneratorKind;
  ais_ratdma_rate_per_vessel_per_min: number;
  asm_short_rate_per_vessel_per_min: number;
  asm_payload_bits: number;
  asm_addressed_ratio: number;
  vde_ter_short_rate_per_vessel_per_min: number;
  vde_ter_short_payload_bytes: number;
  vde_ter_short_ack_ratio: number;
  vde_ter_long_rate_per_vessel_per_min: number;
  vde_ter_long_payload_bytes: number;
  vde_ter_s2s_ratio: number;
  vde_sat_ul_short_rate_per_vessel_per_min: number;
  vde_sat_ul_short_payload_bytes: number;
  vde_sat_ul_short_payload_tiers?: number[];
  vde_sat_ul_short_ack_ratio: number;
  vde_sat_ul_long_rate_per_vessel_per_min: number;
  vde_sat_ul_long_payload_bytes: number;
  vde_sat_dl_long_rate_per_min: number;
  vde_sat_dl_long_payload_bytes: number;
  storm_start_slot: number;
  storm_end_slot: number;
  storm_msgs_per_vessel: number;
}

export interface SlaConfig {
  min_pdr: number;
  max_avg_latency_s: number;
  max_p95_latency_s: number;
  max_ais_channel_load: number;
}

export interface ScenarioConfig {
  id: string;
  name: string;
  description: string;
  mode: SimulationMode;
  standalone_subsystem: SubsystemType | null;
  duration_frames: number;
  seed: number;
  topology: TopologyConfig;
  phy: PhyConfig;
  ais: AisConfig;
  asm: AsmConfig;
  vde_ter: VdeTerConfig;
  vde_sat: VdeSatConfig;
  traffic: TrafficConfig;
  sla: SlaConfig;
  capture_waterfall_frames: number | null;
}

export interface ScenarioSummary {
  id: string;
  name: string;
  description: string;
  mode: SimulationMode;
  num_vessels: number;
  duration_frames: number;
  active_subsystems: SubsystemType[];
  source?: ScenarioSource;
  updated_at?: number | null;
}

export interface PluginCatalog {
  scheduler: string[];
  acm: string[];
  rac_backoff: string[];
  propagation: string[];
  traffic: string[];
  [category: string]: string[];
}

export interface ScenarioListResponse {
  scenarios: ScenarioSummary[];
  plugins: PluginCatalog;
}

export interface ScenarioValidationResult {
  valid: boolean;
  errors: string[];
  normalized: ScenarioConfig | null;
}

export interface AisBounds {
  num_channels: number;
  total_slots_per_min: number;
  reporting_interval_s: number;
  ideal_throughput_kbps: number;
  max_vessels_no_reuse: number;
  sla_load_fraction: number;
  sla_max_vessels: number;
  ratdma_aloha_slots_per_min: number;
  ratdma_per_vessel_slot_cap: number;
}

export interface AsmBounds {
  link_id: number;
  num_channels: number;
  burst_slots: number;
  app_payload_bits_per_burst: number;
  ideal_throughput_kbps: number;
  aloha_throughput_kbps: number;
  channel_load: number;
  quiet_time_multiplier: number;
  single_vessel_max_kbps: number;
}

export interface VdeTerBounds {
  link_id: number;
  duplex: boolean;
  enable_idle_lc_borrowing: boolean;
  dc_slots_per_min: number;
  net_payload_bytes_per_slot: number;
  unidirectional_throughput_kbps: number;
  total_throughput_kbps: number;
  rac_slots_per_min: number;
  rac_aloha_msgs_per_min: number;
}

export interface VdeSatBounds {
  ul_link_id: number;
  dl_long_link_id: number;
  dl_short_link_id: number | null;
  rac_link_id: number;
  half_duplex: boolean;
  dc_slots_per_min: number;
  uplink_throughput_kbps: number;
  downlink_throughput_kbps: number;
  rac_slots_per_min: number;
  rac_opportunities_per_min: number;
  rac_aloha_msgs_per_min: number;
  rac_15min_per_vessel_limit: number;
}

export interface AnalyticalBoundsSummary {
  ais: AisBounds;
  asm: AsmBounds;
  vde_ter: VdeTerBounds;
  vde_sat: VdeSatBounds;
}

export interface SlotWaterfallEvent {
  frame: number;
  slot: number;
  lane: string;
  status: WaterfallEventStatus;
  subsystem: string;
  tx_node_id: number;
  mmsi: number;
  link_id: number | null;
  sinr_db: number | null;
  sinr_avg_db?: number | null;
  msg_type: string;
  num_slots: number;
  tx_count?: number;
  collision_count?: number;
  preempted_count?: number;
}

export interface WaterfallData {
  total_frames?: number;
  captured_frames: number[];
  frame_event_counts?: Record<string, number>;
  frame_raw_event_counts?: Record<string, number>;
  lanes: string[];
  events: SlotWaterfallEvent[];
}

export interface EfficiencyLossAttribution {
  theoretical_upper_bound_kbps: number;
  measured_throughput_kbps: number;
  efficiency_ratio: number;
  signaling_overhead_kbps: number;
  collision_and_backoff_loss_kbps: number;
  phy_error_and_arq_loss_kbps: number;
  quiet_and_preemption_loss_kbps: number;
  idle_or_underload_gap_kbps: number;
}

export interface LatencyCdfPoint {
  latency_s: number;
  cdf: number;
}

export interface SubsystemMetrics {
  subsystem: string;
  tx_bursts: number;
  rx_attempts: number;
  rx_decoded: number;
  rx_collisions: number;
  rx_captured: number;
  pdr: number;
  throughput_kbps: number;
  spatial_aggregate_goodput_kbps?: number | null;
  spatial_reuse_factor?: number | null;
  goodput_scope?: string | null;
  channel_load: number;
  latency_avg_s: number;
  latency_p50_s: number;
  latency_p95_s: number;
  latency_p99_s: number;
  preempted_count: number;
  self_interference_blocked_count: number;
}

export interface OverallMetrics {
  pdr: number;
  throughput_kbps: number;
  latency_avg_s: number;
  latency_p50_s: number;
  latency_p95_s: number;
  latency_p99_s: number;
  ais_channel_load: number;
  preempted_count: number;
  self_interference_blocked_count: number;
  total_tx_bursts: number;
  total_rx_collisions: number;
}

export interface SatElevationSample {
  time_s: number;
  elevation_deg: number;
  c_n0_i0_db_hz: number;
  pfd_margin_db: number;
  link_id: number;
}

export interface ProtocolDiagnostics {
  ais_load_ch1: number;
  ais_load_ch2: number;
  ais_goodput_scope?: string;
  ais_spatial_aggregate_goodput_kbps?: number;
  ais_spatial_reuse_factor?: number;
  ais_class_b_so_congested_frames: number;
  ais_intentional_reuse_count: number;
  ais_msg27_tx_count: number;
  ais_msg27_rx_decoded?: number;
  ais_msg27_goodput_kbps?: number;
  ais_msg27_ch75_tx_count?: number;
  ais_msg27_ch76_tx_count?: number;
  ais_msg27_ch75_decoded?: number;
  ais_msg27_ch76_decoded?: number;
  asm_load_ch1: number;
  asm_load_ch2: number;
  asm_quiet_time_triggers: number;
  asm_rate_limit_blocks: number;
  asm_sat_link4_tx_count?: number;
  asm_sat_link4_rx_decoded?: number;
  asm_goodput_scope?: string;
  vde_ter_acm_link_changes: number;
  vde_ter_borrowed_lc_rac_tx: number;
  vde_ter_short_92_pdr: number;
  vde_ter_long_sessions_completed: number;
  vde_ter_s2s_relayed: number;
  vde_ter_s2s_direct: number;
  vde_ter_link_id_counts: Record<string, number>;
  vde_sat_pfd_clamped_tx: number;
  vde_sat_rac_rate_limited: number;
  vde_sat_ul_var_short_tx: number;
  vde_sat_ul_sessions_completed: number;
  vde_sat_ul_sessions_failed?: number;
  vde_sat_dl_sessions_completed: number;
  vde_sat_acm_link_changes?: number;
  vde_sat_ul_link_id_counts?: Record<string, number>;
  vde_sat_dl_link_id_counts?: Record<string, number>;
  vde_sat_ul_msg_type_counts?: Record<string, number>;
  vde_sat_dl_msg_type_counts?: Record<string, number>;
  vde_sat_elevation_samples: SatElevationSample[];
}

export interface SimulationResult {
  scenario_id: string;
  scenario_name: string;
  mode: SimulationMode;
  seed: number;
  duration_frames: number;
  total_slots: number;
  num_vessels: number;
  overall: OverallMetrics;
  subsystems: Record<string, SubsystemMetrics>;
  theoretical_bounds: AnalyticalBoundsSummary;
  efficiency_attribution: EfficiencyLossAttribution;
  latency_cdf: LatencyCdfPoint[];
  waterfall: WaterfallData;
  diagnostics: ProtocolDiagnostics;
}

export interface ConfidenceInterval {
  mean: number;
  std: number;
  ci_low: number;
  ci_high: number;
  n: number;
}

export interface SweepPointMetrics {
  parameter_value: number | boolean | string;
  throughput_kbps: ConfidenceInterval;
  pdr: ConfidenceInterval;
  latency_avg_s: ConfidenceInterval;
  latency_p95_s: ConfidenceInterval;
  ais_channel_load: ConfidenceInterval;
  efficiency_ratio: number;
  preempted_count_mean: number;
  self_interference_blocked_mean: number;
  sla_passed: boolean;
  failed_constraints: string[];
}

export interface SlaKneeResult {
  capacity_knee_value: number | null;
  bottleneck_metric: string | null;
  max_passing_point: number | null;
  first_failing_point: number | null;
  interpolated: boolean;
  efficiency_ratio_at_knee: number | null;
}

export interface SweepResult {
  scenario_id: string;
  scenario_name: string;
  parameter_path: string;
  seeds: number[];
  total_runs: number;
  points: SweepPointMetrics[];
  sla: SlaConfig;
  sla_knee: SlaKneeResult;
  theoretical_bounds: AnalyticalBoundsSummary;
  representative_attribution: EfficiencyLossAttribution | null;
  representative_latency_cdf: LatencyCdfPoint[];
  representative_waterfall: WaterfallData | null;
}

export interface SweepRequest {
  base_scenario: ScenarioConfig;
  parameter_path: string;
  values: Array<number | boolean | string>;
  seeds: number[];
  max_workers?: number | null;
  sla?: SlaConfig | null;
  extra_overrides?: Record<string, unknown>;
}

export interface SubmitSimulationResponse {
  job_id: string;
  status: JobStatus;
}

export interface SubmitSweepResponse {
  job_id: string;
  status: JobStatus;
  total_runs: number;
}

export interface JobRecordResponse {
  job_id: string;
  kind: JobKind;
  status: JobStatus;
  progress: number;
  total_runs: number;
  completed_runs: number;
  created_at: number;
  completed_at: number | null;
  error: string | null;
  result: SimulationResult | SweepResult | null;
}

export interface WsJobEvent {
  type: "progress" | "point_done" | "completed" | "error" | "cancelled";
  job_id?: string;
  progress?: number;
  completed_runs?: number;
  total_runs?: number;
  status?: string;
  parameter_value?: number | boolean | string;
  point?: SweepPointMetrics;
  overall?: OverallMetrics;
  sla_knee?: SlaKneeResult;
  error?: string;
}

export interface SweepFormConfig {
  parameterPath: string;
  valuesInput: string;
  seedsInput: string;
}
