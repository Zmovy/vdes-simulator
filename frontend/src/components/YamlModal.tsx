import { useEffect, useState } from "react";
import type { ScenarioConfig, ScenarioValidationResult } from "../api/types";

export interface YamlModalProps {
  open: boolean;
  initialText: string;
  onClose: () => void;
  onValidate: (rawText: string) => Promise<ScenarioValidationResult>;
  onApply: (normalized: ScenarioConfig) => void;
}

export function YamlModal({
  open,
  initialText,
  onClose,
  onValidate,
  onApply,
}: YamlModalProps) {
  const [text, setText] = useState(initialText);
  const [validating, setValidating] = useState(false);
  const [result, setResult] = useState<ScenarioValidationResult | null>(null);
  const [networkError, setNetworkError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setText(initialText);
      setResult(null);
      setNetworkError(null);
    }
  }, [open, initialText]);

  if (!open) return null;

  const handleValidate = async () => {
    setValidating(true);
    setNetworkError(null);
    try {
      const res = await onValidate(text);
      setResult(res);
    } catch (err) {
      setNetworkError(err instanceof Error ? err.message : String(err));
      setResult(null);
    } finally {
      setValidating(false);
    }
  };

  const handleApply = () => {
    if (result?.valid && result.normalized) {
      onApply(result.normalized);
      onClose();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Configuration Import Dialog"
    >
      <div className="w-full max-w-3xl rounded-xl border border-slate-700 bg-slate-900 shadow-2xl flex flex-col max-h-[88vh]">
        <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-sky-400">
              Scenario YAML / JSON Import &amp; Validation
            </h2>
            <p className="text-[11px] text-slate-400">
              Validates directly against backend Pydantic v2 Schema (`POST /api/v1/scenarios/validate`)
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-xs font-mono text-slate-400 hover:text-slate-200 px-2 py-1 rounded border border-slate-800"
          >
            Close
          </button>
        </div>

        <div className="p-4 flex-1 overflow-y-auto space-y-3">
          <label className="block">
            <span className="text-xs font-medium text-slate-300">Scenario YAML / JSON</span>
            <textarea
              aria-label="Scenario YAML / JSON"
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setResult(null);
              }}
              rows={16}
              spellCheck={false}
              className="mt-1.5 w-full rounded-lg bg-slate-950 border border-slate-700 p-3 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            />
          </label>

          {networkError && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300 font-mono">
              Validation request error: {networkError}
            </div>
          )}

          {result && result.valid && (
            <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300 font-mono">
              Schema Valid — normalized scenario "{result.normalized?.name}" ready to apply.
            </div>
          )}

          {result && !result.valid && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 space-y-1">
              <div className="text-xs font-semibold text-rose-300">
                Validation Errors ({result.errors.length})
              </div>
              <ul className="list-disc pl-5 text-xs font-mono text-rose-200 space-y-0.5">
                {result.errors.map((errMsg, idx) => (
                  <li key={idx}>{errMsg}</li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <div className="px-5 py-3 border-t border-slate-800 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={handleValidate}
            disabled={validating}
            className="px-3 py-1.5 rounded-lg text-xs font-medium border border-sky-500/50 bg-sky-500/15 text-sky-300 hover:bg-sky-500/25 disabled:opacity-50"
          >
            {validating ? "Validating..." : "Validate"}
          </button>
          <button
            type="button"
            onClick={handleApply}
            disabled={!result?.valid || !result.normalized}
            className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500 text-slate-950 hover:bg-emerald-400 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Apply Scenario
          </button>
        </div>
      </div>
    </div>
  );
}
