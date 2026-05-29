# 11 — Extending It

Recipes. Each follows the same shape: what to change, where, and why.

## Add a new currency pair

The seven majors are seeded in migration `0002`. Adding a new pair
**at runtime** is a one-call operation:

```bash
curl -X POST http://localhost:8181/api/v1/pairs \
  -H 'content-type: application/json' \
  -d '{"symbol": "EUR_GBP", "active": true}'
```

Or via the **Pairs page** in the UI (text box + Add button).

The agent picks it up on the next tick because `agents/loop.py:_active_pairs()`
reads from the `pairs` table:

```python
async def _active_pairs() -> list[str]:
    async with get_session() as session:
        rows = (await session.execute(select(Pair.symbol).where(Pair.active.is_(True)))).all()
    return [r[0] for r in rows] or list(get_settings().active_pairs)
```

Things to check after adding a non-USD pair:

1. **`constants.PAIR_BASE_CCY` / `PAIR_QUOTE_CCY`** — these dicts need
   the new pair so `fx_conversion` knows how to convert P&L to GBP.
2. **`features/pipeline.py`** — `add_cot_features` looks for the
   non-USD currency. For pairs that don't have a corresponding CFTC
   contract (e.g. EUR_GBP — both have CFTC contracts), this still works
   because the contract code is one of EUR/GBP and we pick the non-USD
   side. For exotic pairs, you may need to extend `COT_CONTRACTS`.
3. **Re-train** — `fx train --pair EUR_GBP` to get an active ensemble
   for the new pair. Until trained, the Signal agent will refuse and
   the pair stays at HOLD.

## Add a new feature

Features live in `src/fx_agent/features/`. The pattern is "one
function that takes the price-indexed DataFrame and returns a
DataFrame with extra columns":

```python
# src/fx_agent/features/price_features.py — add a new function
def add_bollinger_position(df: pd.DataFrame, window: int = 20, k: float = 2.0) -> pd.DataFrame:
    out = df.copy()
    ma = out["close"].rolling(window).mean()
    sd = out["close"].rolling(window).std()
    upper = ma + k * sd
    lower = ma - k * sd
    out[f"bb_pos_{window}"] = (out["close"] - lower) / (upper - lower).replace(0, pd.NA)
    return out
```

Then call it from `add_all_price_features` (or from `pipeline.py:build`
for a feature that needs external data):

```python
def add_all_price_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df
    out = add_returns(out)
    out = add_volatility(out)
    out = add_atr(out)
    out = add_rsi(out)
    out = add_macd(out)
    out = add_bollinger_position(out)        # <-- new
    out = add_session_flags(out)
    return out
```

Rebuild and retrain:

```bash
make features
make train
```

The new column lands in `feature_snapshots.features` JSONB (no
migration needed) and gets picked up by `datasets.load_panel()`
automatically.

PSI tracking happens on whatever columns are present — the new feature
will appear in the `03 Model Quality` Grafana dashboard once we have
a baseline to compare against.

## Add a new model

For a one-off new model (e.g. swap LightGBM for XGBoost):

1. Create `src/fx_agent/ml/xgboost_model.py` with the same interface as
   `lightgbm_model.py`: a `train_xgboost(...)` returning an `XGBResult`
   with the same fields, plus `predict_proba` and `save/load`.
2. Update `train.py` to use it (or to ensemble both).
3. Update `registry.py` if the `kind` should be a new enum value.

For a new layer in the ensemble (e.g. CatBoost on top of LightGBM+MLP):

1. Add it as a third trainer in `train.py`.
2. Update `ensemble.py:Ensemble.predict_proba` to average three.
3. Re-fit the calibrator on the three-way blended probability.

The `models.is_active` flag means you can deploy a new model alongside
an old one and flip the flag at the right moment:

```sql
UPDATE models SET is_active = false WHERE name = 'ensemble-EUR_USD' AND version = '<old>';
UPDATE models SET is_active = true  WHERE name = 'ensemble-EUR_USD' AND version = '<new>';
```

The Signal agent reads `is_active = true` and uses the chosen
artifact. No code change, no restart.

## Add a new agent

