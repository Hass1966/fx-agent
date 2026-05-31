/**
 * Drawer contents for each KPI tile. Each component takes the full
 * dashboard payload (already fetched in Dashboard.tsx) and renders the
 * detail view.
 */

import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { KV } from "./Drawer";
import { useEffect, useState, type ReactNode } from "react";

// =============================================================================
// shared payload type — only the fields each drawer touches
// =============================================================================
export type Payload = {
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
  positions: Array<{
    id: number;
    pair: string;
    side: string;
    units: number;
    entry_price: number;
    stop_loss: number | null;
    take_profit: number | null;
    opened_at: string;
    unrealised_gbp: number | null;
  }>;
  equity_curve: Array<{
    ts: string;
    equity_gbp: number;
    open_pnl_gbp: number;
    cash_gbp: number;
    drawdown_pct: number;
  }>;
  decisions_breakdown: {
    by_pair: Record<string, Record<string, number>>;
    by_hour: Record<string, Record<string, number>>;
    by_reason?: Record<string, number>;
    by_reason_by_pair?: Record<string, Record<string, number>>;
    near_misses?: Array<{ id: number; ts: string; pair: string; confidence: number | null }>;
  };
  risk: {
    drawdown: { state: string; daily_dd_pct: number; monthly_dd_pct: number };
    kill_switch: { active: boolean; triggered_at: string | null; reason: string | null };
    limits: Record<string, unknown>;
  };
  signals: Array<{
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
  }>;
  mode: { agent_mode: string; signal_mode: string };
  overnight?: {
    overall: string;
    summary: string;
    finished_at: string;
    check_counts: Record<string, number>;
  } | null;
};

