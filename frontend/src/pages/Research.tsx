import { useState } from "react";
import { api, type RAGHit, type Statement } from "../api/client";
import { usePolling } from "../hooks/usePolling";

const BANKS = ["FED", "ECB", "BOE", "BOJ", "RBA", "SNB", "BOC", "RBNZ"];

export default function Research() {
  const [bank, setBank] = useState<string>("");
  const { data: statements } = usePolling(
    () => api.statements(bank || undefined),
    30000,
    [bank],
  );
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<RAGHit[]>([]);
  const search = async () => {
    if (!q.trim()) return;
    try {
      setHits(await api.searchRAG(q, bank || undefined));
    } catch (e) {
      alert((e as Error).message);
    }
  };
  return (
    <div className="space-y-6">
      <h1 className="text-xl font-mono">research</h1>
      <div className="flex gap-2 items-center">
        <select
          value={bank}
          onChange={(e) => setBank(e.target.value)}
          className="bg-slate-900 border border-slate-700 px-2 py-1 text-xs rounded font-mono"
        >
          <option value="">all banks</option>
          {BANKS.map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
        </select>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="hawkishness on services inflation"
          className="bg-slate-900 border border-slate-700 px-2 py-1 text-xs rounded font-mono flex-1"
          onKeyDown={(e) => e.key === "Enter" && search()}
        />
        <button
          onClick={search}
          className="text-xs px-2 py-1 border border-slate-700 rounded hover:bg-slate-800"
        >
          search
        </button>
      </div>

      {hits.length > 0 && (
        <section>
          <h2 className="text-xs uppercase text-slate-500 mb-2 font-mono">
            top matches
          </h2>
          <div className="space-y-2">
            {hits.map((h, i) => (
              <div
                key={i}
                className="border border-slate-800 rounded p-3 bg-slate-900/40"
              >
                <div className="flex items-baseline gap-2 text-xs font-mono">
                  <span className="text-emerald-300">{h.bank}</span>
                  <span className="text-slate-400">{h.title}</span>
                  <span className="ml-auto text-slate-500">
                    score {h.score.toFixed(3)} (cos {h.cosine.toFixed(2)} ×
                    rec {h.recency_weight.toFixed(2)})
                  </span>
                </div>
                <p className="text-sm mt-1 text-slate-300">{h.snippet}…</p>
              </div>
            ))}
          </div>
        </section>
      )}

      <section>
        <h2 className="text-xs uppercase text-slate-500 mb-2 font-mono">
          statements
        </h2>
        <div className="space-y-2">
          {(statements || []).map((s: Statement) => {
            const ex = s.extracted as
              | {
                  hawkishness?: number;
                  stance_summary?: string;
                  rate_direction?: string;
                  confidence?: number;
                }
              | null;
            return (
              <div
                key={s.id}
                className="border border-slate-800 rounded p-3 bg-slate-900/40"
              >
                <div className="flex items-baseline gap-2 text-xs font-mono">
                  <span className="text-emerald-300">{s.bank}</span>
                  <a
                    href={s.url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-slate-300 hover:underline"
                  >
                    {s.title}
                  </a>
                  <span className="ml-auto text-slate-500">
                    {new Date(s.published_at).toLocaleDateString()}
                  </span>
                </div>
                {ex && (
                  <div className="mt-2 text-sm flex gap-4 flex-wrap text-slate-400">
                    <span>
                      hawkishness:{" "}
                      <span
                        className={
                          (ex.hawkishness || 0) > 0
                            ? "text-red-300"
                            : "text-emerald-300"
                        }
                      >
                        {(ex.hawkishness || 0).toFixed(2)}
                      </span>
                    </span>
                    <span>rate: {ex.rate_direction}</span>
                    <span>
                      LLM conf: {(ex.confidence || 0).toFixed(2)}
                    </span>
                    <span className="basis-full text-slate-300">
                      {ex.stance_summary}
                    </span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
