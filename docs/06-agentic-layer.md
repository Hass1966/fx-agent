# 06 — Agentic Layer (LangGraph)

The agentic layer is intentionally **simple in shape, rich in audit**.
Linear graph; conditional logic embedded in the nodes; every step
persisted with inputs, outputs, and reasoning.

```
calendar → communications → signal → risk → execution
```

No back-edges. No supervisor agent. The state object carries information
forward; each agent reads what it needs and writes what it computed.

## `state.py` — the shared state

```python
class AgentState(TypedDict, total=False):
    tick_id: str
    pair: str
    ts: datetime
    mode: str

    upcoming_high_impact: list[dict[str, Any]]
    last_surprise: dict[str, Any] | None

    cb_stance: dict[str, float]
    cb_evidence: list[dict[str, Any]]

    prob_up: float
    confidence: float
    expected_return: float | None
    feature_attribution: dict[str, float]
    model_id: int | None

    risk_ok: bool
    risk_reason: str
    side: str | None
    units: int | None
    stop_loss_price: float | None
    take_profit_price: float | None
    risk_gbp: float | None
    sizing_multiplier: float

    executed: bool
    outcome: str
    order_id: int | None
    rationale: str

    decision_id: int | None
    step_traces: list[dict[str, Any]]
    errors: list[str]
```

`TypedDict` with `total=False` lets us populate fields incrementally —
each agent fills in its keys; later agents read what's there.

`decision_id` is the foreign key into `decisions`. It's set once at the
start of the tick (`reasoning_log.create_decision`) and every agent
writes to `decision_steps` keyed by it.

## `reasoning_log.py`

Four helpers for the audit chain:

```python
async def create_decision(*, pair, mode, ts=None) -> int:
    # writes a HOLD-default decision; returns id
async def write_step(*, decision_id, agent, started_at, finished_at, inputs, outputs, error) -> int:
    # one row per agent step
async def write_reasoning(*, decision_id, step_id, kind, payload) -> None:
    # heavyweight blobs (LLM completions, RAG hits)
async def finalise_decision(*, decision_id, outcome, side, confidence, rationale, ...) -> None:
    # set the final outcome at end of tick
```

Why a separate `reasoning_log` table from `decision_steps`? Reasoning
blobs (LLM raw responses, RAG hit lists) can be large. Keeping them in
their own table means the Decisions list view in the UI doesn't pull
megabytes of LLM JSON for every row.

## `calendar_agent.py`

The simplest agent — pulls upcoming macro events for the pair's two
currencies:

```python
async def calendar_node(state: AgentState) -> AgentState:
    started_at = datetime.now(tz=timezone.utc)
    pair = state["pair"]
    base = PAIR_BASE_CCY[pair]
    quote = PAIR_QUOTE_CCY[pair]
    horizon_end = started_at + timedelta(days=3)
    upcoming = []
    last_surprise = None
    async with get_session() as session:
        rows = (await session.execute(
            select(MacroEvent)
            .where(MacroEvent.currency.in_((base, quote)),
                   MacroEvent.ts >= started_at,
                   MacroEvent.ts <= horizon_end)
            .order_by(MacroEvent.ts.asc())
            .limit(15)
        )).scalars().all()
        upcoming = [...]
        last = await session.scalar(
            select(MacroEvent).where(...).order_by(MacroEvent.ts.desc()).limit(1)
        )
        ...
    ...
    state["upcoming_high_impact"] = upcoming
    state["last_surprise"] = last_surprise
    if state.get("decision_id") is not None:
        await write_step(...)
    return state
```

Three things every agent does:

1. Read the relevant slice of the state.
2. Do its work (here, a DB read).
3. Write its outputs into the state *and* into `decision_steps`.

The duplicate write — state and DB — is on purpose. State is for the
next agent in the same tick. DB is for forever, for the UI, for audit.

## `communications_agent.py`

Pulls the latest extracted stance per relevant CB + RAG evidence:

```python
async def communications_node(state):
    pair = state["pair"]
    base = PAIR_BASE_CCY[pair]
    quote = PAIR_QUOTE_CCY[pair]
    stance: dict[str, float] = {}
    evidence: list[dict] = []
    for ccy in (base, quote):
        bank = CCY_TO_BANK.get(ccy)
        if bank is None: continue
        latest = await _latest_stance(bank)
        if latest is not None:
            stance[ccy] = float(latest["extracted"].get("hawkishness", 0.0))
            evidence.append({"ccy": ccy, **latest})
    try:
        retriever = Retriever()
        for bank in (CCY_TO_BANK.get(base), CCY_TO_BANK.get(quote)):
            if not bank: continue
            hits = retriever.search(
                "current monetary policy stance and forward guidance",
                top_k=3, bank_filter=bank,
            )
            evidence.extend({...} for h in hits)
    except Exception as e:
        _log.warning("agents.comms.retriever_failed", error=str(e))
    ...
```

