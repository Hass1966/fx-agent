# 03 — Feature Engineering

Features in this codebase are *daily-bar plus contextual*: one row per
(pair, date) with a JSONB payload containing dozens of fields. The
pipeline reads the raw tables in Postgres, computes features, and
writes one upsertable row per pair-date into `feature_snapshots`.

## Why JSONB for features?

We had two options:

1. A wide table with one column per feature.
2. A narrow table with a JSONB blob.

We picked JSONB because:
- The feature schema **will** change. Adding a column to a wide table
  means writing a migration every iteration.
- The ML layer materialises this into a pandas DataFrame anyway — the
  storage shape doesn't have to match the training shape.
- Postgres JSONB is fast to query, indexable, and the storage overhead
  is small for daily-cadence data.

```python
# src/fx_agent/db/models/features.py
class FeatureSnapshot(Base, TimestampMixin):
    __tablename__ = "feature_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    pair: Mapped[str] = mapped_column(...)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    features: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    label_next_day_return: Mapped[float | None] = mapped_column()
    label_next_day_direction: Mapped[int | None] = mapped_column()
```

## `price_features.py`

All the canonical TA features, in one file. Each function takes a
DataFrame and returns a DataFrame — easy to compose:

```python
def add_all_price_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df
    out = add_returns(out)
    out = add_volatility(out)
    out = add_atr(out)
    out = add_rsi(out)
    out = add_macd(out)
    out = add_session_flags(out)
    return out
```

### `add_returns`

```python
def add_returns(df, *, periods=(1, 5, 20)):
    out = df.copy()
    for p in periods:
        out[f"ret_{p}"] = out["close"].pct_change(p)
        out[f"log_ret_{p}"] = np.log1p(out[f"ret_{p}"])
    return out
```

`df.copy()` once at the top is the convention — it makes every function
referentially transparent. We use both raw and log returns because
log-returns are additive over time and easier for the model to
correlate with rate differentials.

### `add_atr`

```python
high_low = out["high"] - out["low"]
high_close = (out["high"] - out["close"].shift()).abs()
low_close = (out["low"] - out["close"].shift()).abs()
tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
out[f"atr_{window}"] = tr.rolling(window).mean()
out[f"atr_{window}_pct"] = out[f"atr_{window}"] / out["close"]
```

ATR drives our stop placement in `risk/sizing.py` — `stop_distance = 1.5 * ATR(14)`.
We persist both the raw ATR and ATR-as-fraction-of-price because the
model can pick the more useful one.

### `add_session_flags`

For daily bars all four sessions are touched. Even so, we emit binary
flags for each session (Sydney, Tokyo, London, NY). This is *future
proofing*: when we extend to intraday, the feature schema doesn't
change. `dominant_session_for_ts` is used by `execution_agent.py` to
label trades for bias monitoring.

## `macro_features.py`

The canonical FX driver: **rate differential between the base and quote
currency**. We pivot the FRED rate series long-form into wide format:

```python
def build_rate_diff_panel(rates_long: pd.DataFrame) -> pd.DataFrame:
    if rates_long.empty:
        return pd.DataFrame()
    wide = (
        rates_long.pivot_table(index="ts", columns="ccy", values="value", aggfunc="last")
        .ffill()
        .sort_index()
    )
    return wide
```

`pivot_table` builds the wide frame; `.ffill()` carries the last known
rate forward (FRED publishes daily but with weekend gaps). This is
*deliberate* — for a feature meant to represent "what is the current
policy rate?", a forward-fill is correct.

```python
def add_rate_differential(price_df, rate_wide, pair):
    base = PAIR_BASE_CCY.get(pair, "USD")
    quote = PAIR_QUOTE_CCY.get(pair, "USD")
    if rate_wide.empty or base not in rate_wide.columns or quote not in rate_wide.columns:
        out["rate_diff"] = 0.0
        out["rate_diff_z"] = 0.0
        return out
    diff = rate_wide[base] - rate_wide[quote]
    diff = diff.reindex(out.index, method="ffill")
    out["rate_diff"] = diff
    out["rate_diff_z"] = (diff - diff.rolling(252, min_periods=20).mean()) / diff.rolling(252).std()
```

Two complementary features:

- `rate_diff`: raw differential, useful when the carry trade is in regime.
- `rate_diff_z`: z-score over 252 trading days, useful for detecting
  *changes* in the differential rather than its level.

### Surprise index

A poor-man's Citi Economic Surprise Index — rolling 30-day mean of
normalised surprises:

```python
def add_surprise_index(price_df, surprises, ccy):
    s = surprises[surprises["currency"] == ccy].copy()
    s["ts"] = pd.to_datetime(s["ts"])
    s = s.set_index("ts").sort_index()
    rolled = s["surprise"].rolling("30D").mean()
    out[f"surprise_{ccy}"] = rolled.reindex(out.index, method="ffill").fillna(0.0)
```

The `.rolling("30D")` form is time-based, not bar-based — it handles
gaps in the calendar correctly.

## `positioning_features.py`

CFTC COT: speculator net position is a contrarian indicator (extreme
positioning often precedes reversals). We compute both the raw net and
its 52-week z-score:

```python
out["cot_net"] = net.fillna(0.0)
out["cot_net_z"] = (
    (net - net.rolling(52, min_periods=10).mean())
    / net.rolling(52, min_periods=10).std().replace(0.0, pd.NA)
).reindex(out.index).fillna(0.0)
```

`replace(0.0, pd.NA)` before the division avoids `inf` when the rolling
std is zero (rare but possible for early observations).

## `event_features.py`

Two features that make pre/post-event behaviour explicit:

### `add_time_to_event_features`

For each row in the price panel, compute days until the next
high-impact event in either of the pair's currencies. Implementation:

```python
ev_ts = rel["ts"].to_numpy()
ev_imp = rel["impact"].fillna("low").str.lower().to_numpy()
for ts in out.index:
    ts_ns = pd.Timestamp(ts).to_numpy().astype("datetime64[ns]")
    forward = ev_ts >= ts_ns
    if not forward.any():
        days_to_next.append(30.0)
        high_flag.append(0)
        continue
    idx = forward.argmax()       # first True position
    delta = (ev_ts[idx] - ts_ns) / pd.Timedelta(days=1).to_numpy()
    days_to_next.append(min(float(delta), 30.0))
    high_flag.append(1 if ev_imp[idx] == "high" else 0)
```

`forward.argmax()` returns the index of the first True element — a
clean "find the next event" idiom on a sorted boolean array.

### `add_last_surprise_features`

Uses `pd.merge_asof` with `direction="backward"` to attach the most
recent surprise per row:

```python
merged = pd.merge_asof(
    out.sort_index().reset_index(),
    rel[["ts", "surprise"]],
    left_on="ts", right_on="ts",
    direction="backward",
).set_index("ts")
```

`merge_asof` is the right tool for "at this timestamp, what was the
most recent value of X?". Time-series merging without manual joins.

## `sentiment_features.py`

This is where the RAG layer's output becomes a feature. Each
`cb_statements.extracted` JSONB has a `hawkishness` field in [-1, +1].
We collapse those into a per-currency EWMA:

```python
rel = statements_df[
    statements_df["bank"].map(BANK_TO_CCY).eq(ccy)
    & statements_df["extracted"].notna()
].copy()
...
rel["hawk"] = rel["extracted"].map(_hawk)
rel = rel.sort_values("ts").set_index("ts")
rolled = rel["hawk"].ewm(halflife="30D", times=rel.index).mean()
out[col] = rolled.reindex(out.index, method="ffill").fillna(0.0)
```

`.ewm(halflife="30D", times=...)` does a time-aware exponential
weighted average. This handles the irregular timing of CB meetings
correctly (every 6-8 weeks, not every day).

## `snapshots.py` — persist

The tricky bit is JSON-safe conversion:

```python
def _row_to_features(row: pd.Series) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            continue
        if isinstance(v, (pd.Timestamp, datetime)):
            continue
        out[str(k)] = v.item() if hasattr(v, "item") else v
    return out
```

Three pitfalls handled:

1. `NaN`/`inf` aren't valid JSON. We drop them.
2. Timestamps shouldn't be inside the features dict (they're the row's
   own `ts` column).
3. numpy scalars (`np.float64`, `np.int64`) aren't JSON-serialisable by
   `asyncpg`'s default codec — `.item()` converts them to Python types.

Then upsert via SQLAlchemy's `insert.on_conflict_do_update`:

```python
stmt = insert(FeatureSnapshot).values(rows).on_conflict_do_update(
    constraint="uq_feature_snapshot",
    set_={...},
)
```

## `pipeline.py` — orchestrator

The whole pipeline is one class:

```python
@dataclass(slots=True)
class FeaturePipeline:
    pair: str

    async def load_prices(self) -> pd.DataFrame: ...
    async def load_macro(self) -> pd.DataFrame: ...
    async def load_calendar_surprises(self) -> pd.DataFrame: ...
    async def load_cot(self) -> pd.DataFrame: ...
    async def load_statements(self) -> pd.DataFrame: ...

    async def build(self) -> pd.DataFrame:
        prices = await self.load_prices()
        ...
        df = add_all_price_features(prices)
        df = add_rate_differential(df, rate_wide, self.pair)
        ...
        return df
```

Each `load_*` returns a clean frame; `build()` composes the feature
transformations in order. **Order matters** because later features
depend on the index being the price panel's index.

The labels are attached at the end:

```python
nxt = df["close"].shift(-1) / df["close"] - 1.0
df["label_next_day_return"] = nxt
df["label_next_day_direction"] = np.where(nxt > 0, 1, np.where(nxt < 0, -1, 0))
```

`shift(-1)` is the canonical "next-row value" idiom. The very last row
of the panel ends up with a `NaN` label because there is no next bar
yet — that row is the *inference* row that the agent uses each day.

`build_and_persist()` drops rolling-NaN warm-up rows before writing.
Otherwise we'd pollute the training set with the first 60 days of
all-NaN feature rows.

## Where to read next

- `04-ml-pipeline.md` — how these snapshots become a calibrated
  predictor.