const GBP = (v: number | null | undefined): string =>
  v == null
    ? "—"
    : `£${v.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const PCT = (v: number, fr = 2) => `${(v * 100).toFixed(fr)}%`;
const SIGN_TONE = (v: number): "good" | "bad" => (v >= 0 ? "good" : "bad");
const REJECT_LABELS: Record<string, string> = {
  confidence_below_min: "confidence below 0.55 gate",
  position_already_open: "same-side position already open",
  opposite_low_confidence: "opposite side but conviction too low",
  close_on_flip: "closed an existing position (signal flip)",
  max_positions_reached: "all 7 position slots full",
  drawdown_halt: "drawdown circuit breaker tripped",
  kill_switch_active: "kill switch active",
  missing_price_or_atr: "price or ATR not available",
};

// =============================================================================
// Equity drawer
// =============================================================================
export function EquityDrawerContent({ d }: { d: Payload }) {
  const eq = d.kpi.equity;
  const points = d.equity_curve.map((r) => ({
    ts: new Date(r.ts).getTime(),
    label: new Date(r.ts).toLocaleString(),
    equity: r.equity_gbp,
    open_pnl: r.open_pnl_gbp,
    cash: r.cash_gbp,
  }));
  const start = Number(d.risk.limits["starting_capital_gbp"]) || 100000;
  const peak = Math.max(...points.map((p) => p.equity), start);
  const trough = Math.min(...points.map((p) => p.equity), start);
  const best = points.reduce((b, p) => (p.equity > b.equity ? p : b), points[0]);
  const worst = points.reduce((w, p) => (p.equity < w.equity ? p : w), points[0]);

  return (
    <>
      <div className="grid grid-cols-2 gap-2">
        <KV k="equity now" v={GBP(eq.equity_gbp)} tone="good" />
        <KV k="cash" v={GBP(eq.cash_gbp)} />
        <KV k="open P&L" v={`${eq.open_pnl_gbp >= 0 ? "+" : ""}£${eq.open_pnl_gbp.toFixed(2)}`} tone={SIGN_TONE(eq.open_pnl_gbp)} />
        <KV k="vs 24h ago" v={`${eq.delta_24h_gbp >= 0 ? "+" : ""}£${eq.delta_24h_gbp.toFixed(2)} (${PCT(eq.delta_24h_pct)})`} tone={SIGN_TONE(eq.delta_24h_gbp)} />
        <KV k="peak (in series)" v={GBP(peak)} />
        <KV k="trough (in series)" v={GBP(trough)} />
        <KV k="drawdown (peak→now)" v={PCT(eq.drawdown_pct)} tone={eq.drawdown_pct > 0.05 ? "warn" : undefined} />
        <KV k="start capital" v={GBP(start)} />
      </div>

      <section>
        <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">equity curve</h3>
        <div style={{ width: "100%", height: 220 }}>
          <ResponsiveContainer>
            <AreaChart data={points}>
              <defs>
                <linearGradient id="eq-grad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#10b981" stopOpacity={0.7} />
                  <stop offset="95%" stopColor="#10b981" stopOpacity={0.05} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#1e293b" strokeDasharray="2 2" />
              <XAxis dataKey="label" hide />
              <YAxis stroke="#64748b" fontSize={10} domain={["auto", "auto"]} />
              <Tooltip
                contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 11 }}
                formatter={(v: number) => `£${v.toFixed(2)}`}
              />
              <Area type="monotone" dataKey="equity" stroke="#10b981" fill="url(#eq-grad)" strokeWidth={1.5} />
              <Area type="monotone" dataKey="open_pnl" stroke="#f59e0b" fill="none" strokeWidth={1} />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </section>

      {best && worst && (
        <section>
          <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">extremes in series</h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
            <div className="rounded border border-emerald-700/30 bg-emerald-950/20 p-2">
              <div className="text-slate-400">best tick</div>
              <div className="num text-emerald-200 text-base">{GBP(best.equity)}</div>
              <div className="text-slate-500">{best.label}</div>
            </div>
            <div className="rounded border border-red-700/30 bg-red-950/20 p-2">
              <div className="text-slate-400">worst tick</div>
              <div className="num text-red-200 text-base">{GBP(worst.equity)}</div>
              <div className="text-slate-500">{worst.label}</div>
            </div>
          </div>
        </section>
      )}
    </>
  );
}

export const equityExplain = (
  <>
    <p>
      <b>Equity</b> is your account NAV = cash + open P&L. It moves up when
      a position prints in your favour (the open P&L line moves with it).
    </p>
    <p>
      <b>vs 24h ago</b> is a simple delta — equity now minus equity at the
      same time yesterday. Useful for "did the agent gain or lose ground
      overnight".
    </p>
    <p>
      <b>Drawdown</b> is the distance from the peak of the visible series.
      Distinct from the daily/monthly drawdown counters in the Risk gauges
      panel — those reset daily and monthly respectively.
    </p>
  </>
);

// =============================================================================
// Positions drawer
// =============================================================================
export function PositionsDrawerContent({ d }: { d: Payload }) {
  const rows = d.positions;
  if (rows.length === 0) {
    return (
      <p className="text-sm text-slate-400">
        No open positions. The agent only opens new ones when signal confidence
        clears the 0.55 gate and no same-side position already exists for
        that pair.
      </p>
    );
  }
  return (
    <>
      <section className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <KV k="open positions" v={`${d.kpi.positions.open_count}`} />
        <KV
          k="total unrealised"
          v={`${d.kpi.positions.total_unrealised_gbp >= 0 ? "+" : ""}£${d.kpi.positions.total_unrealised_gbp.toFixed(2)}`}
          tone={SIGN_TONE(d.kpi.positions.total_unrealised_gbp)}
        />
      </section>

      <section className="space-y-3">
        {rows.map((p) => {
          const dp = p.pair.includes("JPY") ? 3 : 5;
          const pnl = p.unrealised_gbp ?? 0;
          const slDist = p.stop_loss != null ? Math.abs(p.entry_price - p.stop_loss) : null;
          const tpDist = p.take_profit != null ? Math.abs(p.entry_price - p.take_profit) : null;
          return (
            <div key={p.id} className="rounded-lg border border-slate-800 bg-slate-950/40 p-3 space-y-1">
              <div className="flex items-baseline justify-between">
                <div>
                  <span className="font-semibold">{p.pair}</span>
                  <span className={`ml-2 text-xs ${p.side === "LONG" ? "text-emerald-300" : "text-red-300"}`}>
                    {p.side}
                  </span>
                </div>
                <span className={`num text-base ${pnl >= 0 ? "text-emerald-200" : "text-red-200"}`}>
                  {pnl >= 0 ? "+" : ""}£{pnl.toFixed(2)}
                </span>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-3 gap-y-0.5 text-[12px] text-slate-400 num">
                <span>units {p.units.toLocaleString()}</span>
                <span>entry {p.entry_price.toFixed(dp)}</span>
                <span>opened {new Date(p.opened_at).toLocaleString()}</span>
                <span>
                  SL {p.stop_loss?.toFixed(dp) ?? "—"}
                  {slDist != null && ` (${(slDist / (p.pair.includes("JPY") ? 0.01 : 0.0001)).toFixed(0)}p)`}
                </span>
                <span>
                  TP {p.take_profit?.toFixed(dp) ?? "—"}
                  {tpDist != null && ` (${(tpDist / (p.pair.includes("JPY") ? 0.01 : 0.0001)).toFixed(0)}p)`}
                </span>
              </div>
            </div>
          );
        })}
      </section>
    </>
  );
}

export const positionsExplain = (
  <>
    <p>
      Each card is one position on the broker. "units" is the OANDA units
      (NOT GBP) — large numbers are normal because FX is leveraged.
    </p>
    <p>
      <b>SL/TP distance in pips</b> tells you how far price has to move
      before the trade stops out or takes profit.
    </p>
  </>
);

// =============================================================================
// Decisions drawer — also implements Q3 (reject reasons)
// =============================================================================
export function DecisionsDrawerContent({ d }: { d: Payload }) {
  const dec = d.kpi.decisions_today;
  const reasonRows = Object.entries(d.decisions_breakdown.by_reason || {})
    .sort(([, a], [, b]) => b - a);
  const totalRejects = reasonRows.reduce((s, [, n]) => s + n, 0) || 1;
  const nearMisses = d.decisions_breakdown.near_misses || [];
  const byPair = d.decisions_breakdown.by_pair;

  return (
    <>
      <section className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        <KV k="OPEN" v={dec.by_outcome.OPEN || 0} tone="good" />
        <KV k="CLOSE" v={dec.by_outcome.CLOSE || 0} tone="warn" />
        <KV k="HOLD" v={dec.by_outcome.HOLD || 0} />
        <KV k="REJECT" v={dec.by_outcome.REJECT || 0} tone="bad" />
      </section>

      <section>
        <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">
          why the agent rejected (today)
        </h3>
        {reasonRows.length === 0 ? (
          <p className="text-xs text-slate-500">No rejections yet today.</p>
        ) : (
          <div className="space-y-1">
            {reasonRows.map(([reason, n]) => {
              const pct = (n / totalRejects) * 100;
              return (
                <div key={reason} className="rounded border border-slate-800 bg-slate-900/40 p-2">
                  <div className="flex justify-between text-sm">
                    <span className="text-slate-200">
                      <span className="num text-slate-100">{n.toLocaleString()}</span>
                      {" "}
                      <span className="text-slate-500">×</span>{" "}
                      <code className="text-amber-300 text-xs">{reason}</code>
                    </span>
                    <span className="text-xs text-slate-400">{pct.toFixed(1)}%</span>
                  </div>
                  <div className="text-[12px] text-slate-400 mt-0.5">
                    {REJECT_LABELS[reason] ?? "—"}
                  </div>
                  <div className="h-1 bg-slate-800 rounded overflow-hidden mt-1">
                    <div className="h-1 bg-red-500/70" style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section>
        <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">
          near misses (confidence 0.45–0.55)
        </h3>
        {nearMisses.length === 0 ? (
          <p className="text-xs text-slate-500">
            No near-misses today — no pair came close to the 0.55 gate.
          </p>
        ) : (
          <div className="space-y-1">
            {nearMisses.map((m) => (
              <a
                key={m.id}
                href={`/decisions?focus=${m.id}`}
                className="block text-xs hover:bg-slate-800/40 rounded px-2 py-1 flex justify-between"
              >
                <span className="num">{m.pair}</span>
                <span className="num text-amber-300">
                  {m.confidence != null ? (m.confidence * 100).toFixed(1) : "—"}%
                </span>
                <span className="text-slate-500">{new Date(m.ts).toLocaleTimeString()}</span>
              </a>
            ))}
          </div>
        )}
      </section>

      <section>
        <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">
          per-pair outcome
        </h3>
        <div style={{ width: "100%", height: 180 }}>
          <ResponsiveContainer>
            <BarChart data={Object.entries(byPair).map(([pair, c]) => ({ pair, OPEN: c.OPEN || 0, CLOSE: c.CLOSE || 0, HOLD: c.HOLD || 0, REJECT: c.REJECT || 0 }))}>
              <CartesianGrid stroke="#1e293b" strokeDasharray="2 2" />
              <XAxis dataKey="pair" stroke="#64748b" fontSize={10} />
              <YAxis stroke="#64748b" fontSize={10} />
              <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 11 }} />
              {["OPEN", "CLOSE", "HOLD", "REJECT"].map((k, i) => (
                <Bar
                  key={k}
                  dataKey={k}
                  stackId="a"
                  fill={["#10b981", "#f59e0b", "#64748b", "#ef4444"][i]}
                >
                  {Object.keys(byPair).map((_, j) => <Cell key={j} />)}
                </Bar>
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>
    </>
  );
}

export const decisionsExplain = (
  <>
    <p>
      A <b>decision</b> is one tick × one pair. We tick every 60 s × 7 pairs
      = ~10,000 decisions per day. Most are REJECTs — that's the
      conservative confidence gate at 0.55 doing its job.
    </p>
    <p>
      <b>Reject reasons</b>:
    </p>
    <ul className="list-disc list-inside text-[13px] space-y-0.5">
      <li><code>confidence_below_min</code> — AI didn't reach 0.55 gate</li>
      <li><code>position_already_open</code> — same direction is already open; no stacking</li>
      <li><code>opposite_low_confidence</code> — opposite side but not strong enough to close current</li>
      <li><code>close_on_flip</code> — flipped existing position (rare)</li>
    </ul>
    <p>
      <b>Near misses</b> are decisions that would have traded if the gate were
      ~0.45 instead of 0.55. Watch this list: if a pair shows up often near
      0.54, the gate might be too tight for that pair.
    </p>
  </>
);

// =============================================================================
// Heartbeat drawer
// =============================================================================
export function HeartbeatDrawerContent({ d }: { d: Payload }) {
  const hb = d.kpi.heartbeat;
  return (
    <>
      <section className="grid grid-cols-2 gap-2">
        <KV k="status" v={hb.healthy ? "healthy" : "stale"} tone={hb.healthy ? "good" : "bad"} />
        <KV
          k="last equity tick"
          v={hb.seconds_since_tick != null ? `${Math.round(hb.seconds_since_tick)}s ago` : "—"}
        />
        <KV
          k="last decision"
          v={hb.seconds_since_decision != null ? `${Math.round(hb.seconds_since_decision)}s ago` : "—"}
        />
        <KV
          k="loop interval"
          v="60s"
        />
        <KV k="mode" v={d.mode.agent_mode} tone={d.mode.agent_mode === "autonomous" ? "good" : "warn"} mono={false} />
        <KV k="signal source" v={d.mode.signal_mode} mono={false} />
      </section>

      <section>
        <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">
          what to expect
        </h3>
        <ul className="text-[13px] text-slate-300 space-y-1 list-disc list-inside">
          <li>An equity tick lands every ~60s. &gt;180s = stale, &gt;600s = the watchdog will restart the loop.</li>
          <li>If you see "stale" for more than a few minutes, the cron watchdog should already be working on it.</li>
          <li>The mode (autonomous/supervised) and signal mode (baseline_ai/ensemble) are loaded from <code>.env</code> at loop start. To change either, edit env + restart the loop.</li>
        </ul>
      </section>

      {d.overnight && (
        <section>
          <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">
            last overnight check
          </h3>
          <KV k="overall" v={d.overnight.overall} tone={
            d.overnight.overall === "ok" ? "good"
            : d.overnight.overall === "critical" ? "bad"
            : "warn"
          } mono={false} />
          <KV k="ran at" v={new Date(d.overnight.finished_at).toLocaleString()} mono={false} />
          <KV k="summary" v={d.overnight.summary} mono={false} />
        </section>
      )}
    </>
  );
}

export const heartbeatExplain = (
  <>
    <p>
      The agent loop writes an equity row at the end of every 60 s tick.
      "seconds since tick" is the system's pulse — if it grows past 180 s
      something is wrong with the loop process.
    </p>
    <p>
      The watchdog cron checks every 2 minutes and restarts any dead
      process (loop / API / Vite), so a brief stale window is usually
      self-healed within 2-3 minutes.
    </p>
  </>
);

// =============================================================================
// Per-pair drawer — signal breakdown + hit rate + recent decisions
// =============================================================================
type PairDecision = {
  id: number;
  ts: string;
  outcome: string;
  side: string | null;
  confidence: number | null;
  rationale: string | null;
  risk_reason: string | null;
};

const COMP_WEIGHT: Record<string, string> = {
  carry: "interest-rate differential (long carry pays you to wait)",
  trend: "12-month price trend (positive = trending up)",
  baseline: "blended carry + trend score before AI overlay",
  ai_prob_up: "ML ensemble probability the pair closes up tomorrow",
  ai_confidence: "ML ensemble conviction (|2·p − 1|)",
  stance_base: "central-bank stance on the base currency (RAG)",
  stance_quote: "central-bank stance on the quote currency (RAG)",
  stance_diff: "stance_base − stance_quote — net rate bias from speeches",
  final_score: "final overlay score, signed [-1, +1]",
};

const REASON_LABEL: Record<string, string> = {
  confidence_below_min: "confidence below 0.55 gate",
  position_already_open: "same-side position already open",
  opposite_low_confidence: "opposite side, conviction too low",
  close_on_flip: "closed an existing position (signal flip)",
  max_positions_reached: "all 7 position slots full",
  drawdown_halt: "drawdown circuit breaker tripped",
  kill_switch_active: "kill switch active",
  missing_price_or_atr: "price or ATR not available",
};

function ComponentBar({ k, v }: { k: string; v: number }) {
  // Components are typically in [-1, +1] except probabilities in [0, 1]
  const isProb = k === "ai_prob_up";
  const pct = isProb ? Math.max(0, Math.min(1, v)) * 100 : Math.min(1, Math.abs(v)) * 100;
  const positive = isProb ? v >= 0.5 : v >= 0;
  const color = positive ? "bg-emerald-500/70" : "bg-red-500/70";
  return (
    <div className="text-[12px]">
      <div className="flex justify-between">
        <span className="text-slate-300 num">{k}</span>
        <span className="num text-slate-100">{isProb ? `${(v * 100).toFixed(1)}%` : v.toFixed(3)}</span>
      </div>
      <div className="h-1.5 bg-slate-800 rounded overflow-hidden mt-0.5">
        <div className={`h-1.5 ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <div className="text-[11px] text-slate-500 mt-0.5">{COMP_WEIGHT[k] ?? ""}</div>
    </div>
  );
}

