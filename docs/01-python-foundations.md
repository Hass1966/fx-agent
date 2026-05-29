# 01 — Python Foundations (idioms used in this codebase)

This isn't a Python tutorial. It's a curated list of idioms that show up
repeatedly in the codebase, each with a snippet from our actual code,
and the reasoning behind it. If you have decades of enterprise
experience you already know what a class is — this is about the
language-specific choices.

## `from __future__ import annotations`

Almost every file starts with this line. It postpones the evaluation of
type annotations to runtime (PEP 563 semantics), which means:

1. Forward references work without quoting strings.
2. Import cycles for type-only references break.
3. `mypy` still sees the real types.

```python
# src/fx_agent/db/models/instruments.py:1
from __future__ import annotations
```

You'll see `if TYPE_CHECKING:` blocks paired with this when we need a
type from a module that would otherwise cycle:

```python
# src/fx_agent/data/fx_conversion.py — bottom of the file
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .oanda.rest import OandaREST
```

## Async/await everywhere — but not for everything

The rule we follow: anything that does IO is `async`, everything else
is plain. Async is a *concurrency tool*, not a performance tool. We
use it because the agent makes many concurrent HTTP calls (OANDA, FRED,
8 central bank sites, Ollama) and one-at-a-time would be slow.

```python
# src/fx_agent/data/oanda/client.py:60
async def request(self, method: str, path: str, *, params=None, json=None):
    async for attempt in AsyncRetrying(stop=stop_after_attempt(5), ...):
        with attempt:
            resp = await self._client.request(method, path, params=params, json=json)
            ...
```

Note the `async for attempt in AsyncRetrying(...)`. That's tenacity's
async generator interface — a clean way to express "try this block,
back off on exception, retry up to N times" without imperative loops.

### When not async

`ml/calibration.py`, `features/price_features.py`, anything that just
does math on a pandas frame — those stay synchronous. Wrapping them in
`async def` would add ceremony for zero concurrency benefit.

### Bridging sync and async

When we have to call a synchronous library from async code, we use
`asyncio.to_thread`:

```python
# src/fx_agent/alerts/email.py
async def send_email(subject: str, body: str) -> bool:
    return await asyncio.to_thread(_send_email_sync, subject, body)
```

`smtplib` is blocking — wrapping in `to_thread` puts it on the thread
pool so the event loop keeps running.

## Pydantic v2 models

Pydantic does three things for us:

1. **Settings** — `Settings(BaseSettings)` reads env vars into a typed object.
2. **DTOs** — every external response is parsed into a Pydantic model
   before we touch it. Schema drift becomes an exception at parse time,
   not a `KeyError` deep in the agent loop.
3. **Structured-extraction outputs** — the LLM returns JSON; Pydantic
   validates it.

```python
# src/fx_agent/config.py
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )
    starting_capital_gbp: float = 250_000.0
    risk_per_trade_pct: float = 0.01
    ...

    @field_validator("oanda_env")
    @classmethod
    def _refuse_live(cls, v: str) -> str:
        if v.lower() != "practice":
            raise ValueError("OANDA_ENV must be 'practice'.")
        return v
```

`SecretStr` is used for tokens/passwords — it hides the value in `repr()`
and forces an explicit `.get_secret_value()` call before use. That's a
small but real defence-in-depth measure against accidental logging.

## Dataclasses with `slots=True`

We use `@dataclass(slots=True)` for plain value objects. `slots`
disallows arbitrary attribute assignment and reduces memory by ~30% for
small objects:

```python
# src/fx_agent/risk/sizing.py
@dataclass(slots=True)
class SizingResult:
    pair: str
    side: Side
    units: int
    stop_loss_price: float
    take_profit_price: float | None
    risk_gbp: float
    reason: str = ""
```

Why dataclasses and not Pydantic everywhere? Pydantic carries runtime
validation overhead; for internal value objects that we construct
ourselves we don't need validation, and `slots` is a cleaner trade.

## `StrEnum`

For closed sets of strings — sides, sessions, outcomes — we use
`StrEnum` (Python 3.11+):

```python
# src/fx_agent/constants.py
class Side(StrEnum):
    LONG = "LONG"
    SHORT = "SHORT"
```

This gives us `Side.LONG == "LONG"` (true), `Side.LONG.value` ("LONG"),
and exhaustive iteration. It also serialises cleanly into JSON without
custom encoders.

## Context managers

Three flavours show up:

### Sync `with`

```python
# src/fx_agent/db/models/__init__.py — sqlalchemy session use
# (also see)
# src/fx_agent/ml/registry.py
@contextmanager
def start_mlflow_run(run_name: str | None = None):
    settings = get_settings()
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment(settings.mlflow_experiment)
    with mlflow.start_run(run_name=run_name) as run:
        yield run
```

### Async `async with`

