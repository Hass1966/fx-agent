# 07 — Service Layer (FastAPI)

The FastAPI service is the read/write surface for the React frontend,
and the source of Prometheus metrics for fx-api itself. It does not
own business logic — every router calls into the existing modules
(`risk`, `execution`, `rag`, etc.). The pattern is:

> A FastAPI app is a thin shell around your domain. Keep it that way.

## `main.py` — the app factory + lifespan

```python
@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    init_engine()
    _log.info("api.starting", env=get_settings().app_env)
    yield
    await dispose_engine()
    _log.info("api.stopped")
```

`asynccontextmanager` is the modern way to express startup/shutdown in
FastAPI. The yielded block is "while running"; before-yield is startup;
after-yield is shutdown.

```python
def create_app() -> FastAPI:
    app = FastAPI(title="fx-agent API", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], ...)
    app.add_middleware(RequestIdMiddleware)

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint() -> PlainTextResponse:
        body, ctype = render()
        return PlainTextResponse(content=body, media_type=ctype)

    app.include_router(health.router)
    api_v1 = "/api/v1"
    app.include_router(pairs.router, prefix=api_v1)
    ...
```

The factory pattern (`create_app`) makes testing trivial — tests
construct a fresh app per test if they want.

CORS is wide-open in this local-only build. If you ever expose the API
outside localhost you'd narrow `allow_origins`.

`/metrics` is the Prometheus scrape endpoint. We don't include it in
the OpenAPI schema — it's infra, not API.

## `deps.py`

```python
async def get_db() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise

SessionDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
```

`Annotated[T, Depends(...)]` is the canonical FastAPI dep idiom. The
`SessionDep` alias means router functions read like type signatures:

```python
@router.get("")
async def list_pairs(session: SessionDep) -> list[PairOut]:
    rows = (await session.execute(select(Pair))).scalars().all()
    return [...]
```

No `Depends()` clutter; cleaner mocking in tests.

## `middleware.py` — request_id + log + metrics

One middleware, three things:

```python
class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        bind_contextvars(request_id=rid, path=request.url.path)
        started = time.monotonic()
        try:
            resp = await call_next(request)
        finally:
            duration = time.monotonic() - started
            route = request.scope.get("route")
            route_path = getattr(route, "path", request.url.path)
            http_requests_total.labels(method=request.method, route=route_path, status=...).inc()
            http_request_duration_seconds.labels(...).observe(duration)
            _log.info("http.request", method=..., path=..., duration_ms=...)
            clear_contextvars()
        resp.headers["x-request-id"] = rid
        return resp
```

`bind_contextvars(request_id=rid)` makes the request_id available to
*every* log call in the request's task without threading it through
manually. Any deep handler that calls `_log.info(...)` gets `request_id`
attached automatically.

`route_path` is the **route template** (`/api/v1/decisions/{id}`), not
the actual URL (`/api/v1/decisions/42`). This keeps Prometheus label
cardinality bounded — we don't want a metric per decision ID.

## Routers

Each router file is a self-contained slice. They share a structure:

1. Pydantic input/output models at the top.
2. `router = APIRouter(prefix="/X", tags=["X"])` declaration.
3. Handlers in CRUD order: GET, POST, PATCH/PUT, special endpoints.

### `pairs.py` — full CRUD example

```python
class PairOut(BaseModel):
    symbol: str
    base_ccy: str
    quote_ccy: str
    active: bool
    display_name: str | None = None
    pip_size: float = 0.0001

class PairCreate(BaseModel):
    symbol: str = Field(..., min_length=5, max_length=16)
    active: bool = True
    display_name: str | None = None

@router.post("", response_model=PairOut, status_code=201)
async def create_pair(payload: PairCreate, session: SessionDep) -> PairOut:
    sym = payload.symbol.upper().replace("/", "_")
    if "_" not in sym or len(sym.split("_")) != 2:
        raise HTTPException(400, "symbol must look like AAA_BBB")
    base, quote = sym.split("_")
    if await session.scalar(select(Pair).where(Pair.symbol == sym)):
        raise HTTPException(409, "pair already exists")
    p = Pair(symbol=sym, base_ccy=base, quote_ccy=quote, pip_size=pip_size(sym),
            active=payload.active, display_name=payload.display_name or f"{base}/{quote}")
    session.add(p)
    await session.commit()
    return PairOut(...)
```

Three patterns to copy:

1. **Input validation in Pydantic** — `Field(..., min_length=5)` is the
   first line of defence.
2. **Input normalisation** *outside* Pydantic — `EUR/USD` → `EUR_USD`.
3. **Domain rules via `HTTPException`** — `404`, `409`, `400` with
   readable messages. The status code is the API contract; the body is
   for humans.