export function PairDrawerContent({ pair, d }: { pair: string; d: Payload }) {
  const s = d.signals.find((r) => r.pair === pair);
  const positions = d.positions.filter((p) => p.pair === pair);
  const [decisions, setDecisions] = useState<PairDecision[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    fetch(`/api/v1/decisions?pair=${pair}&limit=20`)
      .then((r) => r.json())
      .then((j) => {
        if (alive) setDecisions(j);
      })
      .catch((e) => {
        if (alive) setError(String(e));
      });
    return () => {
      alive = false;
    };
  }, [pair]);

  if (!s) {
    return <p className="text-sm text-slate-400">No signal data for {pair}.</p>;
  }

  const score = s.components?.final_score ?? 2 * (s.prob_up - 0.5);
  const direction = score > 0 ? "LONG" : score < 0 ? "SHORT" : "FLAT";
  const passGate = s.confidence >= 0.55;
  const components = Object.entries(s.components || {})
    .filter(([k]) => !["signal_mode", "embargo_days"].includes(k))
    .sort(([a], [b]) => a.localeCompare(b));

  return (
    <>
      <section className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        <KV k="direction" v={direction} tone={direction === "LONG" ? "good" : direction === "SHORT" ? "bad" : undefined} mono={false} />
        <KV k="prob_up" v={`${(s.prob_up * 100).toFixed(1)}%`} />
        <KV k="confidence" v={`${(s.confidence * 100).toFixed(1)}%`} tone={passGate ? "good" : "warn"} />
        <KV k="score" v={(score >= 0 ? "+" : "") + score.toFixed(3)} tone={score >= 0 ? "good" : "bad"} />
      </section>

      <section>
        <div className="flex justify-between items-baseline mb-1">
          <h3 className="text-xs uppercase tracking-wider text-slate-500">signal gate</h3>
          <span className={`text-xs ${passGate ? "text-emerald-300" : "text-amber-300"}`}>
            {passGate ? "PASSES 0.55 gate" : "BELOW 0.55 gate"}
          </span>
        </div>
        <div className="h-2 bg-slate-800 rounded overflow-hidden relative">
          <div
            className={`h-2 ${passGate ? "bg-emerald-500/80" : "bg-amber-500/80"}`}
            style={{ width: `${Math.min(100, s.confidence * 100)}%` }}
          />
          <div className="absolute top-0 bottom-0 w-px bg-white/40" style={{ left: "55%" }} />
        </div>
        <div className="text-[11px] text-slate-500 mt-1">
          0.55 threshold marked with a tick. Below = REJECT, above = OPEN (subject to position checks).
        </div>
      </section>

      <section>
        <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">signal components</h3>
        {components.length === 0 ? (
          <p className="text-xs text-slate-500">No component breakdown yet — features may still be loading.</p>
        ) : (
          <div className="space-y-2.5">
            {components.map(([k, v]) => <ComponentBar key={k} k={k} v={v} />)}
          </div>
        )}
      </section>

      <section>
        <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">
          30-day hit rate
        </h3>
        {s.outcomes_30d && s.outcomes_30d > 0 && s.hit_rate_30d != null ? (
          <div className="flex items-baseline gap-3">
            <span className={`num text-3xl ${s.hit_rate_30d >= 0.5 ? "text-emerald-200" : "text-amber-200"}`}>
              {(s.hit_rate_30d * 100).toFixed(1)}%
            </span>
            <span className="text-xs text-slate-500">
              over {s.outcomes_30d.toLocaleString()} resolved predictions
            </span>
          </div>
        ) : (
          <p className="text-xs text-slate-500">
            Not enough resolved predictions yet — the daily outcome backfill is still warming up.
          </p>
        )}
      </section>

      {positions.length > 0 && (
        <section>
          <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">
            current position{positions.length > 1 ? "s" : ""}
          </h3>
          {positions.map((p) => {
            const dp = p.pair.includes("JPY") ? 3 : 5;
            return (
              <div key={p.id} className="rounded border border-slate-800 bg-slate-950/40 p-2 text-xs space-y-0.5">
                <div className="flex justify-between">
                  <span className={p.side === "LONG" ? "text-emerald-300" : "text-red-300"}>
                    {p.side} {p.units.toLocaleString()}
                  </span>
                  <span className={`num ${(p.unrealised_gbp ?? 0) >= 0 ? "text-emerald-200" : "text-red-200"}`}>
                    {(p.unrealised_gbp ?? 0) >= 0 ? "+" : ""}£{(p.unrealised_gbp ?? 0).toFixed(2)}
                  </span>
                </div>
                <div className="text-slate-400 num">
                  entry {p.entry_price.toFixed(dp)} · SL {p.stop_loss?.toFixed(dp) ?? "—"} · TP {p.take_profit?.toFixed(dp) ?? "—"}
                </div>
              </div>
            );
          })}
        </section>
      )}

      <section>
        <h3 className="text-xs uppercase tracking-wider text-slate-500 mb-2">recent decisions</h3>
        {error && <p className="text-xs text-red-400">failed to load: {error}</p>}
        {decisions == null && !error && <p className="text-xs text-slate-500">loading…</p>}
        {decisions && decisions.length === 0 && (
          <p className="text-xs text-slate-500">No recent decisions for {pair} — agent loop may be paused.</p>
        )}
        {decisions && decisions.length > 0 && (
          <div className="space-y-1 max-h-72 overflow-y-auto">
            {decisions.map((dec) => (
              <a
                key={dec.id}
                href={`/decisions?focus=${dec.id}`}
                className="block text-[12px] hover:bg-slate-800/40 rounded px-2 py-1 flex items-baseline gap-2"
              >
                <span className="text-slate-500 num w-16">{new Date(dec.ts).toLocaleTimeString()}</span>
                <span
                  className="px-1.5 rounded text-[10px] uppercase font-semibold"
                  style={{
                    color:
                      dec.outcome === "OPEN" ? "#10b981"
                      : dec.outcome === "CLOSE" ? "#f59e0b"
                      : dec.outcome === "REJECT" ? "#ef4444"
                      : "#64748b",
                    background:
                      dec.outcome === "OPEN" ? "#10b98122"
                      : dec.outcome === "CLOSE" ? "#f59e0b22"
                      : dec.outcome === "REJECT" ? "#ef444422"
                      : "#64748b22",
                  }}
                >
                  {dec.outcome}
                </span>
                {dec.confidence != null && (
                  <span className="num w-12 text-slate-400">{(dec.confidence * 100).toFixed(0)}%</span>
                )}
                <span className="text-slate-500 truncate flex-1">
                  {dec.risk_reason ? REASON_LABEL[dec.risk_reason] ?? dec.risk_reason : dec.rationale ?? ""}
                </span>
              </a>
            ))}
          </div>
        )}
      </section>
    </>
  );
}

