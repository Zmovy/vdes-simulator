import type { ExportFormat } from "../api/types";

export interface ExportBarProps {
  disabled: boolean;
  onExport: (format: ExportFormat) => void;
}

export function ExportBar({ disabled, onExport }: ExportBarProps) {
  const btnClass =
    "px-2.5 py-1 text-xs font-medium rounded-md border transition-colors tabular-nums " +
    (disabled
      ? "border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/40 text-slate-400 dark:text-slate-600 cursor-not-allowed"
      : "border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/80 text-slate-700 dark:text-slate-200 hover:border-blue-500 hover:text-blue-600 dark:hover:text-blue-300");

  return (
    <div className="flex items-center gap-1.5" role="group" aria-label="导出实验数据">
      <span className="text-xs text-slate-500 dark:text-slate-400 mr-0.5 hidden sm:inline">
        导出
      </span>
      <button type="button" disabled={disabled} onClick={() => onExport("csv")} className={btnClass}>
        CSV
      </button>
      <button type="button" disabled={disabled} onClick={() => onExport("json")} className={btnClass}>
        JSON
      </button>
      <button
        type="button"
        disabled={disabled}
        onClick={() => onExport("markdown")}
        className={btnClass}
      >
        Markdown
      </button>
    </div>
  );
}
