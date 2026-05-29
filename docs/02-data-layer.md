# 02 — Data Layer

The data layer is **one external system per sub-package**. Each
sub-package exposes:

- A typed client (Pydantic models for inputs/outputs).
- An async, retry-aware HTTP/scrape implementation.
- A persistence function (in `data/flows.py`) that writes to Postgres.

Nothing about price ingestion knows about FRED; nothing about FRED
knows about the central banks. The composition happens in
`data/flows.py` and (later) in Prefect flows.

## `data/fx_conversion.py` — the most important file

Every cross-currency P&L number in this system flows through here.
Multi-currency accounting bugs are common; centralising the arithmetic
makes them auditable.

```python
class FXConverter:
    async def to_gbp(self, amount: float, quote_ccy: str) -> float:
        if quote_ccy == BASE_CURRENCY:
            return amount
        rate = await self._get_rate(quote_ccy, BASE_CURRENCY)
        return amount * rate
```

The trick lives in `OandaRateProvider._direct`:

```python
async def _direct(self, from_ccy: str, to_ccy: str) -> float:
    candidates = [(f"{from_ccy}_{to_ccy}", False), (f"{to_ccy}_{from_ccy}", True)]
    for name, invert in candidates:
        try:
            mid = await self._oanda.get_pricing_mid(name)
        except IngestionError:
            continue
        return (1.0 / mid) if invert else mid
    raise IngestionError(f"no OANDA instrument for {from_ccy}_{to_ccy}")
```

We don't pre-load every cross. We ask OANDA for the instrument and if
it doesn't exist with that base/quote ordering, we ask for the inverse
and divide. This is the smallest amount of logic that handles all of
the G10 crosses correctly.

`FXConverter` also has a small TTL cache so we don't hammer OANDA's
pricing endpoint on every P&L update. `pip_value_gbp()` and
`position_notional_gbp()` are the two methods the risk layer calls.

### Python concept: `asyncio.Lock` for cache coherency

```python
async with self._lock:
    cached = self._cache.get(key)
    if cached is not None and (now - cached.fetched_at) < self._ttl:
        return cached.rate
    rate = await self._provider.get_rate(from_ccy, to_ccy)
    self._cache[key] = CachedRate(rate=rate, fetched_at=now)
    return rate
```

Async code is single-threaded by default, but multiple concurrent
coroutines could otherwise issue the same OANDA call simultaneously
when the cache is cold. The `Lock` serialises the read-then-update
sequence so we only ever issue one network call per key.

## `data/oanda/`

Three files, narrow responsibilities:

| File | Job |
|---|---|
| `client.py` | Auth, retries, timeouts. Shared by REST and Stream. |
| `rest.py`   | Candles, accounts, pricing snapshots, orders. |
| `stream.py` | Long-lived pricing stream as an async iterator. |
| `instruments.py` | One-shot metadata fetch (margin rate etc.). |

### `client.py`

```python
class OandaClient:
    def __init__(self, base_url: str | None = None, ..., stream: bool = False) -> None:
        settings = get_settings()
        url = base_url or (settings.oanda_stream_url if stream else settings.oanda_api_url)
        token = settings.oanda_api_token.get_secret_value()
        ...
        self._client = httpx.AsyncClient(
            base_url=url,
            timeout=httpx.Timeout(timeout),
            headers={
                "Authorization": f"Bearer {token}",
                "Accept-Datetime-Format": "RFC3339",
                "Content-Type": "application/json",
            },
        )
```

The same class is reused for streaming by passing `stream=True`; the
only difference is `base_url`. Bearer auth and an `Accept-Datetime-Format`
header that gives us ISO-8601 strings instead of UNIX timestamps.

`request()` wraps every call in tenacity:

```python
async for attempt in AsyncRetrying(
    stop=stop_after_attempt(max_attempts),
    wait=wait_exponential(multiplier=1, min=0.5, max=10),
    retry=retry_if_exception_type(
        (httpx.TimeoutException, httpx.NetworkError, TransientIngestionError)
    ),
    reraise=True,
):
    with attempt:
        resp = await self._client.request(method, path, params=params, json=json)
        if 500 <= resp.status_code < 600:
            raise TransientIngestionError(...)
        if resp.status_code == 401:
            raise BrokerDisconnected("OANDA auth rejected")
        resp.raise_for_status()
        return resp
```

