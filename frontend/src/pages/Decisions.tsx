import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { usePolling } from "../hooks/usePolling";

function DecisionDetail({ id }: { id: number }) {
  const { data } = usePolling(() => api.decision(id), 10000, [id]);
  if (!data) return <div className="text-xs text-slate-500">loading…</div>;
  return (
    <div className="border border-slate-800 rounded p-3 bg-slate-900/40">
      <div className="flex items-baseline gap-2 text-sm font-mono">
        <span className="text-emerald-300">#{data.id}</span>
        <span>{data.pair}</span>
        <span className="text-amber-300">{data.outcome}</span>
        <span>{data.side}</span>
        <span className="ml-auto text-slate-500">
          {new Date(data.ts).toLocaleString()}
        </span>
      </div>
      {data.rationale && (
        <p className="text-sm mt-2 text-slate-300">{data.rationale}</p>
      )}
      {data.outcome === "OPEN" && !data.approved_by && (
        <button
          onClick={async () => {
            const by = prompt("approve as (your name):");
            if (!by) return;
            await api.approve(data.id, by);
          }}
          className="mt-2 text-xs px-2 py-1 border border-emerald-700 text-emerald-300 rounded hover:bg-emerald-900/30"
        >
          approve & dispatch
        </button>
      )}
      <h3 className="text-xs uppercase text-slate-500 mt-3 mb-1 font-mono">
        agent steps
      </h3>
      <div className="space-y-1">
        {(data.steps || []).map((s: any, i: number) => (
          <details key={i} className="text-xs border border-slate-800 rounded">
            <summary className="cursor-pointer px-2 py-1 font-mono">
              <span className="text-emerald-300">{s.agent}</span>
              <span className="ml-2 text-slate-500">
                {new Date(s.finished_at).getTime() -
                  new Date(s.started_at).getTime()}{" "}
                ms
              </span>
              {s.error && (
                <span className="ml-2 text-red-300">err: {s.error}</span>
              )}
            </summary>
            <pre className="text-[11px] p-2 overflow-auto bg-slate-950 max-h-64">
              {JSON.stringify({ inputs: s.inputs, outputs: s.outputs }, null, 2)}
            </pre>
          </details>
        ))}
      </div>
      {(data.reasoning || []).length > 0 && (
        <details className="text-xs border border-slate-800 rounded mt-2">
          <summary className="cursor-pointer px-2 py-1 font-mono text-slate-400">
            reasoning blobs ({data.reasoning?.length})
          </summary>
          <pre className="text-[11px] p-2 overflow-auto bg-slate-950 max-h-80">
            {JSON.stringify(data.reasoning, null, 2)}
          </pre>
        </details>
      )}
    </div>
  );
}

export default function Decisions() {
  const [params, setParams] = useSearchParams();
  const focusId = params.get("focus");
  const [pair, setPair] = useState("");
  const { data } = usePolling(() => api.decisions(pair || undefined), 5000, [pair]);
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-mono">decisions</h1>
      <div className="flex gap-2 items-center">
        <input
          value={pair}
          onChange={(e) => setPair(e.target.value.toUpperCase())}
          placeholder="filter pair (EUR_USD)"
          className="bg-slate-900 border border-slate-700 px-2 py-1 text-xs rounded font-mono"
        />
      </div>
      {focusId && (
        <>
          <DecisionDetail id={Number(focusId)} />
          <button
            onClick={() => setParams({})}
            className="text-xs text-slate-500"
          >
            clear focus
          </button>
        </>
      )}
      <div className="space-y-1">
        {(data || []).map((d) => (
          <button
            key={d.id}
            onClick={() => setParams({ focus: String(d.id) })}
            className="w-full text-left text-xs flex gap-2 items-baseline hover:bg-slate-800/50 px-2 py-1 rounded border border-transparent hover:border-slate-700"
          >
            <span className="text-slate-500 font-mono">
              {new Date(d.ts).toLocaleString()}
            </span>
            <span className="font-mono">{d.pair}</span>
            <span
              className={`px-1 rounded text-[10px] uppercase ${
                d.outcome === "OPEN"
                  ? "bg-emerald-900/30 text-emerald-300"
                  : d.outcome === "REJECT"
                    ? "bg-red-900/30 text-red-300"
                    : "bg-slate-800 text-slate-400"
              }`}
            >
              {d.outcome}
            </span>
            <span className="text-slate-400">{d.side}</span>
            <span className="text-slate-500 truncate">{d.rationale}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
