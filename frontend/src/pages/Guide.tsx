import { Link } from "react-router-dom";
import { useEffect, useState } from "react";
import { usePolling } from "../hooks/usePolling";

type OvernightSummary = {
  overall: "ok" | "info" | "warning" | "critical";
  summary: string;
  finished_at: string;
  duration_s: number;
  check_counts: Record<string, number>;
};

type GuideSnap = {
  ts: string;
  kpi: {
    equity: { equity_gbp: number | null; open_pnl_gbp: number; delta_24h_pct: number; delta_24h_gbp: number };
    positions: { open_count: number; open_pairs: string[] };
    decisions_today: { total: number; by_outcome: Record<string, number> };
    heartbeat: { seconds_since_tick: number | null; healthy: boolean };
  };
  mode: { agent_mode: string; signal_mode: string };
  risk: {
    drawdown: { state: string; daily_dd_pct: number; monthly_dd_pct: number };
    kill_switch: { active: boolean };
  };
  overnight: OvernightSummary | null;
};

// =============================================================================
// reusable bits
// =============================================================================
function Section({
  id,
  title,
  children,
}: {
  id?: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} className="space-y-3 scroll-mt-24">
      <h2 className="text-xl sm:text-2xl font-semibold text-emerald-300 border-b border-slate-800 pb-2">
        {title}
      </h2>
      <div className="text-[15px] text-slate-300 space-y-4 leading-relaxed">{children}</div>
    </section>
  );
}

function Callout({
  tone,
  title,
  children,
}: {
  tone: "info" | "good" | "warn" | "bad";
  title?: string;
  children: React.ReactNode;
}) {
  const styles = {
    info: "border-slate-700 bg-slate-900/60 text-slate-300",
    good: "border-emerald-700 bg-emerald-950/30 text-emerald-100",
    warn: "border-amber-700 bg-amber-950/30 text-amber-100",
    bad:  "border-red-700 bg-red-950/30 text-red-100",
  }[tone];
  return (
    <div className={`rounded border ${styles} px-3 py-2 text-[13px]`}>
      {title && <div className="font-mono text-xs mb-1 opacity-80">{title}</div>}
      <div>{children}</div>
    </div>
  );
}

function Kbd({ children }: { children: React.ReactNode }) {
  return (
    <code className="px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-emerald-300 font-mono text-[12px]">
      {children}
    </code>
  );
}

function Q({ children, className }: { children: React.ReactNode; className?: string }) {
  return <span className={`font-mono ${className ?? "text-emerald-300"}`}>{children}</span>;
}

