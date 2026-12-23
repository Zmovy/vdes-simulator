import type { AnalyticalBoundsSummary, SlaConfig } from "../api/types";

export interface SlaConfigPanelProps {
  sla: SlaConfig;
  bounds: AnalyticalBoundsSummary | null;
  onChange: (next: SlaConfig) => void;
}

export function SlaConfigPanel({ sla, bounds, onChange }: SlaConfigPanelProps) {
  const inputCls =
    "mt-1 w-full rounded-md bg-white dark:bg-canvas-dark border border-slate-300 dark:border-slate-700 px-2.5 py-1 text-xs font-mono tabular-nums text-slate-900 dark:text-slate-100 focus:border-blue-500 focus:ring-1 focus:ring-blue-500/20 focus:outline-none";

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2.5">
        <label className="block">
          <span className="text-[11px] text-slate-600 dark:text-slate-400">
            最低投递率 PDR（0–1）
          </span>
          <input
            aria-label="最低投递率 PDR"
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
          <span className="text-[11px] text-slate-600 dark:text-slate-400">
            AIS 负载红线（0–1）
          </span>
          <input
            aria-label="AIS 负载红线"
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
          <span className="text-[11px] text-slate-600 dark:text-slate-400">
            最大平均时延（s）
          </span>
          <input
            aria-label="最大平均时延"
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
          <span className="text-[11px] text-slate-600 dark:text-slate-400">
            最大 P95 时延（s）
          </span>
          <input
            aria-label="最大 P95 时延"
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
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-canvas-dark/70 p-2.5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-slate-700 dark:text-slate-300">
              实时 ITU 理论解析上限参考
            </span>
            <span className="text-[10px] text-slate-500 dark:text-slate-400">随配置联动</span>
          </div>
          <div className="grid grid-cols-2 gap-1.5 text-[11px] tabular-nums">
            <div className="rounded-md bg-white dark:bg-surface-dark px-2 py-1.5 border border-slate-200/80 dark:border-slate-800">
              <div className="text-[10px] text-slate-500 dark:text-slate-400">AIS（双信道）</div>
              <div className="font-mono font-medium text-slate-800 dark:text-slate-100 mt-0.5">
                {bounds.ais.ideal_throughput_kbps.toFixed(1)} kbps · {bounds.ais.sla_max_vessels} 艘
              </div>
            </div>
            <div className="rounded-md bg-white dark:bg-surface-dark px-2 py-1.5 border border-slate-200/80 dark:border-slate-800">
              <div className="text-[10px] text-slate-500 dark:text-slate-400">
                ASM（Link ID {bounds.asm.link_id}）
              </div>
              <div className="font-mono font-medium text-slate-800 dark:text-slate-100 mt-0.5">
                {bounds.asm.ideal_throughput_kbps.toFixed(1)} kbps
              </div>
            </div>
            <div className="rounded-md bg-white dark:bg-surface-dark px-2 py-1.5 border border-slate-200/80 dark:border-slate-800">
              <div className="text-[10px] text-slate-500 dark:text-slate-400">
                VDE-TER（Link ID {bounds.vde_ter.link_id}）
              </div>
              <div className="font-mono font-medium text-teal-700 dark:text-teal-300 mt-0.5">
                {bounds.vde_ter.total_throughput_kbps.toFixed(1)} kbps
              </div>
            </div>
            <div className="rounded-md bg-white dark:bg-surface-dark px-2 py-1.5 border border-slate-200/80 dark:border-slate-800">
              <div className="text-[10px] text-slate-500 dark:text-slate-400">
                VDE-SAT（上 / 下行）
              </div>
              <div className="font-mono font-medium text-blue-700 dark:text-blue-300 mt-0.5">
                {bounds.vde_sat.uplink_throughput_kbps.toFixed(1)} /{" "}
                {bounds.vde_sat.downlink_throughput_kbps.toFixed(1)} kbps
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