Note the deliberate split:

- `TransientIngestionError` is retryable (server hiccup).
- `BrokerDisconnected` is *not* (it's a credentials problem or a
  hard disconnect) — and it's the exception the kill switch listens for.

### `rest.py` — the bits we actually use

```python
class Candle(BaseModel):
    pair: str
    granularity: str
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    complete: bool = True
```

OANDA's JSON is nested (`mid.o`, `mid.h`, ...). We flatten in
`get_candles`:

```python
async def get_candles(self, pair, granularity="D", *, count=500, ...):
    ...
    for c in resp.json().get("candles", []):
        mid = c.get("mid") or {}
        candles.append(Candle(
            pair=pair, granularity=granularity,
            ts=datetime.fromisoformat(c["time"].replace("Z", "+00:00")),
            ...
        ))
```

The `Z` -> `+00:00` swap is necessary because `datetime.fromisoformat`
in stdlib doesn't accept the bare-Z UTC marker until very recent
Pythons. Cheap and explicit.

`submit_market_order` builds a structured OANDA order payload and
distinguishes filled vs rejected via `orderRejectTransaction`:

```python
if "orderRejectTransaction" in data:
    reason = data["orderRejectTransaction"].get("rejectReason", "UNKNOWN")
    raise BrokerRejected(f"OANDA rejected order: {reason}")
```

### `stream.py` — async generator + driver

```python
async def stream_prices(self, instruments: list[str]) -> AsyncIterator[dict[str, Any]]:
    ...
    async with self._client.raw.stream("GET", url, params=params) as resp:
        ...
        async for line in resp.aiter_lines():
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                _log.warning(...)
```

`async for line in resp.aiter_lines()` gives us one JSON object per
line as OANDA emits them. `yield` makes the surrounding function an
*async generator* — callers iterate via `async for`.

`run()` is the canonical driver:

```python
async def run(self, instruments, on_tick, on_disconnect=None):
    try:
        async for msg in self.stream_prices(instruments):
            with suppress(Exception):
                await on_tick(msg)
    except BrokerDisconnected as e:
        if on_disconnect is not None:
            await on_disconnect(e)
        raise
```

`contextlib.suppress(Exception)` is used deliberately *inside* the loop:
we want one bad tick to be logged but not to kill the stream. We do
not suppress at the outer level — a `BrokerDisconnected` must propagate
so the kill switch can react.

## `data/fred/`

### `client.py`

A small FRED REST client. Retries, JSON parsing, dataclass-like
Pydantic models:

```python
class FREDObservation(BaseModel):
    series_id: str
    date: datetime
    value: float | None
```

Note `value: float | None`. FRED uses `"."` to mean "no observation" —
we convert that into `None` rather than carrying a sentinel value:

```python
try:
    v: float | None = float(val) if val not in (".", None, "") else None
except ValueError:
    v = None
```

### `series.py`

A curated catalog of FRED series IDs. Keeping this in one place lets us
add a series by editing exactly one file and re-running ingest. Three
groupings:

- Rates & yields (the canonical FX driver).
- Inflation & growth (drive central-bank reaction functions).
- Risk-on/off (VIX, broad USD index, yield curve).

## `data/cot/client.py`

CFTC publishes annual zips of Traders-in-Financial-Futures data. The
file format hasn't changed in years. We:

1. Download the zip for the current year.
2. Unzip in memory (`zipfile.ZipFile(io.BytesIO(content))`).
3. Parse the TXT (which is actually CSV) with `csv.DictReader`.
4. Filter to the seven majors via `COT_CONTRACTS`.

```python
_COT_TFF_URL = "https://www.cftc.gov/files/dea/history/fut_fin_txt_{year}.zip"

COT_CONTRACTS: dict[str, str] = {
    "EUR": "EURO FX - CHICAGO MERCANTILE EXCHANGE",
    "GBP": "BRITISH POUND - CHICAGO MERCANTILE EXCHANGE",
    ...
}
```

Mapping market names to our internal currency codes happens in one
place so a CFTC rename ripples through the codebase from one edit.

## `data/calendar/client.py`

ForexFactory publishes a public weekly JSON used by their widget:

