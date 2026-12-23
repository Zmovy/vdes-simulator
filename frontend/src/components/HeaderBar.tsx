import type { ExportFormat } from "../api/types";
import type { ActiveJobState } from "../stores/workbenchStore";
import { JOB_STATUS_LABELS, type ThemeMode } from "../utils/labels";
import { ExportBar } from "./ExportBar";

export interface HeaderBarProps {
  backendOnline: boolean;
  version: string | null;
  theme: ThemeMode;
  activeJob: ActiveJobState;
  onToggleTheme: () => void;
  onCancelJob: () => void;
  onExport: (format: ExportFormat) => void;
}

export function HeaderBar({
  backendOnline,
  version,
  theme,
  activeJob,
  onToggleTheme,
  onCancelJob,
  onExport,
}: HeaderBarProps) {
  const isRunning = activeJob.status === "queued" || activeJob.status === "running";
  const pct = Math.round(Math.max(0, Math.min(1, activeJob.progress)) * 100);
  const canExport = Boolean(activeJob.jobId && activeJob.status === "completed");

  return (
    <header className="border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-surface-dark px-5 py-2.5 flex flex-wrap items-center justify-between gap-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      {/* Left: Brand + Standards + Health */}
      <div className="flex items-center gap-3 min-w-0">
        <div
          className="h-9 w-9 rounded-lg bg-blue-600/10 dark:bg-blue-500/15 border border-blue-600/20 dark:border-blue-400/30 flex items-center justify-center text-blue-700 dark:text-blue-400 shrink-0"
          aria-hidden="true"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.9"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="h-5 w-5"
          >
            <path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9" />
            <path d="M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5" />
            <circle cx="12" cy="12" r="2" />
            <path d="M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5" />
            <path d="M19.1 4.9C23 8.8 23 15.2 19.1 19.1" />
          </svg>
        </div>

        <div className="min-w-0">
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-[15px] font-semibold tracking-tight text-slate-900 dark:text-slate-100 truncate">
              VDES &amp; AIS 通信容量仿真工作台
            </h1>
            <span
              className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium border tabular-nums ${
                backendOnline
                  ? "bg-emerald-50 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/30 text-emerald-700 dark:text-emerald-400"
                  : "bg-amber-50 dark:bg-amber-500/10 border-amber-200 dark:border-amber-500/30 text-amber-700 dark:text-amber-400"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  backendOnline ? "bg-emerald-500" : "bg-amber-500"
                }`}
              />
              {backendOnline ? `后端在线 · v${version ?? "0.1.0"}` : "后端未连接"}
            </span>
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate mt-0.5 tabular-nums">
            ITU-R M.2092-2 (02/2026) · ITU-R M.1371-6 (02/2026) · 2250 时隙 UTC 时基（26.67 ms/槽）
          </p>
        </div>
      </div>

      {/* Right: Live Job Progress + Theme Switch + Export */}
      <div className="flex items-center gap-3 flex-wrap">
        {activeJob.status !== "idle" && (
          <div className="flex items-center gap-2.5 bg-slate-50 dark:bg-subtle-dark border border-slate-200 dark:border-slate-700/80 rounded-lg px-3 py-1.5 min-w-[210px]">
            <div className="flex-1 min-w-0">
              <div className="flex items-center justify-between text-[11px] gap-2">
                <span className="font-medium text-slate-700 dark:text-slate-200 truncate">
                  {activeJob.kind === "sweep" ? "扫参分析" : "单次仿真"} ·{" "}
                  {JOB_STATUS_LABELS[activeJob.status]}
                </span>
                <span className="font-mono font-semibold text-blue-600 dark:text-blue-400 tabular-nums">
                  {pct}%
                </span>
              </div>
              <div className="mt-1 h-1.5 w-full rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden">
                <div
                  className={`h-full transition-all duration-200 ${
                    activeJob.status === "failed"
                      ? "bg-red-500"
                      : activeJob.status === "completed"
                        ? "bg-teal-600 dark:bg-teal-400"
                        : "bg-blue-600 dark:bg-blue-400"
                  }`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
            {isRunning && (
              <button
                type="button"
                onClick={onCancelJob}
                className="text-[11px] font-medium px-2 py-0.5 rounded bg-red-50 dark:bg-red-500/15 border border-red-200 dark:border-red-500/30 text-red-700 dark:text-red-300 hover:bg-red-100 dark:hover:bg-red-500/25 shrink-0"
              >
                取消
              </button>
            )}
          </div>
        )}

        <button
          type="button"
          onClick={onToggleTheme}
          title={theme === "light" ? "切换至低饱和深色模式" : "切换至清爽浅色模式"}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/80 text-slate-700 dark:text-slate-200 hover:border-blue-500 hover:text-blue-600 dark:hover:text-blue-300 transition-colors"
        >
          {theme === "light" ? (
            <>
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className="h-3.5 w-3.5">
                <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
              </svg>
              <span>深色模式</span>
            </>
          ) : (
            <>
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className="h-3.5 w-3.5">
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
              </svg>
              <span>浅色模式</span>
            </>
          )}
        </button>

        <div className="h-4 w-px bg-slate-200 dark:bg-slate-800 hidden sm:block" />

        <ExportBar disabled={!canExport} onExport={onExport} />
      </div>
    </header>
  );
}