The `try`/`except` around the retriever is deliberate: the FAISS index
might not exist yet on a fresh install. The stance from `extracted` is
the load-bearing input; RAG evidence is decoration for the UI.

## `signal_agent.py`

Calls the ML predictor and applies two adjustments:

```python
try:
    pred = await predict_latest(pair)
    base_p = pred.prob_up
    confidence = pred.confidence
    feat_attr = pred.feature_attribution
    model_id = pred.model_id
except ModelNotFound as e:
    ...
    state["prob_up"] = 0.5
    state["confidence"] = 0.0
    return state

# stance nudge — small, bounded
stance = state.get("cb_stance") or {}
stance_diff = float(stance.get(base, 0.0)) - float(stance.get(quote, 0.0))
nudge = max(min(0.05 * stance_diff, 0.05), -0.05)
blended_p = max(0.0, min(1.0, base_p + nudge))

# calendar haircut
high_imminent = any((e.get("impact") or "").lower() == "high" for e in upcoming[:3])
if high_imminent:
    confidence = min(confidence, 0.5)
```

Two important design choices:

1. **Stance nudge is bounded** at ±0.05. We don't want the LLM-derived
   stance to dominate the calibrated ML signal — it's a tilt, not a
   replacement.
2. **Pre-event haircut on confidence, not on probability.** The
   probability is still the model's best guess; we just don't size
   into it heavily ahead of a binary event.

The prediction is persisted to `predictions` here, not in the predictor
itself — that keeps the predictor pure and the agent in charge of side
effects.

## `risk_agent.py`

The longest agent — there's a lot to refuse here. Refusals short-circuit
the rest of the tick (Execution writes HOLD/REJECT).

Sequence of checks:

1. **Kill switch open?** → REJECT.
2. **Confidence below minimum?** → reject.
3. **Max open positions exceeded?** → reject.
4. **Drawdown SM in HARD state?** → reject (sizing_multiplier=0).
5. **Correlation cluster size** → split the budget across cluster members.
6. **ATR available?** → compute size.
7. **Units rounded to 0?** → reject.

Each refusal records a `decision_step` with the reason, increments
`fx_agent_decisions_rejected_total{reason=...}`, and returns. We never
proceed past a refused check.

```python
if confidence < limits.min_signal_confidence:
    state.update(risk_ok=False, risk_reason="confidence_below_min", ...)
    agent_decisions_rejected_total.labels(pair=pair, reason="low_confidence").inc()
    await _record(state, started_at, "confidence_below_min")
    return state
```

Correlation-aware sizing:

```python
clusters = await build_correlation_clusters(
    list({pair} | {p[0] for p in await _open_pairs()}),
    window_days=limits.correlation_window_days,
    threshold=limits.correlation_high_threshold,
)
cluster_size_for_pair = 1
for c in clusters:
    if pair in c.pairs:
        cluster_size_for_pair = max(1, len(c.pairs))
        break
...
sized = await sizer.size(
    pair=pair, side=side, equity_gbp=equity_gbp,
    atr=atr, ref_price=float(last_close),
    sizing_multiplier=dd_view.sizing_multiplier,
    cluster_size=cluster_size_for_pair,
)
```

The cluster size divides the per-trade risk budget. If EUR_USD,
GBP_USD, AUD_USD are all in one correlation cluster (all anti-USD),
each gets 1/3 of the budget — the combined risk equals one full trade.
This is the difference between *correlation-aware sizing* and the naïve
"1% each" mistake.

## `execution_agent.py`

Branches on mode:

```python
if not state.get("risk_ok"):
    outcome = "REJECT" if state.get("risk_reason") not in (None, "ok") else "HOLD"
    await _finalise(state, outcome, "risk rejected" if outcome == "REJECT" else "no action")
    await _trace(state, started_at, executed=False)
    return state

mode = state.get("mode", "supervised")
if mode != "autonomous":
    await _finalise(state, "OPEN", "awaiting human approval (supervised mode)")
    agent_decisions_total.labels(pair=pair, outcome="OPEN").inc()
    await _trace(state, started_at, executed=False)
    return state

# autonomous: actually submit
side = Side(state["side"])
units = int(state.get("units") or 0)
signed_units = units if side is Side.LONG else -abs(units)
session_label = dominant_session_for_ts(started_at).value
broker = Broker()
try:
    req = OrderRequest(pair=pair, side=side, units=signed_units, ...)
    order = await submit_order(req, broker=broker)
    state["order_id"] = order.id
    state["executed"] = True
    await _finalise(state, "OPEN", f"executed: units={signed_units}")
finally:
    await broker.aclose()
```

