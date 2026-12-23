import type { ExportFormat, SimulationMode } from "../api/types";
import type { ActiveJobState } from "../stores/workbenchStore";
import { ExportBar } from "./ExportBar";

export interface HeaderBarProps {
  backendOnline: boolean;
  version: string | null;
  mode: SimulationMode;
  activeJob: ActiveJobState;
  onModeChange: (mode: SimulationMode) => void;
  onCancelJob: () => void;
  onExport: (format: ExportFormat) => void;
}

export function HeaderBar({
  backendOnline,
  version,
  mode,
  activeJob,
  onModeChange,
  onCancelJob,
  onExport,
}: HeaderBarProps) {
  const isRunning = activeJob.status === "queued" || activeJob.status === "running";
  const pct = Math.round(Math.max(0, Math.min(1, activeJob.progress)) * 100);
  const canExport = Boolean(activeJob.jobId && activeJob.status === "completed");

  return (
    <header className="border-b border-slate-800 bg-slate-950/95 px-5 py-3 flex flex-wrap items-center justify-between gap-4">
      <div className="flex items-center gap-3 min-w-0">
        <div className="h-8 w-8 rounded-lg bg-sky-500/15 border border-sky-500/40 flex items-center justify-center text-sky-400 font-mono text-xs font-bold shrink-0">
          RF
        </div>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="text-base font-semibold tracking-tight text-sky-400 truncate">
              VDES &amp; AIS Capacity Simulation Workbench
            </h1>
            <span
              className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-mono border ${
                backendOnline
                  ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-400"
                  : "bg-amber-500/10 border-amber-500/30 text-amber-400"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  backendOnline ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
              {backendOnline ? `API v${version ?? "0.1.0"}` : "API Offline"}
            </span>
          </div>
          <p className="text-[11px] text-slate-400 font-mono truncate">
            ITU-R M.2092-2 (02/2026) · ITU-R M.1371-6 (02/2026) · 2250-Slot UTC Timebase (26.67 ms)
          </p>
        </div>
      </div>

      <div className="flex items-center gap-4 flex-wrap">
        {/* Global Standalone vs Coupled Toggle */}
        <div
          className="inline-flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs"
          role="group"
          aria-label="Global execution mode"
        >
          <button
            type="button"
            onClick={() => onModeChange("coupled")}
            className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
              mode === "coupled"
                ? "bg-sky-500/20 text-sky-300 border border-sky-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Coupled Full-Stack
          </button>
          <button
            type="button"
            onClick={() => onModeChange("standalone")}
            className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
              mode === "standalone"
                ? "bg-indigo-500/20 text-indigo-300 border border-indigo-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Standalone
          </button>
        </div>

        {/* Live Job Progress */}
        {activeJob.status !== "idle" && (
          <div className="flex items-center gap-2.5 bg-slate-900 border border-slate-800 rounded-lg px-3 py-1.5 min-w-[210px]">
            <div className="flex-1">
              <div className="flex items-center justify-between text-[11px] font-mono">
                <span className="text-slate-300 uppercase">
                  {activeJob.kind === "sweep" ? "Sweep" : "Sim"} · {activeJob.status}
                </span>
                <span className="text-sky-400 font-semibold">{pct}%</span>
              </div>
              <div className="mt-1 h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                <div
                  className={`h-full transition-all duration-200 ${
                    activeJob.status === "failed"
                      ? "bg-rose-500"
                      : activeJob.status === "completed"
                        ? "bg-emerald-400"
                        : "bg-sky-400"
                  }`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
            {isRunning && (
              <button
                type="button"
                onClick={onCancelJob}
                className="text-[11px] font-mono px-2 py-0.5 rounded bg-rose-500/15 border border-rose-500/40 text-rose-300 hover:bg-rose-500/25"
              >
                Cancel
              </button>
            )}
          </div>
        )}

        <ExportBar disabled={!canExport} onExport={onExport} />
      </div>
    </header>
  );
}
