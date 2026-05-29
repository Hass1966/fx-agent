import { usePolling } from "../hooks/usePolling";
import { api } from "../api/client";

export function DrawdownGauge() {
  const { data } = usePolling(api.drawdown, 5000);
  if (!data) return null;
  const pct = Math.min(1, data.monthly_dd_pct / 0.1) * 100;
  const color =
    data.state === "HARD" ? "bg-red-500"
      : data.state === "SOFT" ? "bg-amber-400"
      : "bg-emerald-400";
  return (
    <div className="rounded border border-slate-800 p-3 bg-slate-900/40">
      <div className="text-xs text-slate-400 font-mono mb-2">monthly DD</div>
      <div className="h-3 bg-slate-800 rounded overflow-hidden">
        <div className={`h-3 ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <div className="text-xs font-mono text-slate-400 mt-1">
        {(data.monthly_dd_pct * 100).toFixed(2)}% — state {data.state}
      </div>
    </div>
  );
}
