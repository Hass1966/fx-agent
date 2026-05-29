import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { usePolling } from "../hooks/usePolling";
import { api } from "../api/client";

export function EquityCurve() {
  const { data } = usePolling(() => api.equity(500), 5000);
  const points = (data || []).map((d) => ({
    ts: new Date(d.ts).toLocaleString(),
    equity: d.equity_gbp,
    open: d.open_pnl_gbp,
  }));
  return (
    <div className="rounded border border-slate-800 p-3 bg-slate-900/40">
      <div className="text-xs text-slate-400 mb-2 font-mono">equity (GBP)</div>
      <div style={{ width: "100%", height: 240 }}>
        <ResponsiveContainer>
          <AreaChart data={points}>
            <defs>
              <linearGradient id="eq" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#10b981" stopOpacity={0.6} />
                <stop offset="95%" stopColor="#10b981" stopOpacity={0.05} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="#1e293b" strokeDasharray="2 2" />
            <XAxis dataKey="ts" hide />
            <YAxis stroke="#64748b" fontSize={10} domain={["auto", "auto"]} />
            <Tooltip
              contentStyle={{
                background: "#0f172a",
                border: "1px solid #334155",
                fontSize: 12,
              }}
            />
            <Area
              type="monotone"
              dataKey="equity"
              stroke="#10b981"
              fill="url(#eq)"
              strokeWidth={1.5}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
