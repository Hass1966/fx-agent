import { useState } from "react";
import { usePolling } from "../hooks/usePolling";
import { api, type Pair } from "../api/client";

export function PairsTable() {
  const { data, error } = usePolling(api.pairs, 8000);
  const [newSym, setNewSym] = useState("");

  const toggle = async (p: Pair) => {
    await api.togglePair(p.symbol, !p.active);
  };
  const add = async () => {
    if (!newSym.trim()) return;
    await api.addPair(newSym.trim());
    setNewSym("");
  };

  return (
    <div className="rounded border border-slate-800 p-3 bg-slate-900/40">
      <div className="flex items-center mb-2">
        <div className="text-xs text-slate-400 font-mono">pairs</div>
        <div className="ml-auto flex gap-2">
          <input
            value={newSym}
            onChange={(e) => setNewSym(e.target.value)}
            placeholder="EUR_USD"
            className="bg-slate-950 border border-slate-700 px-2 py-1 text-xs rounded font-mono"
          />
          <button
            onClick={add}
            className="text-xs px-2 py-1 border border-slate-700 rounded hover:bg-slate-800"
          >
            add
          </button>
        </div>
      </div>
      {error && <div className="text-xs text-red-400">{error}</div>}
      <table className="w-full text-sm">
        <thead className="text-xs text-slate-500">
          <tr>
            <th className="text-left p-1">symbol</th>
            <th className="text-left p-1">name</th>
            <th className="text-right p-1">pip</th>
            <th className="text-right p-1">active</th>
          </tr>
        </thead>
        <tbody>
          {(data || []).map((p) => (
            <tr key={p.symbol} className="border-t border-slate-800">
              <td className="p-1 font-mono">{p.symbol}</td>
              <td className="p-1 text-slate-300">{p.display_name}</td>
              <td className="p-1 text-right font-mono text-slate-400">
                {p.pip_size}
              </td>
              <td className="p-1 text-right">
                <button
                  onClick={() => toggle(p)}
                  className={`px-2 py-0.5 rounded text-xs ${
                    p.active
                      ? "bg-emerald-900/30 text-emerald-300 border border-emerald-700"
                      : "bg-slate-800 text-slate-500 border border-slate-700"
                  }`}
                >
                  {p.active ? "on" : "off"}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