// =============================================================================
// hero snapshot — "what's happening right now"
// =============================================================================
function HeroSnapshot() {
  const { data } = usePolling(
    () => fetch("/api/v1/dashboard").then((r) => r.json()) as Promise<GuideSnap>,
    10_000,
  );
  // tick re-render for "Xs ago"
  const [, setT] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setT((x) => x + 1), 10_000);
    return () => clearInterval(id);
  }, []);

  if (!data) {
    return <div className="text-xs text-slate-500 font-mono">loading live snapshot…</div>;
  }

  const eq = data.kpi.equity;
  const hb = data.kpi.heartbeat;
  const dec = data.kpi.decisions_today;
  const heartColor = hb.healthy ? "text-emerald-300" : "text-red-300";
  const modeColor = data.mode.agent_mode === "autonomous" ? "text-emerald-300" : "text-amber-300";
  const overColor =
    data.overnight?.overall === "ok" ? "text-emerald-300"
      : data.overnight?.overall === "warning" ? "text-amber-300"
      : data.overnight?.overall === "critical" ? "text-red-300"
      : "text-slate-400";

  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-4 grid grid-cols-2 md:grid-cols-4 gap-3">
      <div>
        <div className="text-[10px] uppercase text-slate-500 font-mono">live equity</div>
        <div className="text-xl font-mono">
          £{eq.equity_gbp?.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) ?? "—"}
        </div>
        <div className={`text-[11px] font-mono ${eq.delta_24h_gbp >= 0 ? "text-emerald-300" : "text-red-300"}`}>
          {eq.delta_24h_gbp >= 0 ? "+" : ""}{eq.delta_24h_gbp.toFixed(2)} ({(eq.delta_24h_pct * 100).toFixed(2)}%) 24h
        </div>
      </div>
      <div>
        <div className="text-[10px] uppercase text-slate-500 font-mono">mode · signal</div>
        <div className={`text-lg font-mono ${modeColor}`}>{data.mode.agent_mode}</div>
        <div className="text-[11px] font-mono text-purple-300">{data.mode.signal_mode}</div>
      </div>
      <div>
        <div className="text-[10px] uppercase text-slate-500 font-mono">positions</div>
        <div className="text-xl font-mono">{data.kpi.positions.open_count}</div>
        <div className="text-[11px] font-mono text-slate-400">
          {data.kpi.positions.open_pairs.join(" · ") || "flat"}
        </div>
      </div>
      <div>
        <div className="text-[10px] uppercase text-slate-500 font-mono">heartbeat</div>
        <div className={`text-lg font-mono ${heartColor}`}>{hb.healthy ? "healthy" : "stale"}</div>
        <div className="text-[11px] font-mono text-slate-400">
          last tick {hb.seconds_since_tick != null ? `${Math.round(hb.seconds_since_tick)}s ago` : "—"}
        </div>
      </div>
      <div>
        <div className="text-[10px] uppercase text-slate-500 font-mono">today</div>
        <div className="text-lg font-mono">{dec.total} decisions</div>
        <div className="text-[11px] font-mono text-slate-400">
          <span className="text-emerald-300">OPEN {dec.by_outcome.OPEN || 0}</span>{" · "}
          <span className="text-amber-300">CLOSE {dec.by_outcome.CLOSE || 0}</span>{" · "}
          <span className="text-slate-400">HOLD {dec.by_outcome.HOLD || 0}</span>{" · "}
          <span className="text-red-300">REJ {dec.by_outcome.REJECT || 0}</span>
        </div>
      </div>
      <div>
        <div className="text-[10px] uppercase text-slate-500 font-mono">drawdown</div>
        <div className="text-lg font-mono">{data.risk.drawdown.state}</div>
        <div className="text-[11px] font-mono text-slate-400">
          daily {(data.risk.drawdown.daily_dd_pct * 100).toFixed(2)}% · monthly {(data.risk.drawdown.monthly_dd_pct * 100).toFixed(2)}%
        </div>
      </div>
      <div>
        <div className="text-[10px] uppercase text-slate-500 font-mono">kill switch</div>
        <div className={`text-lg font-mono ${data.risk.kill_switch.active ? "text-red-300" : "text-emerald-300"}`}>
          {data.risk.kill_switch.active ? "ACTIVE" : "off"}
        </div>
        <div className="text-[11px] font-mono text-slate-500">
          {data.risk.kill_switch.active ? "trading paused" : "trades flow normally"}
        </div>
      </div>
      <div>
        <div className="text-[10px] uppercase text-slate-500 font-mono">overnight check</div>
        <div className={`text-lg font-mono ${overColor}`}>
          {data.overnight?.overall ?? "not run yet"}
        </div>
        <div className="text-[11px] font-mono text-slate-400">
          {data.overnight ? data.overnight.summary : "first run scheduled 03:00 UTC"}
        </div>
      </div>
    </div>
  );
}