```python
# src/fx_agent/db/engine.py
@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    async with _SessionFactory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
```

This is the canonical Python pattern for "acquire resource, do work,
release on exit even on exception". For an async session, we get
automatic rollback on raised exceptions and clean release.

### Self-closing clients

Most of our HTTP clients implement `__aenter__` and `__aexit__` so
they're usable both as long-lived singletons *and* as `async with`
blocks:

```python
# src/fx_agent/data/fred/client.py
async with FREDClient() as fred:
    obs = await fred.get_observations("DGS10")
```

## Decorators

We use four kinds:

1. `@dataclass` — described above.
2. `@field_validator` / `@property` on Pydantic / Settings classes.
3. `@asynccontextmanager` — described above.
4. `@flow` / `@task` from Prefect — turn a plain async function into a
   schedulable unit of work without any framework lock-in elsewhere.

```python
# src/fx_agent/scheduling/flows.py
@flow(name="fx-daily-ingest")
async def daily_ingest_flow() -> dict[str, int]:
    return {
        "prices": await _t_prices(),
        "fred": await _t_fred(),
        ...
    }
```

## Type hints — `|` syntax, `Mapped`, `Annotated`

We're on Python 3.12, so we use the union syntax `int | None` everywhere
rather than `Optional[int]`. SQLAlchemy 2.0's `Mapped[T]` gives us
typed columns:

```python
# src/fx_agent/db/models/prices.py
class PriceBar(Base, TimestampMixin):
    __tablename__ = "price_bars"
    id: Mapped[int] = mapped_column(primary_key=True)
    pair: Mapped[str] = mapped_column(ForeignKey("pairs.symbol"))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open: Mapped[float] = mapped_column(nullable=False)
```

For FastAPI DI, `Annotated[T, Depends(...)]` is the modern style:

```python
# src/fx_agent/api/deps.py
SessionDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
```

The router functions then declare `session: SessionDep` and FastAPI
injects the dependency.

## Comprehensions

List, dict, and generator comprehensions are used heavily. The
non-obvious ones:

### `dict.items()` -> dict comprehension with transform

```python
# src/fx_agent/features/snapshots.py
return {
    str(k): v.item() if hasattr(v, "item") else v
    for k, v in row.items()
    if not (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))
}
```

This is: "for each (k,v) in the row, drop the cell if it's NaN/inf,
otherwise coerce numpy scalars to Python scalars via `.item()`".
Idiomatic Python; no library needed.

### Generator over list when piping into `sum`/`max`/`any`

```python
# in risk_agent.py
high_imminent = any(
    (e.get("impact") or "").lower() == "high" for e in upcoming[:3]
)
```

A generator expression avoids materialising the intermediate list.

## `lru_cache` for singletons

```python
# src/fx_agent/config.py
@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
```

This is how you get a one-line, thread-safe lazy singleton in Python.
`get_settings.cache_clear()` resets it (used in tests).

## Exception hierarchy

We *never* `except Exception:` and continue silently. The pattern:

1. Define domain exceptions in `exceptions.py`:
   ```python
   class TransientIngestionError(IngestionError): ...
   class BrokerDisconnected(BrokerError): ...
   ```
2. Raise them where they're meaningful.
3. Catch them where you have a recovery strategy.
4. Let everything else propagate.

```python
# in OandaClient.request
if 500 <= resp.status_code < 600:
    raise TransientIngestionError(f"OANDA 5xx: {resp.status_code}")
if resp.status_code == 401:
    raise BrokerDisconnected("OANDA auth rejected")
```

Then tenacity is told *which* exceptions are retryable:

```python
retry=retry_if_exception_type(
    (httpx.TimeoutException, httpx.NetworkError, TransientIngestionError)
)
```

A non-retryable `BrokerDisconnected` bubbles to the kill switch.

## `pathlib.Path` over `os.path`

Anywhere we touch the filesystem we use `Path`:

```python
# src/fx_agent/config.py
REPO_ROOT = Path(__file__).resolve().parents[2]
rag_index_path: Path = REPO_ROOT / "vector_store" / "cb_statements.faiss"
```

`/` operator, `.mkdir(parents=True, exist_ok=True)`, `.read_text()`,
`.write_text()` — clean and OS-portable.

## Structured logging

We don't use string-formatted log messages. Every log call is a
key-value emission via structlog:

```python
# all over the codebase
_log.info("execution.order.filled", pair=req.pair, units=fill_units, price=fill_price)
```

The output is JSON, which Promtail ships to Loki, which Grafana queries.
You can filter by `pair="EUR_USD"` or `event="execution.order.filled"`
in Grafana's log explorer. Free-form strings are a regret in production
logging.

## Where to read next

- `02-data-layer.md` walks every file in `src/fx_agent/data/` and shows
  how the patterns above compose into a real ingestion module.
