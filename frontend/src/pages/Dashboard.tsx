import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useEffect, useState } from "react";
import { usePolling } from "../hooks/usePolling";
import { Drawer } from "../components/Drawer";
import { PairDrawerContent, pairExplain, tileContent, type DrawerId } from "../components/tileDrawers";

// =============================================================================
// types — match the /api/v1/dashboard payload
// =============================================================================
type EquityRow = {
  ts: string;
  equity_gbp: number;
  cash_gbp: number;
  open_pnl_gbp: number;
  drawdown_pct: number;
};

type SignalRow = {
  pair: string;
  base_ccy: string;
  quote_ccy: string;
  prob_up: number;
  confidence: number;
  ts: string | null;
  components: Record<string, number>;
  open_long_units: number;
  open_short_units: number;
  hit_rate_30d?: number | null;
  outcomes_30d?: number;
};

type PositionRow = {
  id: number;
  pair: string;
  side: string;
  units: number;
  entry_price: number;
  stop_loss: number | null;
  take_profit: number | null;
  opened_at: string;
  unrealised_gbp: number | null;
};

type DashboardPayload = {
  ts: string;
  kpi: {
    equity: {
      equity_gbp: number | null;
      cash_gbp: number | null;
      open_pnl_gbp: number;
      delta_24h_gbp: number;
      delta_24h_pct: number;
      drawdown_pct: number;
      last_ts: string | null;
    };
    positions: {
      open_count: number;
      total_unrealised_gbp: number;
      open_pairs: string[];
      by_pair: Record<string, { count: number; net_units: number; unrealised_gbp: number }>;
    };
    decisions_today: {
      total: number;
      by_outcome: Record<string, number>;
      since: string;
    };
    heartbeat: {
      latest_equity_ts: string | null;
      latest_decision_ts: string | null;
      seconds_since_tick: number | null;
      seconds_since_decision: number | null;
      healthy: boolean;
    };
  };
  signals: SignalRow[];
  positions: PositionRow[];
  risk: {
    drawdown: { state: string; daily_dd_pct: number; monthly_dd_pct: number };
    kill_switch: { active: boolean; triggered_at: string | null; reason: string | null };
    limits: Record<string, unknown>;
    last_event: { ts: string; kind: string; severity: string; message: string } | null;
  };
  mode: { agent_mode: string; signal_mode: string };
  decisions_breakdown: {
    by_pair: Record<string, Record<string, number>>;
    by_hour: Record<string, Record<string, number>>;
    by_reason?: Record<string, number>;
    by_reason_by_pair?: Record<string, Record<string, number>>;
    near_misses?: Array<{ id: number; ts: string; pair: string; confidence: number | null }>;
  };
  equity_curve: EquityRow[];
  active_models: Record<string, { name: string; version: string; trained_at: string; val_auc: number | null; val_brier: number | null }>;
  overnight?: {
    overall: string;
    summary: string;
    finished_at: string;
    duration_s: number;
    check_counts: Record<string, number>;
  } | null;
};