The five agents are wired in `src/fx_agent/agents/graph.py`. Adding a
sixth (e.g. a Sentiment-from-news agent between Communications and
Signal) is three edits:

1. Create `src/fx_agent/agents/news_agent.py` exporting `news_node`:

```python
async def news_node(state: AgentState) -> AgentState:
    started_at = datetime.now(tz=timezone.utc)
    # do work; write to state["news_sentiment"]
    # call await write_step(...) with inputs/outputs
    finished_at = datetime.now(tz=timezone.utc)
    agent_step_duration_seconds.labels(agent="news").observe((finished_at - started_at).total_seconds())
    return state
```

2. Add the field to `AgentState` (in `state.py`):

```python
news_sentiment: float | None
```

3. Wire it into the graph (`graph.py`):

```python
g.add_node("news", news_node)
g.add_edge("communications", "news")
g.add_edge("news", "signal")
```

Adjust `signal_agent.py` if it should read `news_sentiment` (it
doesn't have to — agents only read what they care about).

Every agent's wall-clock latency lands in `fx_agent_step_duration_seconds`
without further work, so the new agent appears in dashboards
automatically.

## Add a new central bank

Two files:

1. Create `src/fx_agent/data/central_banks/snbnew.py` (or whatever)
   subclassing `CBScraper`:

```python
class XYZScraper(CBScraper):
    bank_code = "XYZ"
    async def list_statements(self, *, since=None, limit=20): ...
    async def fetch_body(self, meta): ...
```

2. Register it in `central_banks/__init__.py`:

```python
BANKS: dict[str, type[CBScraper]] = {
    ...,
    "XYZ": XYZScraper,
}
```

If the bank governs a new currency, also update
`rag/sentiment_features_map.py`:

```python
BANK_TO_CCY: dict[str, str] = {
    ...,
    "XYZ": "XYZ_CCY",
}
```

The ingest, chunking, embedding, and extraction layers handle the new
bank without any other changes. The RAG search filter and the
Communications agent honour the new bank automatically.

## Add a new risk limit

Two ways:

### As a runtime-editable value

Insert a row into `risk_config`:

```sql
INSERT INTO risk_config (key, value, description)
VALUES ('max_position_size_gbp', 50000, 'Hard cap on per-position notional in GBP')
ON CONFLICT (key) DO UPDATE SET value = excluded.value;
```

Update `risk/limits.py`:

```python
@dataclass(slots=True)
class RiskLimits:
    ...
    max_position_size_gbp: float

async def load_risk_limits() -> RiskLimits:
    ...
    return RiskLimits(
        ...,
        max_position_size_gbp=float(_get("max_position_size_gbp", 50_000.0)),
    )
```

Apply it in `risk/sizing.py` or `agents/risk_agent.py` wherever it's
needed.

### As a hard cap

If you don't want it editable, just bake the value in `risk/sizing.py`
or wherever. The two patterns coexist comfortably.

## Add a new alert channel

The alerts module has one file per channel + a dispatcher:

1. `src/fx_agent/alerts/slack.py`:

```python
async def send_slack(text: str) -> bool:
    settings = get_settings()
    url = settings.slack_webhook_url.get_secret_value()
    if not url: return False
    async with httpx.AsyncClient(timeout=10.0) as client:
        await client.post(url, json={"text": text})
    return True
```

2. Add `slack_webhook_url: SecretStr = SecretStr("")` to `Settings`.

3. Add it to the tier router in `dispatcher.py`:

```python
if alert.tier == AlertTier.IMPORTANT:
    result["discord"] = await send_discord(text)
    result["slack"] = await send_slack(text)
```

## Change the loop cadence

Daily-bar agent on a 60s loop is overkill — we picked it for
responsiveness during development. Change `AGENT_LOOP_INTERVAL_S` in
`.env` to whatever you want. For daily-bar production, 5 minutes is
plenty; the loop still polls broker state and reconciles every tick.

## Where to read next

Read the code. Every file has a docstring saying what it's for. Every
non-obvious decision is commented. Every cross-currency arithmetic
flows through `data/fx_conversion.py`. Every decision is auditable.

If something seems missing, see `docs/00-overview.md` for the layer
boundaries and which file owns the concept.