export const pairExplain = (
  <>
    <p>
      Each pair shows the live overlay signal broken into its parts.
      The agent multiplies the <b>baseline</b> (carry + trend) by an
      <b> AI modulation</b> factor derived from the ensemble probability
      and tilts it with the <b>central-bank stance</b> from RAG.
    </p>
    <p>
      <b>The 0.55 gate</b> is the only thing standing between a signal and
      a trade. Pairs that sit at 0.40–0.55 for long stretches are
      candidates for closer inspection — they're "almost trades".
    </p>
    <p>
      <b>30-day hit rate</b> comes from <code>prediction_outcomes</code> —
      every prediction older than a day gets resolved against the next
      day's bar. ≥50% = the model has a per-pair edge.
    </p>
  </>
);

// =============================================================================
// Tile → drawer mapping helper
// =============================================================================
export type DrawerId = "equity" | "pnl" | "positions" | "decisions" | "mode" | "heartbeat";

export function tileContent(id: DrawerId, d: Payload): {
  title: string;
  subtitle: ReactNode;
  body: ReactNode;
  explain: ReactNode;
} {
  switch (id) {
    case "equity":
    case "pnl":
      return {
        title: id === "equity" ? "Equity" : "Open P&L",
        subtitle: id === "equity" ? GBP(d.kpi.equity.equity_gbp) : `${d.kpi.equity.open_pnl_gbp >= 0 ? "+" : ""}£${d.kpi.equity.open_pnl_gbp.toFixed(2)}`,
        body: <EquityDrawerContent d={d} />,
        explain: equityExplain,
      };
    case "positions":
      return {
        title: "Open positions",
        subtitle: `${d.kpi.positions.open_count} open · ${d.kpi.positions.open_pairs.join(" · ") || "flat"}`,
        body: <PositionsDrawerContent d={d} />,
        explain: positionsExplain,
      };
    case "decisions":
      return {
        title: "Decisions today",
        subtitle: `${d.kpi.decisions_today.total.toLocaleString()} total · OPEN ${d.kpi.decisions_today.by_outcome.OPEN || 0} · REJECT ${d.kpi.decisions_today.by_outcome.REJECT || 0}`,
        body: <DecisionsDrawerContent d={d} />,
        explain: decisionsExplain,
      };
    case "mode":
    case "heartbeat":
      return {
        title: id === "heartbeat" ? "Heartbeat & runtime" : "Mode & signal",
        subtitle: `${d.mode.agent_mode} · ${d.mode.signal_mode}`,
        body: <HeartbeatDrawerContent d={d} />,
        explain: heartbeatExplain,
      };
  }
}