// =============================================================================
// helpers
// =============================================================================
const GBP = (v: number | null | undefined): string =>
  v == null
    ? "—"
    : `£${v.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const PCT = (v: number | null | undefined, fr = 2): string =>
  v == null ? "—" : `${(v * 100).toFixed(fr)}%`;
const SIGN_COLOR = (v: number): string =>
  v >= 0 ? "text-emerald-300" : "text-red-300";

const OUTCOME_COLOR: Record<string, string> = {
  OPEN: "#10b981",
  CLOSE: "#f59e0b",
  HOLD: "#64748b",
  REJECT: "#ef4444",
};

function ago(iso: string | null): string {
  if (!iso) return "—";
  const sec = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (sec < 60) return `${Math.round(sec)}s ago`;
  if (sec < 3600) return `${Math.round(sec / 60)}m ago`;
  if (sec < 86400) return `${Math.round(sec / 3600)}h ago`;
  return `${Math.round(sec / 86400)}d ago`;
}

// =============================================================================
// KPI tile (compatibility shim — re-exports the new KpiTile)
// =============================================================================
import { KpiTile, type TileTone } from "../components/KpiTile";

function Tile({
  label, value, sub, accent, tone = "neutral",
}: {
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  accent?: React.ReactNode;
  tone?: "neutral" | "up" | "down" | "warn" | "alarm";
}) {
  const t: TileTone =
    tone === "up" ? "pnl_up"
    : tone === "down" ? "pnl_dn"
    : tone === "warn" ? "warn"
    : tone === "alarm" ? "alarm"
    : "neutral";
  return <KpiTile label={label} value={value} sub={sub} accent={accent} tone={t} />;
}

// =============================================================================
// Per-pair signal grid (heatmap-ish)
// =============================================================================
function SignalGrid({ signals, onPick }: { signals: SignalRow[]; onPick: (pair: string) => void }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <div className="text-xs text-slate-400 mb-2 font-mono">live signals (baseline+ai) · tap a pair</div>
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
        {signals.map((s) => {
          const score = s.components?.final_score ?? 2 * (s.prob_up - 0.5);
          const direction = score > 0 ? "long" : score < 0 ? "short" : "flat";
          const conf = s.confidence;
          const bg =
            direction === "long"
              ? `rgba(16,185,129,${0.10 + conf * 0.40})`
              : direction === "short"
                ? `rgba(239,68,68,${0.10 + conf * 0.40})`
                : "rgba(100,116,139,0.15)";
          const hasLong = s.open_long_units > 0;
          const hasShort = s.open_short_units > 0;
          return (
            <button
              type="button"
              key={s.pair}
              onClick={() => onPick(s.pair)}
              className="rounded border border-slate-800 p-2 flex flex-col gap-1 text-left transition-transform hover:scale-[1.02] active:scale-[0.99] focus:outline-none focus:ring-2 focus:ring-emerald-500/40"
              style={{ background: bg }}
              title={`prob_up=${s.prob_up.toFixed(3)} conf=${conf.toFixed(3)} — click for details`}
            >
              <div className="flex items-baseline justify-between">
                <span className="font-mono text-sm">{s.pair}</span>
                <span className="text-[10px] font-mono text-slate-300">
                  {direction === "long" ? "▲" : direction === "short" ? "▼" : "·"} {(s.prob_up * 100).toFixed(0)}%
                </span>
              </div>
              <div className="text-[10px] font-mono text-slate-400">
                conf {(conf * 100).toFixed(0)}% · score {(score >= 0 ? "+" : "") + score.toFixed(2)}
              </div>
              <div className="flex justify-between text-[10px] font-mono">
                <span className="text-slate-500">
                  baseline {(s.components?.baseline ?? 0).toFixed(2)}
                </span>
                <span className="text-slate-500">
                  AI {((s.components?.ai_prob_up ?? 0.5) * 100).toFixed(0)}%
                </span>
              </div>
              <div className="flex gap-1 mt-0.5">
                {hasLong && (
                  <span className="text-[9px] px-1 rounded bg-emerald-900/40 border border-emerald-700 text-emerald-200">
                    L {s.open_long_units}
                  </span>
                )}
                {hasShort && (
                  <span className="text-[9px] px-1 rounded bg-red-900/40 border border-red-700 text-red-200">
                    S {s.open_short_units}
                  </span>
                )}
                {!hasLong && !hasShort && (
                  <span className="text-[9px] text-slate-600 font-mono">flat</span>
                )}
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

// =============================================================================
// Equity curve
// =============================================================================
function EquityChart({ rows, startCapital }: { rows: EquityRow[]; startCapital: number }) {
  const data = rows.map((r) => ({
    ts: new Date(r.ts).toLocaleString(),
    equity: r.equity_gbp,
    open_pnl: r.open_pnl_gbp,
  }));
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <div className="text-xs text-slate-400 mb-2 font-mono">equity (GBP) — last {rows.length} ticks</div>
      <div style={{ width: "100%", height: 240 }}>
        <ResponsiveContainer>
          <AreaChart data={data}>
            <defs>
              <linearGradient id="eq-grad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#10b981" stopOpacity={0.7} />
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
                fontSize: 11,
              }}
              formatter={(v: number) => (typeof v === "number" ? `£${v.toFixed(2)}` : v)}
            />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            <Area
              type="monotone"
              dataKey="equity"
              stroke="#10b981"
              fill="url(#eq-grad)"
              strokeWidth={1.5}
              name="equity"
            />
            <Area
              type="monotone"
              dataKey="open_pnl"
              stroke="#f59e0b"
              fill="none"
              strokeWidth={1.0}
              name="open P&L"
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <div className="text-[10px] text-slate-500 mt-1 font-mono">
        start capital £{startCapital.toLocaleString("en-GB")}
      </div>
    </div>
  );
}

// =============================================================================
// Risk gauges
// =============================================================================
function RiskGauges({ d }: { d: DashboardPayload }) {
  const dailyLimit = Number(d.risk.limits["daily_drawdown_hard_pct"]) || 0.02;
  const softLimit = Number(d.risk.limits["monthly_drawdown_soft_pct"]) || 0.05;
  const hardLimit = Number(d.risk.limits["monthly_drawdown_hard_pct"]) || 0.10;
  const dailyPct = (d.risk.drawdown.daily_dd_pct / dailyLimit) * 100;
  const monthlyPct = (d.risk.drawdown.monthly_dd_pct / hardLimit) * 100;
  const maxPos = Number(d.risk.limits["max_open_positions"]) || 7;
  const posPct = (d.kpi.positions.open_count / maxPos) * 100;

  const BarRow = ({
    label,
    pct,
    color,
    sub,
  }: {
    label: string;
    pct: number;
    color: string;
    sub: string;
  }) => (
    <div>
      <div className="flex justify-between text-[10px] font-mono text-slate-400">
        <span>{label}</span>
        <span>{sub}</span>
      </div>
      <div className="h-2 bg-slate-800 rounded overflow-hidden mt-0.5">
        <div
          className="h-2"
          style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }}
        />
      </div>
    </div>
  );

  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3 flex flex-col gap-3">
      <div className="text-xs text-slate-400 font-mono">risk gauges</div>
      <BarRow
        label="daily DD"
        pct={dailyPct}
        color={dailyPct >= 90 ? "#ef4444" : dailyPct >= 60 ? "#f59e0b" : "#10b981"}
        sub={`${PCT(d.risk.drawdown.daily_dd_pct, 2)} / ${PCT(dailyLimit, 1)}`}
      />
      <BarRow
        label={`monthly DD (soft @ ${PCT(softLimit, 0)}, hard @ ${PCT(hardLimit, 0)})`}
        pct={monthlyPct}
        color={monthlyPct >= 90 ? "#ef4444" : monthlyPct >= 60 ? "#f59e0b" : "#10b981"}
        sub={`${PCT(d.risk.drawdown.monthly_dd_pct, 2)}`}
      />
      <BarRow
        label="position slots"
        pct={posPct}
        color={posPct >= 85 ? "#ef4444" : posPct >= 60 ? "#f59e0b" : "#10b981"}
        sub={`${d.kpi.positions.open_count} / ${maxPos}`}
      />
      <div className="text-[10px] font-mono text-slate-500">
        DD state: <span className="text-slate-300">{d.risk.drawdown.state}</span>{" · "}
        kill switch:{" "}
        <span className={d.risk.kill_switch.active ? "text-red-300" : "text-slate-300"}>
          {d.risk.kill_switch.active ? "ACTIVE" : "off"}
        </span>
      </div>
    </div>
  );
}

// =============================================================================
// Positions: table on desktop, cards on mobile
// =============================================================================
function PositionsTable({ rows }: { rows: PositionRow[] }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <div className="text-xs text-slate-400 mb-2 font-mono">open positions</div>

      {/* mobile: card list */}
      <div className="md:hidden space-y-2">
        {rows.map((p) => {
          const dp = p.pair.includes("JPY") ? 3 : 5;
          const pnl = p.unrealised_gbp ?? 0;
          return (
            <div key={p.id} className="rounded border border-slate-800 p-3 bg-slate-950/40">
              <div className="flex items-baseline justify-between">
                <span className="font-mono text-sm">{p.pair}</span>
                <span className={`text-base font-mono ${SIGN_COLOR(pnl)}`}>
                  {pnl >= 0 ? "+" : ""}£{pnl.toFixed(2)}
                </span>
              </div>
              <div className="flex flex-wrap gap-x-3 gap-y-0.5 mt-1 text-[11px] font-mono text-slate-400">
                <span className={p.side === "LONG" ? "text-emerald-300" : "text-red-300"}>
                  {p.side}
                </span>
                <span>{p.units.toLocaleString()} units</span>
                <span>@ {p.entry_price.toFixed(dp)}</span>
                <span>SL {p.stop_loss?.toFixed(dp) ?? "—"}</span>
                <span>TP {p.take_profit?.toFixed(dp) ?? "—"}</span>
                <span className="text-slate-500">{ago(p.opened_at)}</span>
              </div>
            </div>
          );
        })}
        {rows.length === 0 && (
          <div className="text-xs text-slate-500 font-mono p-2">no open positions</div>
        )}
      </div>

      {/* desktop: table */}
      <table className="hidden md:table w-full text-xs">
        <thead className="text-slate-500">
          <tr>
            <th className="text-left p-1">pair</th>
            <th className="text-left p-1">side</th>
            <th className="text-right p-1">units</th>
            <th className="text-right p-1">entry</th>
            <th className="text-right p-1">SL</th>
            <th className="text-right p-1">TP</th>
            <th className="text-right p-1">P&L GBP</th>
            <th className="text-right p-1">age</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.id} className="border-t border-slate-800 font-mono">
              <td className="p-1">{p.pair}</td>
              <td className={`p-1 ${p.side === "LONG" ? "text-emerald-300" : "text-red-300"}`}>
                {p.side}
              </td>
              <td className="p-1 text-right">{p.units.toLocaleString()}</td>
              <td className="p-1 text-right">{p.entry_price.toFixed(p.pair.includes("JPY") ? 3 : 5)}</td>
              <td className="p-1 text-right">{p.stop_loss?.toFixed(p.pair.includes("JPY") ? 3 : 5) ?? "—"}</td>
              <td className="p-1 text-right">{p.take_profit?.toFixed(p.pair.includes("JPY") ? 3 : 5) ?? "—"}</td>
              <td className={`p-1 text-right ${SIGN_COLOR(p.unrealised_gbp ?? 0)}`}>
                {p.unrealised_gbp != null ? p.unrealised_gbp.toFixed(2) : "—"}
              </td>
              <td className="p-1 text-right text-slate-500">{ago(p.opened_at)}</td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr>
              <td className="p-2 text-slate-500 font-mono" colSpan={8}>
                no open positions
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

// =============================================================================
// Today's decision breakdown — stacked bar by pair
// =============================================================================
function DecisionBreakdown({
  byPair,
}: {
  byPair: Record<string, Record<string, number>>;
}) {
  const data = Object.entries(byPair)
    .map(([pair, counts]) => ({
      pair,
      OPEN: counts.OPEN || 0,
      CLOSE: counts.CLOSE || 0,
      HOLD: counts.HOLD || 0,
      REJECT: counts.REJECT || 0,
    }))
    .sort((a, b) => a.pair.localeCompare(b.pair));
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <div className="text-xs text-slate-400 mb-2 font-mono">decisions today by pair</div>
      <div style={{ width: "100%", height: 200 }}>
        <ResponsiveContainer>
          <BarChart data={data}>
            <CartesianGrid stroke="#1e293b" strokeDasharray="2 2" />
            <XAxis dataKey="pair" stroke="#64748b" fontSize={10} />
            <YAxis stroke="#64748b" fontSize={10} />
            <Tooltip
              contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 11 }}
            />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {["OPEN", "CLOSE", "HOLD", "REJECT"].map((k) => (
              <Bar key={k} dataKey={k} stackId="a" fill={OUTCOME_COLOR[k]}>
                {data.map((_, i) => (
                  <Cell key={i} />
                ))}
              </Bar>
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// =============================================================================
// Recent decisions feed — now shows the risk_reason chip on REJECTs
// =============================================================================
const REASON_SHORT: Record<string, string> = {
  confidence_below_min: "low conf",
  position_already_open: "already open",
  opposite_low_confidence: "weak flip",
  close_on_flip: "flipped",
  max_positions_reached: "max pos",
  drawdown_halt: "DD halt",
  kill_switch_active: "kill",
  missing_price_or_atr: "no price",
};

function RecentDecisions() {
  const { data } = usePolling(
    () => fetch("/api/v1/decisions").then((r) => r.json()) as Promise<any[]>,
    5000,
  );
  const rows = (data || []).slice(0, 30);
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <div className="text-xs text-slate-400 mb-2 font-mono">recent decisions</div>
      <div className="space-y-0.5 max-h-80 overflow-auto">
        {rows.map((d) => (
          <a
            key={d.id}
            href={`/decisions?focus=${d.id}`}
            className="block text-xs flex gap-2 items-baseline hover:bg-slate-800/50 px-1 py-1 rounded"
          >
            <span className="text-slate-500 num w-16">
              {new Date(d.ts).toLocaleTimeString()}
            </span>
            <span className="num w-20">{d.pair}</span>
            <span
              className="px-1.5 rounded text-[10px] uppercase font-semibold"
              style={{
                color: OUTCOME_COLOR[d.outcome],
                background: `${OUTCOME_COLOR[d.outcome]}22`,
              }}
            >
              {d.outcome}
            </span>
            {d.risk_reason && REASON_SHORT[d.risk_reason] && (
              <span
                className="px-1.5 rounded text-[10px] uppercase border border-slate-700 text-amber-300 bg-amber-950/30"
                title={d.risk_reason}
              >
                {REASON_SHORT[d.risk_reason]}
              </span>
            )}
            {d.side && (
              <span className={`text-[10px] ${d.side === "LONG" ? "text-emerald-300" : "text-red-300"}`}>
                {d.side}
              </span>
            )}
            {d.confidence != null && (
              <span className="text-[10px] text-slate-400 num w-12">{(d.confidence * 100).toFixed(0)}%</span>
            )}
            <span className="text-slate-500 truncate flex-1">{d.rationale}</span>
          </a>
        ))}
      </div>
    </div>
  );
}

// =============================================================================
// "Today's rejects" mini-panel — the per-reason breakdown at-a-glance
// =============================================================================
function RejectReasonsToday({ d }: { d: DashboardPayload }) {
  const reasons = Object.entries(d.decisions_breakdown.by_reason || {})
    .sort(([, a], [, b]) => (b as number) - (a as number));
  const total = reasons.reduce((s, [, n]) => s + (n as number), 0);
  if (total === 0) return null;
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <div className="text-xs text-slate-400 mb-2 font-mono">
        why rejected today · <span className="text-slate-500">{total.toLocaleString()} total</span>
      </div>
      <div className="space-y-1">
        {reasons.map(([reason, n]) => {
          const pct = ((n as number) / total) * 100;
          return (
            <div key={reason} className="text-[12px]">
              <div className="flex justify-between">
                <span className="text-amber-300 num">{REASON_SHORT[reason] || reason}</span>
                <span className="text-slate-400 num">{(n as number).toLocaleString()} · {pct.toFixed(0)}%</span>
              </div>
              <div className="h-1 bg-slate-800 rounded overflow-hidden mt-0.5">
                <div className="h-1 bg-red-500/70" style={{ width: `${pct}%` }} />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// =============================================================================
// main page
// =============================================================================
export default function Dashboard() {
  const { data, error } = usePolling(
    () => fetch("/api/v1/dashboard").then((r) => r.json()) as Promise<DashboardPayload>,
    5000,
  );
  const [drawer, setDrawer] = useState<DrawerId | null>(null);
  const [pairDrawer, setPairDrawer] = useState<string | null>(null);
  // Re-render every 10s for "Xs ago" labels
  const [, setTick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setTick((x) => x + 1), 10_000);
    return () => clearInterval(t);
  }, []);

  if (error) {
    return <div className="text-xs text-red-400 font-mono">dashboard error: {error}</div>;
  }
  if (!data) {
    return <div className="text-xs text-slate-500 font-mono">loading…</div>;
  }

  const eq = data.kpi.equity;
  const pos = data.kpi.positions;
  const dec = data.kpi.decisions_today;
  const hb = data.kpi.heartbeat;
  const equityTone: "up" | "down" | "neutral" =
    eq.delta_24h_gbp > 0 ? "up" : eq.delta_24h_gbp < 0 ? "down" : "neutral";
  const openPnlTone: "up" | "down" | "neutral" =
    eq.open_pnl_gbp > 0 ? "up" : eq.open_pnl_gbp < 0 ? "down" : "neutral";
  const heartTone: "up" | "warn" | "alarm" =
    hb.healthy ? "up" : (hb.seconds_since_tick ?? 9e9) > 600 ? "alarm" : "warn";

  const startCapital = Number(data.risk.limits["starting_capital_gbp"]) || 100000;

  return (
    <div className="space-y-5">
      {/* ----- KPI row (each tile click opens a drawer) ----- */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        <TileButton onClick={() => setDrawer("equity")}>
          <KpiTile
            label="equity"
            tone="equity"
            value={GBP(eq.equity_gbp)}
            sub={
              <span className={SIGN_COLOR(eq.delta_24h_gbp)}>
                {eq.delta_24h_gbp >= 0 ? "+" : ""}
                £{eq.delta_24h_gbp.toFixed(2)} ({PCT(eq.delta_24h_pct)}) 24h
              </span>
            }
          />
        </TileButton>
        <TileButton onClick={() => setDrawer("pnl")}>
          <KpiTile
            label="open P&L"
            tone={eq.open_pnl_gbp >= 0 ? "pnl_up" : "pnl_dn"}
            value={
              <>
                {eq.open_pnl_gbp >= 0 ? "+" : ""}£{eq.open_pnl_gbp.toFixed(2)}
              </>
            }
            sub={`cash ${GBP(eq.cash_gbp)}`}
          />
        </TileButton>
        <TileButton onClick={() => setDrawer("positions")}>
          <KpiTile
            label="open positions"
            tone="positions"
            value={pos.open_count}
            sub={
              pos.open_pairs.length
                ? <span className="num">{pos.open_pairs.join(" · ")}</span>
                : <span className="text-slate-500">none</span>
            }
          />
        </TileButton>
        <TileButton onClick={() => setDrawer("decisions")}>
          <KpiTile
            label="decisions today"
            tone="decisions"
            value={dec.total.toLocaleString()}
            sub={
              <span className="text-[11px] num">
                <span className="text-emerald-300">OPEN {dec.by_outcome.OPEN || 0}</span>
                {" · "}
                <span className="text-amber-300">CLOSE {dec.by_outcome.CLOSE || 0}</span>
                {" · "}
                <span className="text-slate-400">HOLD {dec.by_outcome.HOLD || 0}</span>
                {" · "}
                <span className="text-red-300">REJ {dec.by_outcome.REJECT || 0}</span>
              </span>
            }
          />
        </TileButton>
        <TileButton onClick={() => setDrawer("mode")}>
          <KpiTile
            label="mode"
            tone={data.mode.agent_mode === "autonomous" ? "mode_auto" : "mode_super"}
            value={data.mode.agent_mode}
            sub={
              <span className="text-[11px]">
                signal:{" "}
                <span
                  className={
                    data.mode.signal_mode === "baseline_ai"
                      ? "text-purple-300"
                      : "text-slate-400"
                  }
                >
                  {data.mode.signal_mode}
                </span>
              </span>
            }
            accent={
              data.risk.kill_switch.active ? (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-red-900/50 text-red-300 border border-red-700">
                  KILL
                </span>
              ) : undefined
            }
          />
        </TileButton>
        <TileButton onClick={() => setDrawer("heartbeat")}>
          <KpiTile
            label="heartbeat"
            tone={hb.healthy ? "healthy" : "alarm"}
            value={hb.healthy ? "OK" : "STALE"}
            sub={
              <span className="text-[11px] num">
                tick {hb.seconds_since_tick != null ? `${Math.round(hb.seconds_since_tick)}s` : "—"} ago
              </span>
            }
          />
        </TileButton>
      </div>

      {/* ----- per-pair signal heatmap ----- */}
      <SignalGrid signals={data.signals} onPick={setPairDrawer} />

      {/* ----- main row ----- */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 space-y-4">
          <EquityChart rows={data.equity_curve} startCapital={startCapital} />
          <PositionsTable rows={data.positions} />
          <DecisionBreakdown byPair={data.decisions_breakdown.by_pair} />
        </div>
        <div className="space-y-4">
          <RiskGauges d={data} />
          <RejectReasonsToday d={data} />
          <RecentDecisions />
        </div>
      </div>

      {/* footer meta */}
      <div className="text-[10px] text-slate-600 font-mono text-right">
        last fetch {new Date(data.ts).toLocaleTimeString()} · payload updated{" "}
        {ago(eq.last_ts)}
      </div>

      {/* drawer overlay — tile click target */}
      {drawer && (() => {
        const c = tileContent(drawer, data as unknown as Parameters<typeof tileContent>[1]);
        return (
          <Drawer open onClose={() => setDrawer(null)} title={c.title} subtitle={c.subtitle} explain={c.explain}>
            {c.body}
          </Drawer>
        );
      })()}

      {/* per-pair drawer — signal grid click target */}
      {pairDrawer && (() => {
        const s = data.signals.find((x) => x.pair === pairDrawer);
        const score = s?.components?.final_score ?? (s ? 2 * (s.prob_up - 0.5) : 0);
        const dir = score > 0 ? "LONG" : score < 0 ? "SHORT" : "FLAT";
        return (
          <Drawer
            open
            onClose={() => setPairDrawer(null)}
            title={pairDrawer}
            subtitle={
              s
                ? `${dir} · prob_up ${(s.prob_up * 100).toFixed(1)}% · conf ${(s.confidence * 100).toFixed(1)}%`
                : null
            }
            explain={pairExplain}
          >
            <PairDrawerContent
              pair={pairDrawer}
              d={data as unknown as Parameters<typeof tileContent>[1]}
            />
          </Drawer>
        );
      })()}
    </div>
  );
}

function TileButton({ children, onClick }: { children: React.ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="text-left transition-transform hover:scale-[1.015] active:scale-[0.995] focus:outline-none focus:ring-2 focus:ring-emerald-500/40 rounded-xl"
      aria-label="open drawer"
    >
      {children}
    </button>
  );
}
