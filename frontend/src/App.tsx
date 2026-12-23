export function App() {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      <header className="border-b border-slate-800 px-6 py-4 flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-sky-400">
            VDES &amp; AIS Capacity Simulation Workbench
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">
            ITU-R M.2092-2 (02/2026) · ITU-R M.1371-6 (02/2026) · 2250-Slot UTC Timebase
          </p>
        </div>
        <span className="text-xs font-mono px-2.5 py-1 rounded bg-slate-900 border border-slate-700 text-emerald-400">
          Phase 0 Scaffold Ready
        </span>
      </header>
      <main className="flex-1 flex items-center justify-center p-8">
        <div className="max-w-xl w-full rounded-xl border border-slate-800 bg-slate-900/60 p-6 space-y-3">
          <h2 className="text-sm font-medium text-slate-200 uppercase tracking-wider">
            Platform Modules (Phased Rollout)
          </h2>
          <p className="text-sm text-slate-400">
            Interactive scenario editor, dual-track analytical vs. empirical capacity curves, and
            2250-slot channel occupancy waterfall will be wired in Phases 1–7.
          </p>
        </div>
      </main>
    </div>
  );
}

export default App;
