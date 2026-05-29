import { DecisionFeed } from "../components/DecisionFeed";
import { DrawdownGauge } from "../components/DrawdownGauge";
import { EquityCurve } from "../components/EquityCurve";
import { RiskPanel } from "../components/RiskPanel";
import { Section } from "../components/Layout";
import { usePolling } from "../hooks/usePolling";
import { api } from "../api/client";

function PositionsTable() {
  const { data } = usePolling(() => api.positions("OPEN"), 5000);
  return (
    <div className="rounded border border-slate-800 p-3 bg-slate-900/40">
      <div className="text-xs text-slate-400 font-mono mb-2">open positions</div>
      <table className="w-full text-xs">
        <thead className="text-slate-500">
          <tr>
            <th className="text-left p-1">pair</th>
            <th className="text-left p-1">side</th>
            <th className="text-right p-1">units</th>
            <th className="text-right p-1">entry</th>
            <th className="text-right p-1">SL</th>
            <th className="text-right p-1">TP</th>
            <th className="text-right p-1">P&L GBP</th>
          </tr>
        </thead>
        <tbody>
          {(data || []).map((p) => (
            <tr key={p.id} className="border-t border-slate-800 font-mono">
              <td className="p-1">{p.pair}</td>
              <td className="p-1">{p.side}</td>
              <td className="p-1 text-right">{p.units}</td>
              <td className="p-1 text-right">{p.entry_price.toFixed(5)}</td>
              <td className="p-1 text-right">{p.stop_loss?.toFixed(5)}</td>
              <td className="p-1 text-right">{p.take_profit?.toFixed(5)}</td>
              <td
                className={`p-1 text-right ${
                  (p.unrealised_gbp ?? 0) >= 0 ? "text-emerald-300" : "text-red-300"
                }`}
              >
                {p.unrealised_gbp != null ? p.unrealised_gbp.toFixed(2) : "-"}
              </td>
            </tr>
          ))}
          {(data || []).length === 0 && (
            <tr>
              <td className="p-2 text-slate-500" colSpan={7}>
                no open positions
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function SignalsTable() {
  const { data } = usePolling(api.latestSignals, 5000);
  return (
    <div className="rounded border border-slate-800 p-3 bg-slate-900/40">
      <div className="text-xs text-slate-400 font-mono mb-2">latest signals</div>
      <table className="w-full text-xs">
        <thead className="text-slate-500">
          <tr>
            <th className="text-left p-1">pair</th>
            <th className="text-right p-1">prob ↑</th>
            <th className="text-right p-1">confidence</th>
            <th className="text-left p-1">model</th>
            <th className="text-left p-1">ts</th>
          </tr>
        </thead>
        <tbody>
          {(data || []).map((s) => (
            <tr key={s.pair} className="border-t border-slate-800 font-mono">
              <td className="p-1">{s.pair}</td>
              <td className="p-1 text-right">{(s.prob_up * 100).toFixed(1)}%</td>
              <td className="p-1 text-right">
                {(s.confidence * 100).toFixed(0)}
              </td>
              <td className="p-1 text-slate-400">
                {s.model_name?.replace("ensemble-", "")} {s.model_version}
              </td>
              <td className="p-1 text-slate-500">
                {new Date(s.ts).toLocaleTimeString()}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Dashboard() {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <div className="lg:col-span-2 space-y-4">
        <Section title="equity">
          <EquityCurve />
        </Section>
        <Section title="positions">
          <PositionsTable />
        </Section>
        <Section title="signals">
          <SignalsTable />
        </Section>
      </div>
      <div className="space-y-4">
        <DrawdownGauge />
        <RiskPanel />
        <DecisionFeed />
      </div>
    </div>
  );
}
