import type { AnalyticalBoundsSummary, SlaConfig } from "../api/types";

export interface SlaConfigPanelProps {
  sla: SlaConfig;
  bounds: AnalyticalBoundsSummary | null;
  onChange: (next: SlaConfig) => void;
}

export function SlaConfigPanel({ sla, bounds, onChange }: SlaConfigPanelProps) {
  const inputCls =
    "w-full rounded bg-slate-950 border border-slate-700 px-2 py-1 text-xs font-mono text-slate-100 focus:border-sky-500 focus:outline-none";

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2.5">
        <label className="block">
          <span className="text-[11px] text-slate-400">Min PDR (0–1)</span>
          <input
            aria-label="SLA Min PDR"
            type="number"
            step="0.01"
            min="0"
            max="1"
            value={sla.min_pdr}
            onChange={(e) =>
              onChange({ ...sla, min_pdr: Math.max(0, Math.min(1, Number(e.target.value) || 0)) })
            }
            className={inputCls}
          />
        </label>
        <label className="block">
          <span className="text-[11px] text-slate-400">Max AIS Load (0–1)</span>
          <input
            aria-label="SLA Max AIS Load"
            type="number"
            step="0.05"
            min="0"
            max="1"
            value={sla.max_ais_channel_load}
            onChange={(e) =>
              onChange({
                ...sla,
                max_ais_channel_load: Math.max(0, Math.min(1, Number(e.target.value) || 0)),
              })
            }
            className={inputCls}
          />
        </label>
        <label className="block">
          <span className="text-[11px] text-slate-400">Max Avg Latency (s)</span>
          <input
            aria-label="SLA Max Avg Latency"
            type="number"
            step="0.5"
            min="0.1"
            value={sla.max_avg_latency_s}
            onChange={(e) =>
              onChange({ ...sla, max_avg_latency_s: Math.max(0.1, Number(e.target.value) || 0.1) })
            }
            className={inputCls}
          />
        </label>
        <label className="block">
          <span className="text-[11px] text-slate-400">Max P95 Latency (s)</span>
          <input
            aria-label="SLA Max P95 Latency"
            type="number"
            step="0.5"
            min="0.1"
            value={sla.max_p95_latency_s}
            onChange={(e) =>
              onChange({ ...sla, max_p95_latency_s: Math.max(0.1, Number(e.target.value) || 0.1) })
            }
            className={inputCls}
          />
        </label>
      </div>

      {bounds && (
        <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1.5">
          <div className="text-[10px] font-mono uppercase tracking-wider text-sky-400">
            Live ITU Analytical Ceilings
          </div>
          <div className="grid grid-cols-2 gap-1.5 text-[11px] font-mono">
            <div className="rounded bg-slate-900/90 px-2 py-1 border border-slate-800/80">
              <div className="text-slate-400">AIS (2ch)</div>
              <div className="text-slate-100">
                {bounds.ais.ideal_throughput_kbps.toFixed(1)} kbps · {bounds.ais.sla_max_vessels} vsl
              </div>
            </div>
            <div className="rounded bg-slate-900/90 px-2 py-1 border border-slate-800/80">
              <div className="text-slate-400">ASM (LID {bounds.asm.link_id})</div>
              <div className="text-slate-100">
                {bounds.asm.ideal_throughput_kbps.toFixed(1)} kbps
              </div>
            </div>
            <div className="rounded bg-slate-900/90 px-2 py-1 border border-slate-800/80">
              <div className="text-slate-400">VDE-TER (LID {bounds.vde_ter.link_id})</div>
              <div className="text-emerald-300">
                {bounds.vde_ter.total_throughput_kbps.toFixed(1)} kbps
              </div>
            </div>
            <div className="rounded bg-slate-900/90 px-2 py-1 border border-slate-800/80">
              <div className="text-slate-400">VDE-SAT (UL/DL)</div>
              <div className="text-cyan-300">
                {bounds.vde_sat.uplink_throughput_kbps.toFixed(1)} /{" "}
                {bounds.vde_sat.downlink_throughput_kbps.toFixed(1)}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