// =============================================================================
// the actual guide content
// =============================================================================
export default function Guide() {
  return (
    <div className="space-y-8 max-w-5xl">
      <header className="space-y-3">
        <h1 className="text-3xl sm:text-4xl font-bold tracking-tight">
          <span className="text-emerald-400">fx</span>-agent
          <span className="text-slate-500 font-normal ml-3 text-xl sm:text-2xl">
            operator's guide
          </span>
        </h1>
        <p className="text-base text-slate-300 leading-relaxed max-w-3xl">
          An autonomous FX paper-trading agent. Real prices via OANDA practice,
          virtual <span className="num font-semibold">£100,000</span> starting
          capital, base currency GBP. This page orients you to what's
          happening on its own, what the numbers mean, and when to pay
          attention.
        </p>
      </header>

      <HeroSnapshot />

      <nav className="text-xs text-slate-500 font-mono flex flex-wrap gap-2">
        Jump to:
        <a href="#what" className="hover:text-emerald-300">what</a>·
        <a href="#how" className="hover:text-emerald-300">how it works</a>·
        <a href="#when" className="hover:text-emerald-300">when decisions happen</a>·
        <a href="#dash" className="hover:text-emerald-300">reading the dashboard</a>·
        <a href="#signals" className="hover:text-emerald-300">per-pair signals</a>·
        <a href="#outcomes" className="hover:text-emerald-300">decision outcomes</a>·
        <a href="#normal" className="hover:text-emerald-300">what's normal</a>·
        <a href="#worry" className="hover:text-emerald-300">what's worrying</a>·
        <a href="#act" className="hover:text-emerald-300">how to act</a>·
        <a href="#more" className="hover:text-emerald-300">more</a>
      </nav>

      {/* -------------------------------------------------------------- */}
      <Section id="what" title="what is happening">
        <p>
          A pipeline of five small agents — Calendar, Communications, Signal,
          Risk, Execution — runs every <Q>60 seconds</Q>, 24/7, for the seven
          major USD pairs (EUR_USD, GBP_USD, USD_JPY, USD_CHF, USD_CAD, AUD_USD,
          NZD_USD). Each tick, each pair, the agents collectively decide:{" "}
          <Q>open a new position</Q>, <Q>close an existing one</Q>,{" "}
          <Q>hold</Q>, or <Q>reject</Q>. In <Q>autonomous</Q> mode, OPEN and
          CLOSE decisions are submitted to OANDA practice automatically.
        </p>
        <p>
          The signal source is <Q className="text-purple-300">baseline+ai</Q> —
          a no-AI <em>carry + trend</em> baseline (the classical FX edges)
          modulated by a walk-forward-retrained LightGBM+MLP+isotonic
          ensemble and central-bank stance extracted from statements by a
          local Ollama LLM. The validation backtest (Sharpe +0.19 net of
          spread+swap) is the reason this is the live signal.
        </p>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="how" title="how it works (each 60-second tick)">
        <ol className="list-decimal list-inside space-y-1 text-sm">
          <li>
            <Q>Calendar agent</Q> — pulls upcoming macro events for the pair's
            base and quote currencies. Used to dampen confidence ahead of
            high-impact prints.
          </li>
          <li>
            <Q>Communications agent</Q> — finds the most recent central-bank
            statement for each currency and reads its LLM-extracted{" "}
            <em>hawkishness</em> score.
          </li>
          <li>
            <Q>Signal agent</Q> — computes the live baseline+ai score, converts
            to <Q>prob_up</Q> and <Q>confidence</Q>.
          </li>
          <li>
            <Q>Risk agent</Q> — gates and sizes:
            <ul className="list-disc list-inside ml-5 text-[13px] text-slate-400">
              <li>Refuses if confidence below the minimum (default <Kbd>0.55</Kbd>).</li>
              <li>Refuses if a same-side position already exists (no stacking).</li>
              <li>
                If an <em>opposite-side</em> signal has conviction, asks Execution
                to <Q>CLOSE</Q> the existing position.
              </li>
              <li>Otherwise sizes via <Q>1% of equity × stop-distance × pip-value</Q>, then halves if monthly DD ≥ 5%, blocks if daily DD ≥ 2% or monthly ≥ 10%.</li>
            </ul>
          </li>
          <li>
            <Q>Execution agent</Q> — in autonomous mode, submits the OANDA
            market order with stop and take-profit, or fires a close. In
            supervised mode, stages it as OPEN-pending for human approval.
          </li>
        </ol>
        <p className="text-[13px] text-slate-400">
          Every step writes its inputs/outputs to <Kbd>decision_steps</Kbd> with
          timing so you can audit any decision retroactively — see the{" "}
          <Link to="/decisions" className="text-emerald-300 hover:underline">
            Decisions
          </Link>{" "}
          page.
        </p>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="when" title="when decisions are made (the cadences)">
        <div className="overflow-x-auto">
          <table className="text-xs font-mono w-full">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left p-1">cadence</th>
                <th className="text-left p-1">when</th>
                <th className="text-left p-1">what runs</th>
              </tr>
            </thead>
            <tbody>
              <tr className="border-t border-slate-800">
                <td className="p-1">tick</td>
                <td className="p-1">every 60 s, 24/7</td>
                <td className="p-1">5-agent graph × 7 pairs → write decisions, equity tick</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">data refresh</td>
                <td className="p-1">22:15 UTC nightly</td>
                <td className="p-1">OANDA candles, FRED, COT, calendar, CB statements</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">features</td>
                <td className="p-1">22:30 UTC nightly</td>
                <td className="p-1">re-builds feature snapshots; invalidates the AI cache</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">RAG</td>
                <td className="p-1">23:00 UTC nightly</td>
                <td className="p-1">scrape & LLM-extract new central-bank statements</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">overnight check</td>
                <td className="p-1">03:00 UTC nightly</td>
                <td className="p-1">broker reconciliation, FRED divergence, drawdown audit</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">retrain</td>
                <td className="p-1">23:30 UTC Sundays</td>
                <td className="p-1">LightGBM + PyTorch ensemble for all 7 pairs (MLflow)</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">watchdog</td>
                <td className="p-1">every 2 minutes</td>
                <td className="p-1">restarts loop/API/Vite if any died</td>
              </tr>
            </tbody>
          </table>
        </div>
        <Callout tone="info">
          The <strong>AI signal value is cached</strong> by{" "}
          <Kbd>(pair, latest_feature_ts)</Kbd>. That's why prob_up &amp; confidence look
          identical on every tick within a day — they only change at
          22:30 UTC when fresh feature bars land. Trading on stale signals
          would otherwise burn spread for nothing.
        </Callout>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="dash" title="reading the dashboard">
        <p>
          The <Link to="/dashboard" className="text-emerald-300 hover:underline">dashboard</Link>{" "}
          refreshes every 5 seconds. The KPI tiles at the top:
        </p>
        <div className="overflow-x-auto">
          <table className="text-xs font-mono w-full">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left p-1">tile</th>
                <th className="text-left p-1">what the number means</th>
              </tr>
            </thead>
            <tbody>
              <tr className="border-t border-slate-800">
                <td className="p-1 align-top w-40">equity (GBP)</td>
                <td className="p-1">
                  Account NAV = cash + open P&amp;L, in GBP. The sub-line is the
                  24-hour delta — "+£12 (+0.01%)" means equity is £12 higher
                  than 24 h ago and that's 0.01% of yesterday's equity.
                </td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1 align-top">open P&amp;L</td>
                <td className="p-1">Unrealised £ on currently-held positions. Sub-line shows uninvested cash.</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1 align-top">open positions</td>
                <td className="p-1">Number of open positions and which pairs.</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1 align-top">decisions today</td>
                <td className="p-1">
                  Total decisions since UTC midnight. The sub-line splits them
                  by outcome (counts, not percentages).
                </td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1 align-top">mode · signal</td>
                <td className="p-1">
                  Execution mode (<Q>autonomous</Q> or <Q>supervised</Q>) and
                  signal source (<Q>baseline_ai</Q> or <Q>ensemble</Q>).
                </td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1 align-top">heartbeat</td>
                <td className="p-1">
                  "ok" = an equity tick was written within the last 3 minutes.
                  "stale" = something is wrong with the loop.
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          The <Q>risk gauges</Q> panel on the right shows:
        </p>
        <ul className="list-disc list-inside text-[13px] text-slate-400 space-y-1">
          <li>
            <Q>daily DD: X% / 2%</Q> — current daily drawdown / hard limit. At 2%
            the agent halts and refuses new opens until midnight UTC.
          </li>
          <li>
            <Q>monthly DD</Q> — month-to-date drawdown. At 5% it halves position
            sizing; at 10% it halts and requires manual re-enable.
          </li>
          <li>
            <Q>position slots: X / 7</Q> — open positions vs the global cap.
          </li>
        </ul>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="signals" title="per-pair signal cards (the heatmap)">
        <p>
          Each card on the dashboard is one pair. The background colour and
          opacity encode <Q>direction × confidence</Q> — green for long, red
          for short, intensity scales with conviction.
        </p>
        <div className="overflow-x-auto">
          <table className="text-xs font-mono w-full">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left p-1">label</th>
                <th className="text-left p-1">meaning</th>
              </tr>
            </thead>
            <tbody>
              <tr className="border-t border-slate-800">
                <td className="p-1 w-32">▲ XX%</td>
                <td className="p-1">
                  <Q>prob_up</Q> — the model's estimated probability the pair
                  closes up over the next bar. 50% = no view.
                </td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">conf XX%</td>
                <td className="p-1">
                  <Q>confidence</Q> = |prob_up − 0.5| × 2. 0% = no view; 100% =
                  certain. <strong>This is what the 0.55 gate compares against.</strong>
                </td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">score</td>
                <td className="p-1">Final overlay score in [−1, +1] after baseline + AI + stance. Sign drives prob_up; magnitude drives confidence.</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">baseline</td>
                <td className="p-1">Carry + trend contribution alone, in [−1, +1].</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">AI XX%</td>
                <td className="p-1">The ensemble's raw prob_up before the overlay logic kicks in.</td>
              </tr>
              <tr className="border-t border-slate-800">
                <td className="p-1">L / S badges</td>
                <td className="p-1">Open position count for that pair (long / short).</td>
              </tr>
            </tbody>
          </table>
        </div>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="outcomes" title="decision outcomes">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Callout tone="good" title="OPEN">
            A new position was placed. In autonomous mode, the broker order is
            already filled. Sub-text shows the side, units, and resulting risk
            in £.
          </Callout>
          <Callout tone="warn" title="CLOSE">
            An existing position was flattened because the signal flipped with
            conviction. Always autonomous (closing a losing position is the
            safe default — no approval needed).
          </Callout>
          <Callout tone="info" title="HOLD">
            No trade and no change. Common when the pair has neither a strong
            signal nor an existing position.
          </Callout>
          <Callout tone="bad" title="REJECT">
            The Risk agent refused the proposed trade. The reason is in the
            decision's rationale — usually <Q>confidence_below_min</Q> (the
            most common), <Q>position_already_open</Q> (we already hold it),
            <Q>max_positions_reached</Q>, <Q>drawdown_halt</Q>, or{" "}
            <Q>kill_switch_active</Q>.
          </Callout>
        </div>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="normal" title="what is NORMAL (don't panic)">
        <Callout tone="info" title="Most decisions are REJECT.">
          With <Kbd>min_signal_confidence = 0.55</Kbd> and 7 pairs, the agent
          ticks 7 × 1,440 = 10,080 times a day. Only pairs whose conviction
          clears 0.55 even get sized. Out of seven pairs, often only one or
          two show enough conviction at a given moment. <strong>A 99% reject
          rate is the gate working correctly</strong> — it means the AI isn't
          betting on noise.
        </Callout>
        <Callout tone="info" title="Same signal repeats every tick.">
          Until 22:30 UTC tonight the AI signal won't change, so you'll see the
          same prob_up/confidence on every per-pair row. That's the cache.
        </Callout>
        <Callout tone="info" title="USD_JPY may dominate the action.">
          The validation backtest showed USD_JPY had the strongest edge
          (Sharpe +0.83 trend alone). Don't be surprised if it's the only
          pair with a position.
        </Callout>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="worry" title="what's WORRYING (act)">
        <Callout tone="warn" title="Heartbeat says 'stale'.">
          The agent loop hasn't written an equity tick in &gt; 3 minutes. The
          watchdog cron restarts it within 2 minutes if it crashed; if it
          stays stale, check <Kbd>logs/fx-agent-loop.log</Kbd>.
        </Callout>
        <Callout tone="warn" title="Drawdown state is SOFT or HARD.">
          SOFT (5% monthly) → sizing is halved. HARD (10% monthly or 2% daily)
          → no new opens. HARD on the monthly clock requires manual
          re-enable: trip and reset the kill switch via the badge in the
          header.
        </Callout>
        <Callout tone="bad" title="Kill switch is ACTIVE.">
          All new trades are blocked. Existing positions remain open. Header
          shows a red <Q>KILL</Q> chip. Reset it from the header if intended.
        </Callout>
        <Callout tone="warn" title="Overnight check reports 'warning' or 'critical'.">
          The nightly 03:00 UTC diagnostic found drift between broker and DB,
          FRED divergence &gt; 50 bp, missing models, or broker disconnect.
          The full report is on the <Link to="/observability" className="underline">Observability</Link>{" "}
          page (and via <Kbd>fx health overnight</Kbd> on the CLI).
        </Callout>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="act" title="how to act">
        <ul className="list-disc list-inside text-sm space-y-1">
          <li>
            <strong>Pause everything</strong>: click the kill switch badge in the
            header. New trades stop instantly; existing positions remain (use
            OANDA UI or close-position API to flatten).
          </li>
          <li>
            <strong>Change risk limits live</strong>: <Link to="/settings" className="text-emerald-300 hover:underline">Settings</Link>{" "}
            page. Edits take effect on the next tick (no restart).
          </li>
          <li>
            <strong>Switch back to supervised</strong>: edit <Kbd>AGENT_MODE</Kbd>{" "}
            in <Kbd>.env</Kbd> and restart the loop. The watchdog will not
            override this.
          </li>
          <li>
            <strong>Run the overnight check on demand</strong>:{" "}
            <Kbd>fx health overnight</Kbd> in the shell, or POST to{" "}
            <Kbd>/api/v1/health/overnight/run</Kbd>.
          </li>
          <li>
            <strong>Audit any decision</strong>: open the{" "}
            <Link to="/decisions" className="text-emerald-300 hover:underline">Decisions</Link>{" "}
            page; every row expands to show the per-agent inputs, outputs,
            timing, and reasoning blobs.
          </li>
        </ul>
      </Section>

      {/* -------------------------------------------------------------- */}
      <Section id="more" title="more">
        <div className="grid grid-cols-2 md:grid-cols-3 gap-2 text-xs">
          <Link to="/dashboard" className="rounded border border-slate-800 bg-slate-900/40 p-3 hover:border-emerald-700">
            <div className="font-mono text-emerald-300">→ Dashboard</div>
            <div className="text-slate-400">Live KPIs, signal heatmap, positions, equity curve, risk gauges</div>
          </Link>
          <Link to="/decisions" className="rounded border border-slate-800 bg-slate-900/40 p-3 hover:border-emerald-700">
            <div className="font-mono text-emerald-300">→ Decisions</div>
            <div className="text-slate-400">Full audit trail; click any row for the reasoning chain</div>
          </Link>
          <Link to="/backtest" className="rounded border border-slate-800 bg-slate-900/40 p-3 hover:border-emerald-700">
            <div className="font-mono text-emerald-300">→ Backtest</div>
            <div className="text-slate-400">Walk-forward, carry / trend / baseline / baseline+ai side-by-side</div>
          </Link>
          <Link to="/research" className="rounded border border-slate-800 bg-slate-900/40 p-3 hover:border-emerald-700">
            <div className="font-mono text-emerald-300">→ Research</div>
            <div className="text-slate-400">Central-bank statements + RAG search of the FAISS index</div>
          </Link>
          <Link to="/observability" className="rounded border border-slate-800 bg-slate-900/40 p-3 hover:border-emerald-700">
            <div className="font-mono text-emerald-300">→ Observability</div>
            <div className="text-slate-400">Embedded Grafana — Prometheus + Loki views</div>
          </Link>
          <Link to="/pairs" className="rounded border border-slate-800 bg-slate-900/40 p-3 hover:border-emerald-700">
            <div className="font-mono text-emerald-300">→ Pairs</div>
            <div className="text-slate-400">Toggle which pairs the agent trades; add new ones</div>
          </Link>
        </div>
        <p className="text-[11px] text-slate-600 mt-3">
          Deep dive in <Kbd>docs/00-overview.md</Kbd> through{" "}
          <Kbd>docs/11-extending-it.md</Kbd>. Operational runbook in{" "}
          <Kbd>OPERATIONS.md</Kbd>.
        </p>
      </Section>
    </div>
  );
}
