import { useState } from "react";
import { api, type RiskLimit } from "../api/client";
import { usePolling } from "../hooks/usePolling";

function Row({ limit }: { limit: RiskLimit }) {
  const [val, setVal] = useState<string>(String(limit.value));
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      let parsed: unknown = val;
      if (!isNaN(Number(val))) parsed = Number(val);
      else if (val === "true" || val === "false") parsed = val === "true";
      await api.setLimit(limit.key, parsed);
    } finally {
      setBusy(false);
    }
  };
  return (
    <tr className="border-t border-slate-800">
      <td className="p-1 font-mono text-xs">{limit.key}</td>
      <td className="p-1">
        <input
          className="bg-slate-900 border border-slate-700 px-2 py-0.5 text-xs rounded font-mono"
          value={val}
          onChange={(e) => setVal(e.target.value)}
        />
      </td>
      <td className="p-1 text-xs text-slate-400">{limit.description}</td>
      <td className="p-1 text-right">
        <button
          onClick={save}
          disabled={busy}
          className="text-xs px-2 py-0.5 border border-slate-700 rounded hover:bg-slate-800 disabled:opacity-50"
        >
          save
        </button>
      </td>
    </tr>
  );
}

export default function Settings() {
  const { data: limits } = usePolling(api.limits, 30000);
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-mono">settings</h1>
      <p className="text-sm text-slate-400">
        Risk limits and core agent parameters. Changes take effect on the
        next agent tick.
      </p>
      <div className="rounded border border-slate-800 p-3 bg-slate-900/40">
        <table className="w-full">
          <thead className="text-slate-500 text-xs">
            <tr>
              <th className="text-left p-1">key</th>
              <th className="text-left p-1">value</th>
              <th className="text-left p-1">description</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {(limits || []).map((l) => (
              <Row key={l.key} limit={l} />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