In supervised mode the decision is staged as `OPEN` with no
`approved_by`. The UI surfaces "approve & dispatch" buttons; the
`/decisions/{id}/approve` endpoint records approval.

The session label (Sydney/Tokyo/London/NY) is captured at execution
time so bias dashboards can group by session.

## `graph.py`

Wiring is trivial when nodes are this self-contained:

```python
def build_graph():
    g = StateGraph(AgentState)
    g.add_node("calendar", calendar_node)
    g.add_node("communications", communications_node)
    g.add_node("signal", signal_node)
    g.add_node("risk", risk_node)
    g.add_node("execution", execution_node)
    g.set_entry_point("calendar")
    g.add_edge("calendar", "communications")
    g.add_edge("communications", "signal")
    g.add_edge("signal", "risk")
    g.add_edge("risk", "execution")
    g.add_edge("execution", END)
    return g.compile()
```

`compile()` returns a runnable; we call `.ainvoke(state)` per pair per
tick.

## `loop.py`

Two responsibilities:

1. Run the graph for every active pair, one tick at a time.
2. Write the equity-curve point at the end of each tick.

```python
async def run_loop_once() -> dict[str, int]:
    settings = get_settings()
    graph = build_graph()
    pairs = await _active_pairs()
    rest = OandaREST()
    broker = Broker(rest=rest)
    limits = await load_risk_limits()
    equity_writer = EquityWriter(limits)
    fx = FXConverter(rate_provider=OandaRateProvider(rest))
    ...
    try:
        pricing = await broker.pricing(pairs)
    except Exception as e:
        pricing = {}
    with contextlib.suppress(Exception):
        await reconcile_positions(broker)

    for pair in pairs:
        decision_id = await create_decision(pair=pair, mode=settings.agent_mode)
        state: AgentState = {
            "tick_id": uuid.uuid4().hex[:12],
            "pair": pair, "ts": datetime.now(tz=timezone.utc),
            "mode": settings.agent_mode,
            "decision_id": decision_id,
            "step_traces": [], "errors": [],
        }
        try:
            final = await asyncio.wait_for(
                graph.ainvoke(state), timeout=settings.agent_decision_timeout_s,
            )
        except asyncio.TimeoutError:
            ...

    account = await broker.account()
    cash_gbp = float(account.get("balance", limits.starting_capital_gbp))
    open_pnl_gbp, _ = await compute_open_pnl_gbp(pricing, fx)
    await equity_writer.write(
        cash_gbp=cash_gbp, open_pnl_gbp=open_pnl_gbp, realised_pnl_today_gbp=0.0,
    )
    return outcomes
```

The `asyncio.wait_for(... timeout=...)` is critical. If an agent step
hangs (Ollama HTTP timeout, OANDA hiccup), one pair must not block the
entire tick. On timeout, we record REJECT and move on.

`reconcile_positions` runs every tick to catch drift between broker and
DB (e.g. a stop-loss closed a position broker-side without our agent
knowing). The `with contextlib.suppress(Exception)` keeps a reconcile
failure from crashing the tick — it'll re-run next tick.

## `run_forever`

A small loop with a graceful-stop handler:

```python
async def run_forever(*, metrics_port: int = 8282) -> None:
    _start_metrics_server(metrics_port)
    stop = asyncio.Event()
    def _stop(*_): stop.set()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _stop)

    while not stop.is_set():
        started = time.monotonic()
        try:
            await run_loop_once()
        except Exception as e:
            _log.error("loop.tick_failed", error=str(e))
        elapsed = time.monotonic() - started
        wait = max(0.0, settings.agent_loop_interval_s - elapsed)
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait)
        except asyncio.TimeoutError:
            pass
```

A simple but production-correct pattern:

- `signal_handler` on `SIGINT`/`SIGTERM` so the systemd service can
  stop cleanly.
- `asyncio.wait_for(stop.wait(), timeout=...)` — wait for *either* the
  next tick interval *or* a stop signal. Stop signals are honoured
  immediately; idle ticks don't waste CPU.
- The metrics server runs on its own port (`8282`) — `fx-api` exposes
  its metrics on `:8181`, the agent loop on `:8282`. Prometheus
  scrapes both as separate jobs.

## Where to read next

- `07-service-layer.md` — how the API surfaces this data to the
  frontend and approves supervised decisions.
