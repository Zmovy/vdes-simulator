import type { JobStatus, SubsystemType } from "../api/types";

export type ThemeMode = "light" | "dark";

export const SUBSYSTEM_LABELS: Record<SubsystemType | string, string> = {
  ais: "AIS",
  asm: "ASM",
  vde_ter: "VDE-TER",
  vde_sat: "VDE-SAT",
};

export const SUBSYSTEM_FULL_LABELS: Record<SubsystemType, string> = {
  ais: "AIS 自动识别系统（ITU-R M.1371-6）",
  asm: "ASM 应用特定消息（M.2092-2 附录 3）",
  vde_ter: "VDE-TER 地面数据交换（M.2092-2 附录 4）",
  vde_sat: "VDE-SAT 卫星数据交换（M.2092-2 附录 5）",
};

export const SUBSYSTEM_SHORT_DESCRIPTIONS: Record<string, string> = {
  ais: "船位安全广播（P1）",
  asm: "短消息增强（P2）",
  vde_ter: "近岸高速数据（P3）",
  vde_sat: "低轨卫星通信（P4）",
};

export const JOB_STATUS_LABELS: Record<JobStatus | "idle", string> = {
  idle: "就绪",
  queued: "排队中",
  running: "运行中",
  completed: "已完成",
  cancelled: "已取消",
  failed: "执行失败",
};

export const BOTTLENECK_METRIC_LABELS: Record<string, string> = {
  pdr: "分组投递率 (PDR)",
  ais_channel_load: "AIS 信道负载",
  latency_p95_s: "P95 端到端时延",
  latency_avg_s: "平均端到端时延",
  throughput_kbps: "有效吞吐量",
};

export function formatBottleneckMetric(metric: string | null | undefined): string {
  if (!metric) return "全部满足 SLA";
  return BOTTLENECK_METRIC_LABELS[metric] ?? metric;
}

export const SWEEP_PARAMETER_LABELS: Record<string, string> = {
  "topology.num_vessels": "船只总数（艘）",
  "topology.max_distance_nm": "最大离岸距离（NM）",
  "traffic.vde_ter_short_rate_per_vessel_per_min": "VDE-TER 短消息到达率（条/船·分）",
  "traffic.asm_short_rate_per_vessel_per_min": "ASM 短消息到达率（条/船·分）",
  "traffic.vde_sat_ul_short_rate_per_vessel_per_min": "VDE-SAT 上行短消息率（条/船·分）",
  "traffic.storm_msgs_per_vessel": "突发风暴单船消息数（条/船）",
};

export function formatSweepParameter(path: string): string {
  return SWEEP_PARAMETER_LABELS[path] ?? path;
}

export const PLUGIN_LABELS: Record<string, string> = {
  // Schedulers
  fifo: "先来先服务 (FIFO)",
  sjf: "最短作业优先 (SJF)",
  priority_weighted: "优先级加权调度",
  // ACM
  threshold_hysteresis: "门限迟滞自适应 (ACM)",
  fixed_link_id: "固定 Link ID 模式",
  sat_threshold_hysteresis: "星地门限迟滞自适应",
  // RAC Backoff
  standard_fixed_si: "标准固定选择间隔 (SI)",
  load_adaptive_mac_si: "负载自适应动态扩窗",
  sat_load_adaptive_mac_si: "星地负载自适应动态扩窗",
  sat_fixed_si: "星地固定选择间隔",
  // Propagation
  maritime_two_ray: "海上两径传播模型",
  free_space_leo: "低轨卫星自由空间模型",
  log_normal_shadowing: "对数正态阴影衰落",
  // Traffic
  poisson: "泊松随机到达",
  periodic: "固定周期到达",
  burst_storm: "突发高并发风暴",
};

export function formatPluginName(name: string): string {
  return PLUGIN_LABELS[name] ?? name;
}

export const CHANNEL_PAIR_LABELS: Record<string, string> = {
  A: "频道对 A（卫星专用）",
  B: "频道对 B（卫星专用）",
  C: "频道对 C（岸星共享）",
  D: "频道对 D（岸星共享）",
  E: "频道对 E（岸星共享）",
  F: "频道对 F（岸星共享）",
};