```python
_FF_JSON = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
```

We prefer the JSON path and fall back to HTML parsing if it's
unreachable. The HTML fallback uses `BeautifulSoup` with `lxml`:

```python
soup = BeautifulSoup(resp.text, "lxml")
rows = soup.select("tr.calendar__row")
```

The selectors are isolated to one file so when the layout changes (and
it will), there's one place to fix.

## `data/central_banks/`

This is the most variety-rich corner of the data layer. Each bank's
website is slightly different. We share work through a base class:

### `base.py`

```python
class CBScraper(ABC):
    bank_code: str = "UNKNOWN"
    timeout: float = 30.0

    @abstractmethod
    async def list_statements(self, *, since=None, limit=20) -> list[StatementMeta]: ...

    @abstractmethod
    async def fetch_body(self, meta: StatementMeta) -> str: ...

    async def _get(self, url): ...
    async def _get_soup(self, url): ...
    async def _get_pdf_text(self, url): ...
```

Subclasses override the two abstract methods. The helpers handle
retries (`tenacity` again) and PDF text extraction (`pypdf`).

### `__init__.py` — the registry

```python
BANKS: dict[str, type[CBScraper]] = {
    "FED": FedScraper,
    "ECB": ECBScraper,
    ...
}
```

The orchestrator iterates `BANKS.items()`, so adding a new bank is one
import line plus a new file. Open/closed: this corner of the codebase
doesn't need to change to grow.

### A typical subclass — `fed.py`

```python
class FedScraper(CBScraper):
    bank_code = "FED"

    async def list_statements(self, *, since=None, limit=20):
        soup = await self._get_soup(_FOMC_INDEX)
        out = []
        for a in soup.select(
            "a[href*='/newsevents/pressreleases/monetary'], "
            "a[href*='/monetarypolicy/fomcminutes']"
        ):
            href = a.get("href") or ""
            url = urljoin(_BASE, href)
            kind = "minutes" if "fomcminutes" in href else "statement"
            yyyymmdd = "".join(c for c in href if c.isdigit())[:8]
            published_at = parse_dt(yyyymmdd, "%Y%m%d") or datetime.now(tz=timezone.utc)
            out.append(StatementMeta(bank="FED", kind=kind, title=..., url=url, published_at=published_at))
        return out
```

Two patterns worth noting:

1. **CSS selector with comma** — one query for both statement and
   minutes URLs. BeautifulSoup's selector engine supports CSS unions.
2. **Date inference from URL** — central bank URLs almost always embed
   `yyyymmdd`. Pulling digits and parsing is more robust than scraping
   the visible date from the page, which often varies by template.

## `data/flows.py`

The persistence layer. Every ingest function follows the same shape:

```python
async def ingest_prices(pairs=None, *, granularity="D", count=500) -> int:
    pairs = list(pairs) if pairs else list(MAJOR_USD_PAIRS)
    rest = OandaREST()
    inserted = 0
    started = time.monotonic()
    try:
        async with get_session() as session:
            for pair in pairs:
                candles = await rest.get_candles(pair, granularity, count=count)
                stmt = insert(PriceBar).values([...]).on_conflict_do_update(
                    constraint="uq_price_bar",
                    set_={"close": insert(PriceBar).excluded.close, ...},
                )
                await session.execute(stmt)
                inserted += len(candles)
            await session.commit()
        ingest_runs_total.labels(source="oanda", outcome="ok").inc()
        return inserted
    except Exception as e:
        ingest_runs_total.labels(source="oanda", outcome="error").inc()
        raise
    finally:
        ingest_duration_seconds.labels(source="oanda").observe(time.monotonic() - started)
        await rest.aclose()
```

Three things this template does for every source:

1. **Idempotent upsert** via `INSERT ... ON CONFLICT DO UPDATE`. Re-running
   ingest never produces duplicates and gracefully picks up corrections.
2. **Metric emission** in `finally` — observability is not optional.
3. **Resource cleanup** in `finally` regardless of outcome.

`ingest_all()` composes them and never raises — partial failure of one
source doesn't stop the others. Errors are logged with structured fields.

## Where to read next

- `03-feature-engineering.md` — how this raw data becomes the feature
  vector the model trains on.
