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
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 dark:bg-black/70 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-label="场景配置导入与校验弹窗"
    >
      <div className="w-full max-w-3xl rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-surface-dark shadow-2xl flex flex-col max-h-[88vh]">
        <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              场景 YAML / JSON 配置编辑与校验
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              直接提交后端协议参数引擎执行合法性校验与规范化，通过后可一键生效
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-xs font-medium text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200 px-2.5 py-1 rounded-md border border-slate-200 dark:border-slate-700"
          >
            关闭
          </button>
        </div>

        <div className="p-5 flex-1 overflow-y-auto space-y-3">
          <label className="block">
            <span className="text-xs font-medium text-slate-700 dark:text-slate-300">
              场景配置文本（支持 YAML 或 JSON 格式）
            </span>
            <textarea
              aria-label="场景配置文本"
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setResult(null);
              }}
              rows={16}
              spellCheck={false}
              className="mt-1.5 w-full rounded-lg bg-slate-50 dark:bg-canvas-dark border border-slate-300 dark:border-slate-700 p-3 font-mono text-xs text-slate-900 dark:text-slate-100 focus:border-blue-500 focus:ring-1 focus:ring-blue-500/20 focus:outline-none"
            />
          </label>

          {networkError && (
            <div className="rounded-lg border border-red-200 dark:border-red-500/40 bg-red-50 dark:bg-red-500/10 px-3 py-2 text-xs text-red-700 dark:text-red-300 font-mono">
              校验请求失败：{networkError}
            </div>
          )}

          {result && result.valid && (
            <div className="rounded-lg border border-teal-200 dark:border-teal-500/40 bg-teal-50 dark:bg-teal-500/10 px-3 py-2 text-xs text-teal-800 dark:text-teal-300">
              配置校验通过 —— 场景「{result.normalized?.name}」已规范化，可点击下方按钮立即应用。
            </div>
          )}

          {result && !result.valid && (
            <div className="rounded-lg border border-red-200 dark:border-red-500/40 bg-red-50 dark:bg-red-500/10 px-3 py-2.5 space-y-1">
              <div className="text-xs font-semibold text-red-700 dark:text-red-300">
                发现 {result.errors.length} 项配置错误
              </div>
              <ul className="list-disc pl-5 text-xs font-mono text-red-700 dark:text-red-200 space-y-0.5">
                {result.errors.map((errMsg, idx) => (
                  <li key={idx}>{errMsg}</li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <div className="px-5 py-3 border-t border-slate-200 dark:border-slate-800 flex items-center justify-end gap-2 bg-slate-50/70 dark:bg-subtle-dark/40 rounded-b-xl">
          <button
            type="button"
            onClick={handleValidate}
            disabled={validating}
            className="px-3.5 py-1.5 rounded-lg text-xs font-medium border border-blue-600/40 bg-blue-50 dark:bg-blue-500/15 text-blue-700 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-500/25 disabled:opacity-50"
          >
            {validating ? "正在校验..." : "校验配置"}
          </button>
          <button
            type="button"
            onClick={handleApply}
            disabled={!result?.valid || !result.normalized}
            className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            应用到工作台
          </button>
        </div>
      </div>
    </div>
  );
}
