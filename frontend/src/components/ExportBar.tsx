import type { ExportFormat } from "../api/types";

export interface ExportBarProps {
  disabled: boolean;
  onExport: (format: ExportFormat) => void;
}

export function ExportBar({ disabled, onExport }: ExportBarProps) {
  const btnClass =
    "px-2.5 py-1 text-xs font-mono rounded border transition-colors " +
    (disabled
      ? "border-slate-800 bg-slate-900/50 text-slate-600 cursor-not-allowed"
      : "border-slate-700 bg-slate-900 text-slate-200 hover:border-sky-500 hover:text-sky-300");

  return (
    <div className="flex items-center gap-1.5" role="group" aria-label="Export job artifacts">
      <span className="text-[11px] uppercase tracking-wider text-slate-500 mr-1 hidden sm:inline">
        Export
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