### `risk.py` — live editing of risk limits

```python
class RiskLimitPatch(BaseModel):
    value: Any

@router.put("/limits/{key}", response_model=RiskLimitOut)
async def set_limit(key: str, payload: RiskLimitPatch, session: SessionDep) -> RiskLimitOut:
    r = await session.scalar(select(RiskConfig).where(RiskConfig.key == key))
    if r is None:
        r = RiskConfig(key=key, value=payload.value, description=None)
        session.add(r)
    else:
        r.value = payload.value
    await session.commit()
    return RiskLimitOut(key=r.key, value=r.value, description=r.description)
```

The risk-config table is read by the agent every tick (`load_risk_limits`).
So a UI edit to (e.g.) `risk_per_trade_pct` takes effect on the next
LangGraph tick. No restart, no reload, no event bus needed.

```python
@router.post("/kill-switch", response_model=KillSwitchOut)
async def patch_kill_switch(payload: KillSwitchPatch, session: SessionDep) -> KillSwitchOut:
    breaker = CircuitBreaker()
    if payload.action == "trip":
        await breaker.trip(reason=payload.reason or "manual trip")
    elif payload.action == "reset":
        await breaker.reset(reason=payload.reason or "manual reset")
```

The kill-switch endpoint delegates to `risk/circuit_breaker.py`. The
router doesn't know what the circuit breaker does — it just calls it.

### `decisions.py` — audit surfaces

```python
@router.get("/{decision_id}", response_model=DecisionOut)
async def get_decision(decision_id: int, session: SessionDep) -> DecisionOut:
    d = await session.scalar(select(Decision).where(Decision.id == decision_id))
    if d is None:
        raise HTTPException(404, "decision not found")
    steps = (await session.execute(
        select(DecisionStep).where(DecisionStep.decision_id == decision_id).order_by(DecisionStep.id)
    )).scalars().all()
    reasoning = (await session.execute(
        select(ReasoningLog).where(ReasoningLog.decision_id == decision_id).order_by(ReasoningLog.id)
    )).scalars().all()
    return DecisionOut(
        ...,
        steps=[StepOut(...) for s in steps],
        reasoning=[{"kind": r.kind, "ts": r.ts, "payload": r.payload} for r in reasoning],
    )
```

Notice the explicit fetch of `steps` and `reasoning` separately rather
than eager-loading. We don't want every list-decisions call to drag
the audit blobs along; only the detail view fetches them.

### Supervised approval flow

```python
@router.post("/{decision_id}/approve")
async def approve_decision(decision_id: int, payload: ApprovePayload, session: SessionDep):
    d = await session.scalar(select(Decision).where(Decision.id == decision_id))
    if d is None: raise HTTPException(404, "decision not found")
    if d.outcome != "OPEN":
        raise HTTPException(409, f"decision not in OPEN-pending state (was {d.outcome})")
    d.approved_by = payload.approved_by
    if payload.note:
        d.rationale = f"{d.rationale or ''} | approved: {payload.note}"
    await session.commit()
    return {"status": "approved", "decision_id": str(decision_id)}
```

The approval is recorded; the dispatch is a separate operation
(intentionally — approval and dispatch are different acts). A small
follow-on task can run `fx agent execute-decision <id>` to push the
order through.

### `research.py` — RAG search

```python
@router.get("/search", response_model=list[RAGHit])
async def search(query: str, top_k: int = 6, bank: str | None = None) -> list[RAGHit]:
    if not query.strip():
        raise HTTPException(400, "query must be non-empty")
    try:
        retr = Retriever()
        hits = retr.search(query, top_k=top_k, bank_filter=bank.upper() if bank else None)
    except Exception as e:
        raise HTTPException(503, f"RAG unavailable: {e}") from e
    return [RAGHit(...) for h in hits]
```

`503` if the FAISS index isn't available (yet) — the right status for
"the service exists but is temporarily unable to handle this request".
The frontend Research page handles 503 gracefully.

## OpenAPI

FastAPI emits OpenAPI 3.1 at `/openapi.json` and the Swagger UI at
`/docs` automatically. Every Pydantic model in the routers becomes a
schema; every handler becomes an operation. We get an API spec for
free — including the React client could in principle be generated from
it (we wrote ours by hand for clarity).

## Testing

The integration test:

```python
@pytest.mark.integration
async def test_health_endpoint_returns_ok():
    from fx_agent.api.main import app
    from httpx import ASGITransport, AsyncClient
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/healthz")
    assert r.status_code == 200
```

`ASGITransport(app=app)` is the modern httpx idiom for in-process app
testing — no network, no real server, full ASGI semantics.

## Where to read next

- `08-frontend.md` — how the React app uses these endpoints.
