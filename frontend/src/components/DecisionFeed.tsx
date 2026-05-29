import { Link } from "react-router-dom";
import { usePolling } from "../hooks/usePolling";
import { api } from "../api/client";

export function DecisionFeed() {
  const { data } = usePolling(() => api.decisions(), 5000);
  return (
    <div className="rounded border border-slate-800 p-3 bg-slate-900/40">
      <div className="text-xs text-slate-400 font-mono mb-2">recent decisions</div>
      <div className="space-y-1 max-h-72 overflow-auto">
        {(data || []).slice(0, 30).map((d) => (
          <Link
            key={d.id}
            to={`/decisions?focus=${d.id}`}
            className="block text-xs flex gap-2 items-baseline hover:bg-slate-800/50 px-1 py-0.5 rounded"
          >
            <span className="text-slate-500 font-mono">
              {new Date(d.ts).toLocaleTimeString()}
            </span>
            <span className="font-mono">{d.pair}</span>
            <span
              className={`px-1 rounded text-[10px] uppercase ${
                d.outcome === "OPEN"
                  ? "bg-emerald-900/30 text-emerald-300"
                  : d.outcome === "REJECT"
                    ? "bg-red-900/30 text-red-300"
                    : d.outcome === "CLOSE"
                      ? "bg-amber-900/30 text-amber-300"
                      : "bg-slate-800 text-slate-400"
              }`}
            >
              {d.outcome}
            </span>
            {d.side && <span className="text-slate-400 text-[10px]">{d.side}</span>}
            <span className="text-slate-500 truncate">{d.rationale}</span>
          </Link>
        ))}
      </div>
    </div>
  );
}
