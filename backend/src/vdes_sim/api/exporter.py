"""CSV, JSON, and Markdown engineering report exporters for completed jobs (DESIGN.md § 6)."""

from __future__ import annotations

import csv
import io
import json

from vdes_sim import NORMATIVE_STANDARDS, __version__
from vdes_sim.api.jobs import JobRecord
from vdes_sim.coupling.simulator import SimulationResult
from vdes_sim.sweep.runner import SweepResult


def export_job_json(job: JobRecord) -> str:
    """Serialize full job metadata and result to formatted JSON."""
    return json.dumps(job.to_response_dict(), indent=2, ensure_ascii=False)


def export_job_csv(job: JobRecord) -> str:
    """Export per-subsystem summary (single run) or sweep curve (sweep run) as CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    if isinstance(job.result, SimulationResult):
        res = job.result
        writer.writerow(
            [
                "subsystem",
                "tx_bursts",
                "rx_attempts",
                "rx_decoded",
                "rx_collisions",
                "rx_captured",
                "pdr",
                "throughput_kbps",
                "channel_load",
                "latency_avg_s",
                "latency_p95_s",
                "preempted_count",
                "self_interference_blocked_count",
            ]
        )
        for name, m in res.subsystems.items():
            writer.writerow(
                [
                    name,
                    m.tx_bursts,
                    m.rx_attempts,
                    m.rx_decoded,
                    m.rx_collisions,
                    m.rx_captured,
                    f"{m.pdr:.4f}",
                    f"{m.throughput_kbps:.4f}",
                    f"{m.channel_load:.4f}",
                    f"{m.latency_avg_s:.4f}",
                    f"{m.latency_p95_s:.4f}",
                    m.preempted_count,
                    m.self_interference_blocked_count,
                ]
            )
    elif isinstance(job.result, SweepResult):
        sw = job.result
        writer.writerow(
            [
                "parameter_path",
                "parameter_value",
                "throughput_kbps_mean",
                "throughput_kbps_ci_low",
                "throughput_kbps_ci_high",
                "pdr_mean",
                "pdr_ci_low",
                "pdr_ci_high",
                "latency_avg_s_mean",
                "latency_p95_s_mean",
                "ais_channel_load_mean",
                "efficiency_ratio",
                "sla_passed",
                "failed_constraints",
            ]
        )
        for pt in sw.points:
            writer.writerow(
                [
                    sw.parameter_path,
                    pt.parameter_value,
                    f"{pt.throughput_kbps.mean:.4f}",
                    f"{pt.throughput_kbps.ci_low:.4f}",
                    f"{pt.throughput_kbps.ci_high:.4f}",
                    f"{pt.pdr.mean:.4f}",
                    f"{pt.pdr.ci_low:.4f}",
                    f"{pt.pdr.ci_high:.4f}",
                    f"{pt.latency_avg_s.mean:.4f}",
                    f"{pt.latency_p95_s.mean:.4f}",
                    f"{pt.ais_channel_load.mean:.4f}",
                    f"{pt.efficiency_ratio:.4f}",
                    str(pt.sla_passed),
                    ";".join(pt.failed_constraints),
                ]
            )
    else:
        writer.writerow(["job_id", "status", "error"])
        writer.writerow([job.job_id, job.status.value, job.error or ""])

    return buf.getvalue()


def export_job_markdown(job: JobRecord) -> str:
    """Generate a structured Markdown engineering analysis report for the job."""
    lines: list[str] = [
        f"# VDES & AIS Capacity Simulation Report — `{job.job_id}`",
        "",
        f"- **Platform Version**: `{__version__}`",
        f"- **Normative Baselines**: {', '.join(NORMATIVE_STANDARDS)}",
        f"- **Job Kind**: `{job.kind.value}` | **Status**: `{job.status.value}`",
        "",
    ]

    if isinstance(job.result, SimulationResult):
        res = job.result
        attr = res.efficiency_attribution
        lines.extend(
            [
                f"## 1. Scenario Overview (`{res.scenario_id}`)",
                "",
                f"- **Scenario Name**: {res.scenario_name}",
                f"- **Mode**: `{res.mode.value}` | **Vessels**: {res.num_vessels} | **Duration**: {res.duration_frames} min ({res.total_slots} slots) | **Seed**: {res.seed}",
                "",
                "## 2. Overall Performance & Coexistence Summary",
                "",
                "| Metric | Value |",
                "| :--- | :---: |",
                f"| Aggregate PDR | {res.overall.pdr * 100.0:.2f}% |",
                f"| Aggregate Goodput | {res.overall.throughput_kbps:.3f} kbps |",
                f"| Theoretical Upper Bound | {attr.theoretical_upper_bound_kbps:.3f} kbps |",
                f"| Protocol Efficiency Ratio | {attr.efficiency_ratio * 100.0:.2f}% |",
                f"| Mean / P95 Latency | {res.overall.latency_avg_s:.3f} s / {res.overall.latency_p95_s:.3f} s |",
                f"| AIS Mean Channel Load | {res.overall.ais_channel_load * 100.0:.2f}% |",
                f"| Cross-System Preemptions | {res.overall.preempted_count} |",
                f"| Half-Duplex Self-Interference RX Blocks | {res.overall.self_interference_blocked_count} |",
                "",
                "## 3. Subsystem Breakdown",
                "",
                "| Subsystem | TX Bursts | RX Decoded / Attempts | PDR | Goodput (kbps) | Channel Load | Preempted |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for sub_name, m in res.subsystems.items():
            lines.append(
                f"| `{sub_name}` | {m.tx_bursts} | {m.rx_decoded} / {m.rx_attempts} | "
                f"{m.pdr * 100.0:.2f}% | {m.throughput_kbps:.3f} | "
                f"{m.channel_load * 100.0:.2f}% | {m.preempted_count} |"
            )

        if "ais" in res.subsystems:
            ais_m = res.subsystems["ais"]
            d = res.diagnostics
            scope_desc = (
                "Satellite Single Receiver (AIS 1/2)"
                if d.ais_goodput_scope == "satellite_single_receiver"
                else "Terrestrial Single VHF Cell (AIS 1/2)"
            )
            lines.extend(
                [
                    "",
                    f"- **AIS Goodput Scope**: {scope_desc} (aligned with `12.6 kbps` dual-channel single-collision-domain ceiling)",
                    f"- **AIS Wide-Area Spatial Aggregate Goodput**: {d.ais_spatial_aggregate_goodput_kbps:.3f} kbps (equivalent spatial reuse factor: {d.ais_spatial_reuse_factor:.2f}x)",
                    f"- **AIS-LR CH 75/76 (Msg 27, separate from AIS 1/2)**: {d.ais_msg27_rx_decoded} decoded / {d.ais_msg27_tx_count} TX ({d.ais_msg27_goodput_kbps:.3f} kbps) [CH75: {d.ais_msg27_ch75_decoded}/{d.ais_msg27_ch75_tx_count}, CH76: {d.ais_msg27_ch76_decoded}/{d.ais_msg27_ch76_tx_count}]",
                ]
            )

        if "asm" in res.subsystems and res.diagnostics.asm_sat_link4_tx_count > 0:
            d = res.diagnostics
            lines.append(
                f"- **ASM Satellite Uplink (Link ID 4, 8 ms guard)**: {d.asm_sat_link4_rx_decoded} decoded / {d.asm_sat_link4_tx_count} TX (scope: `{d.asm_goodput_scope}`)"
            )

        if "vde_sat" in res.subsystems:
            d = res.diagnostics
            lines.append(
                f"- **VDE-SAT Link IDs**: UL `{d.vde_sat_ul_link_id_counts}` | DL `{d.vde_sat_dl_link_id_counts}` | PFD Clamped: {d.vde_sat_pfd_clamped_tx} | UL/DL Sessions Completed: {d.vde_sat_ul_sessions_completed}/{d.vde_sat_dl_sessions_completed}"
            )

        lines.extend(
            [
                "",
                "## 4. Efficiency Loss Attribution (SPEC.md § 5.3)",
                "",
                "| Attribution Component | Equivalent Rate (kbps) |",
                "| :--- | :---: |",
                f"| Measured Goodput | {attr.measured_throughput_kbps:.3f} |",
                f"| Signaling & Header Overhead | {attr.signaling_overhead_kbps:.3f} |",
                f"| Random Access Collisions & Backoff | {attr.collision_and_backoff_loss_kbps:.3f} |",
                f"| PHY Errors & ARQ Retransmissions | {attr.phy_error_and_arq_loss_kbps:.3f} |",
                f"| Quiet Time & Cross-System Preemption | {attr.quiet_and_preemption_loss_kbps:.3f} |",
                f"| Unoffered / Underload Capacity Gap | {attr.idle_or_underload_gap_kbps:.3f} |",
            ]
        )

    elif isinstance(job.result, SweepResult):
        sw = job.result
        knee = sw.sla_knee
        lines.extend(
            [
                f"## 1. Monte Carlo Sweep Summary (`{sw.scenario_id}`)",
                "",
                f"- **Scenario Name**: {sw.scenario_name}",
                f"- **Sweep Parameter**: `{sw.parameter_path}`",
                f"- **Seeds**: `{sw.seeds}` ({sw.total_runs} total runs)",
                "",
                "## 2. SLA Capacity Knee Analysis (SPEC.md § 5.3)",
                "",
                f"- **SLA Thresholds**: PDR >= {sw.sla.min_pdr * 100:.1f}%, Avg Latency <= {sw.sla.max_avg_latency_s} s, P95 Latency <= {sw.sla.max_p95_latency_s} s, AIS Load <= {sw.sla.max_ais_channel_load * 100:.1f}%",
                f"- **Empirical Capacity Knee**: `{knee.capacity_knee_value}` (interpolated={knee.interpolated})",
                f"- **Bottleneck Metric**: `{knee.bottleneck_metric}`",
                f"- **Efficiency Ratio at Knee**: `{knee.efficiency_ratio_at_knee}`",
                "",
                "## 3. Sweep Points (Mean & 95% CI)",
                "",
                "| Value | Goodput (kbps) | PDR | Avg / P95 Latency (s) | AIS Load | SLA Passed |",
                "| :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for pt in sw.points:
            lines.append(
                f"| `{pt.parameter_value}` | "
                f"{pt.throughput_kbps.mean:.3f} [{pt.throughput_kbps.ci_low:.3f}, {pt.throughput_kbps.ci_high:.3f}] | "
                f"{pt.pdr.mean * 100:.2f}% | "
                f"{pt.latency_avg_s.mean:.2f} / {pt.latency_p95_s.mean:.2f} | "
                f"{pt.ais_channel_load.mean * 100:.2f}% | "
                f"{'PASS' if pt.sla_passed else 'FAIL (' + ', '.join(pt.failed_constraints) + ')'} |"
            )
    else:
        lines.append(f"No result payload available yet (status: `{job.status.value}`).")

    return "\n".join(lines) + "\n"
