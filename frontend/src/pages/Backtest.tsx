import { useEffect, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";

type MetricBag = {
  n_bars: number;
  n_trades: number;
  total_return: number;
  cagr: number;
  annualised_vol: number;
  sharpe: number;
  sortino: number;
  max_drawdown: number;
  calmar: number;
  hit_rate: number;
  profit_factor: number;
  ev_per_bar: number;
  turnover_per_bar: number;
  gross_return: number;
  spread_drag: number;
  swap_contribution: number;
};

type CurvePoint = {
  ts: string;
  equity: number;
  net_ret: number;
  position: number;
};

type StrategyPayload = {
  aggregate: MetricBag;
  by_pair: Record<string, MetricBag>;
  aggregate_curve: CurvePoint[];
  by_pair_curves: Record<string, CurvePoint[]>;
};

type RunResponse = {
  strategies: Record<string, StrategyPayload>;
};

const STRATEGY_COLORS: Record<string, string> = {
  carry: "#f59e0b",
  trend: "#3b82f6",
  baseline: "#10b981",
  "baseline+ai": "#a855f7",
  "baseline+ai_static": "#ec4899",
};

function pct(v: number): string {
  if (v == null || isNaN(v)) return "-";
  return `${(v * 100).toFixed(2)}%`;
}
function ratio(v: number): string {
  if (v == null || isNaN(v)) return "-";
  return v.toFixed(2);
}

const METRIC_ROWS: { label: string; key: keyof MetricBag; fmt: (v: number) => string }[] = [
  { label: "Sharpe",            key: "sharpe",            fmt: ratio },
  { label: "Sortino",           key: "sortino",           fmt: ratio },
  { label: "Total return",      key: "total_return",      fmt: pct },
  { label: "CAGR",              key: "cagr",              fmt: pct },
  { label: "Max drawdown",      key: "max_drawdown",      fmt: pct },
  { label: "Calmar",            key: "calmar",            fmt: ratio },
  { label: "Hit rate",          key: "hit_rate",          fmt: pct },
  { label: "Profit factor",     key: "profit_factor",     fmt: ratio },
  { label: "Annualised vol",    key: "annualised_vol",    fmt: pct },
  { label: "# trades",          key: "n_trades",          fmt: (v) => `${v}` },
  { label: "Spread drag",       key: "spread_drag",       fmt: pct },
  { label: "Swap contribution", key: "swap_contribution", fmt: pct },
];

export default function Backtest() {
  const [data, setData] = useState<RunResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scope, setScope] = useState<"all" | string>("all");
  const [includeAI, setIncludeAI] = useState<boolean>(true);

  const run = async () => {
    setLoading(true);
    setError(null);
    try {
      const strategyParam = includeAI ? "all+ai" : "all";
      const params = new URLSearchParams({ strategy: strategyParam });
      const r = await fetch(`/api/v1/backtest/run?${params.toString()}`);
      if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
      setData((await r.json()) as RunResponse);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void run();
  }, []);

  const strategyNames = data ? Object.keys(data.strategies) : [];
  const pairs = data
    ? Array.from(
        new Set(
          strategyNames.flatMap((sn) =>
            Object.keys(data.strategies[sn].by_pair),
          ),
        ),
      )
    : [];

  const chartData = (() => {
    if (!data) return [];
    const map = new Map<string, Record<string, number | string>>();
    for (const sn of strategyNames) {
      const curve =
        scope === "all"
          ? data.strategies[sn].aggregate_curve
          : data.strategies[sn].by_pair_curves[scope] || [];
      for (const p of curve) {
        let row = map.get(p.ts);
        if (!row) {
          row = { ts: p.ts };
          map.set(p.ts, row);
        }
        row[sn] = p.equity;
      }
    }
    return Array.from(map.values()).sort((a, b) =>
      String(a.ts).localeCompare(String(b.ts)),
    );
  })();

  return (
    <div className="space-y-4">
      <header className="flex items-center gap-3 flex-wrap">
        <h1 className="text-xl font-mono">backtest (walk-forward)</h1>
        <span className="text-xs text-slate-500">
          embargo 5d · expanding window · spread + swap costs · no lookahead
        </span>
        <label className="ml-auto text-xs font-mono flex items-center gap-1 cursor-pointer">
          <input
            type="checkbox"
            checked={includeAI}
            onChange={(e) => setIncludeAI(e.target.checked)}
            className="accent-purple-500"
          />
          include <span style={{ color: STRATEGY_COLORS["baseline+ai"] }}>baseline+ai</span>
          <span className="text-slate-500">(walk-forward, +~5s)</span>
        </label>
        <button
          onClick={run}
          disabled={loading}
          className="text-xs px-2 py-1 border border-slate-700 rounded hover:bg-slate-800 disabled:opacity-50"
        >
          {loading ? "running…" : "re-run"}
        </button>
      </header>

      {error && <div className="text-xs text-red-400">{error}</div>}

      {data && (
        <>
          <section className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <div className="flex items-baseline gap-2 mb-2">
              <h2 className="text-xs uppercase text-slate-500 font-mono">
                Aggregate (equal-weighted basket)
              </h2>
            </div>
            <table className="w-full text-xs">
              <thead className="text-slate-500">
                <tr>
                  <th className="text-left p-1">metric</th>
                  {strategyNames.map((sn) => (
                    <th key={sn} className="text-right p-1 font-mono">
                      <span style={{ color: STRATEGY_COLORS[sn] || "#94a3b8" }}>
                        {sn}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {METRIC_ROWS.map((row) => (
                  <tr key={row.key} className="border-t border-slate-800">
                    <td className="p-1 text-slate-400">{row.label}</td>
                    {strategyNames.map((sn) => {
                      const v = data.strategies[sn].aggregate[row.key];
                      const isNeg =
                        typeof v === "number" &&
                        v < 0 &&
                        ["sharpe", "sortino", "total_return", "cagr",
                          "calmar", "profit_factor", "ev_per_bar"].includes(row.key);
                      return (
                        <td
                          key={sn}
                          className={`p-1 text-right font-mono ${
                            isNeg ? "text-red-300" : ""
                          }`}
                        >
                          {row.fmt(Number(v))}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <div className="flex items-baseline gap-2 mb-2">
              <h2 className="text-xs uppercase text-slate-500 font-mono">
                Equity curves (cumulative net return)
              </h2>
              <span className="ml-auto text-xs">
                scope:
                <select
                  value={scope}
                  onChange={(e) => setScope(e.target.value)}
                  className="ml-2 bg-slate-900 border border-slate-700 px-2 py-0.5 text-xs rounded font-mono"
                >
                  <option value="all">aggregate (basket)</option>
                  {pairs.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
              </span>
            </div>
            <div style={{ width: "100%", height: 320 }}>
              <ResponsiveContainer>
                <LineChart data={chartData}>
                  <CartesianGrid stroke="#1e293b" strokeDasharray="2 2" />
                  <XAxis
                    dataKey="ts"
                    stroke="#64748b"
                    fontSize={10}
                    tickFormatter={(v: string) => v.slice(0, 10)}
                  />
                  <YAxis stroke="#64748b" fontSize={10} domain={["auto", "auto"]} />
                  <Tooltip
                    contentStyle={{
                      background: "#0f172a",
                      border: "1px solid #334155",
                      fontSize: 11,
                    }}
                    formatter={(v: number) =>
                      typeof v === "number" ? v.toFixed(4) : v
                    }
                  />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  {strategyNames.map((sn) => (
                    <Line
                      key={sn}
                      type="monotone"
                      dataKey={sn}
                      stroke={STRATEGY_COLORS[sn] || "#94a3b8"}
                      dot={false}
                      strokeWidth={1.5}
                    />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </div>
          </section>

          <section className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <div className="flex items-baseline gap-2 mb-2">
              <h2 className="text-xs uppercase text-slate-500 font-mono">
                Per-pair Sharpe (where the edge lives)
              </h2>
            </div>
            <table className="w-full text-xs">
              <thead className="text-slate-500">
                <tr>
                  <th className="text-left p-1">pair</th>
                  {strategyNames.map((sn) => (
                    <th key={sn} className="text-right p-1 font-mono">
                      <span style={{ color: STRATEGY_COLORS[sn] || "#94a3b8" }}>
                        {sn}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {pairs.map((p) => (
                  <tr key={p} className="border-t border-slate-800">
                    <td className="p-1 font-mono">{p}</td>
                    {strategyNames.map((sn) => {
                      const m = data.strategies[sn].by_pair[p];
                      const sh = m?.sharpe ?? NaN;
                      return (
                        <td
                          key={sn}
                          className={`p-1 text-right font-mono ${
                            sh >= 0.5
                              ? "text-emerald-300"
                              : sh <= -0.3
                                ? "text-red-300"
                                : "text-slate-300"
                          }`}
                        >
                          {ratio(sh)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </div>
  );
}
