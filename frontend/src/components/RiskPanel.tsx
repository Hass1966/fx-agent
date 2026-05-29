import { usePolling } from "../hooks/usePolling";
import { api } from "../api/client";

export function RiskPanel() {
  const { data: dd } = usePolling(api.drawdown, 5000);
  const { data: limits } = usePolling(api.limits, 30000);
  if (!dd) return null;
  const ddDaily = limits?.find((l) => l.key === "daily_drawdown_hard_pct")?.value as
    | number
    | undefined;
  const ddSoft = limits?.find((l) => l.key === "monthly_drawdown_soft_pct")?.value as
    | number
    | undefined;
  const ddHard = limits?.find((l) => l.key === "monthly_drawdown_hard_pct")?.value as
    | number
    | undefined;
  const Row = ({ k, v }: { k: string; v: string }) => (
    <div className="flex justify-between text-xs font-mono">
      <span className="text-slate-500">{k}</span>
      <span>{v}</span>
    </div>
  );
  return (
    <div className="rounded border border-slate-800 p-3 bg-slate-900/40">
      <div className="text-xs text-slate-400 font-mono mb-2">risk</div>
      <Row k="state" v={dd.state} />
      <Row
        k="daily DD"
        v={`${(dd.daily_dd_pct * 100).toFixed(2)}% / ${((ddDaily || 0) * 100).toFixed(1)}%`}
      />
      <Row
        k="monthly DD"
        v={`${(dd.monthly_dd_pct * 100).toFixed(2)}% (soft ${((ddSoft || 0) * 100).toFixed(0)}% / hard ${((ddHard || 0) * 100).toFixed(0)}%)`}
      />
    </div>
  );
}
