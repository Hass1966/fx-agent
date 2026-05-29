# 08 — Frontend (React 19 + Vite + Tailwind)

The frontend is intentionally small: 5 pages, ~10 components, a single
fetch client. It's a monitoring + control surface, not a trading
terminal. The agent does the trading; the UI tells you what it's doing
and lets you stop it.

## Why these choices

- **React 19** — latest stable, gives us automatic batching and the
  new transition APIs we don't yet exploit. Future-proof rather than
  Next.js with SSR we don't need.
- **Vite** — fast dev server, tiny config, native TS support.
- **Tailwind** — utility-first CSS that produces predictable styles
  without managing a CSS framework. Dark-mode by default via
  `bg-slate-950` on `<body>`.
- **No state library (Redux/Zustand/etc.)** — server state polled via
  a tiny `usePolling` hook; component state is `useState`. Adding a
  state library for ~10 components would be overkill.

## `src/main.tsx` — entry

```tsx
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<App />}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/pairs" element={<Pairs />} />
          <Route path="/research" element={<Research />} />
          <Route path="/decisions" element={<Decisions />} />
          <Route path="/settings" element={<Settings />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </React.StrictMode>,
);
```

A single layout (`App`) with child routes. `StrictMode` double-mounts
components in dev to surface effect-cleanup bugs early.

## `src/api/client.ts` — typed fetch wrapper

A 100-line file that:

1. Wraps `fetch` with JSON handling and error-throwing.
2. Exposes one function per backend endpoint.
3. Exports TypeScript types matching the Pydantic schemas.

```ts
async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const r = await fetch(
    path.startsWith("/api") || path.startsWith("/healthz") ? path : `${API_BASE}${path}`,
    { headers: { "content-type": "application/json", ...(init.headers || {}) }, ...init },
  );
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`HTTP ${r.status}: ${body}`);
  }
  if (r.status === 204) return undefined as T;
  return (await r.json()) as T;
}

export const api = {
  pairs: () => req<Pair[]>("/pairs"),
  togglePair: (symbol, active) => req<Pair>(`/pairs/${symbol}`, {...}),
  prices: (pair, limit = 200) => req<PriceBar[]>(`/prices/${pair}?limit=${limit}`),
  ...
};
```

Two important details:

1. **No global error handler.** Errors throw; components catch where
   they care. Avoids the "silent swallow" anti-pattern.
2. **The Vite dev server proxies `/api` to `http://localhost:8181`**
   (see `vite.config.ts`) so we can use relative URLs in dev.

The TypeScript types mirror the Pydantic models hand-rolled. They
could be generated from `/openapi.json` if we wanted; but with five
small routers, hand-written is faster than maintaining a generator.

## `src/hooks/usePolling.ts`

Most data in this UI lives on the server and changes on its own. So
the right primitive is "poll periodically":

```ts
export function usePolling<T>(fetcher, intervalMs = 5000, deps = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let cancelled = false;
    let timer = null;
    const run = async () => {
      try {
        const d = await fetcher();
        if (!cancelled) { setData(d); setError(null); }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        if (!cancelled) { setLoading(false); timer = setTimeout(run, intervalMs); }
      }
    };
    run();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, deps);
  return { data, error, loading };
}
```

Two patterns worth copying:

1. **`cancelled` flag** — guards against state updates after unmount.
2. **`setTimeout`-based loop** instead of `setInterval`** — guarantees
   the interval is *between* fetches even if a fetch is slow. With
   `setInterval`, slow fetches would stack up.

## Components

### `ModeToggle` (header)

```tsx
const [mode, setMode] = useState<"supervised" | "autonomous" | "?">("?");
useEffect(() => { api.mode().then((m) => setMode(m.mode as any)); }, []);
const toggle = async () => {
  const next = mode === "autonomous" ? "supervised" : "autonomous";
  const m = await api.setMode(next);
  setMode(m.mode as any);
};
```

A single button that toggles between modes. The dot colour
(amber/green) is the visual feedback. We could re-poll on a timer to
catch external changes (e.g. from another browser session), but the
mode rarely changes so on-mount is enough.

### `KillSwitchBadge`

Polls `/api/v1/risk/kill-switch` every 5s. Two-click confirm before
tripping or resetting:

```tsx
const toggle = async () => {
  if (active) {
    if (confirm("Reset kill switch? trading will resume")) {
      await api.killSwitchAction("reset", "ui reset");
    }
  } else if (confirm("Trip kill switch and pause trading?")) {
    await api.killSwitchAction("trip", "ui trip");
  }
};
```

Browser `confirm()` is intentionally jarring — a kill-switch toggle
should never be a misclick.

### `EquityCurve`

Recharts area chart over the equity-curve endpoint:

```tsx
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
  <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #334155", fontSize: 12 }} />
  <Area type="monotone" dataKey="equity" stroke="#10b981" fill="url(#eq)" strokeWidth={1.5} />
</AreaChart>
```

The gradient fill is a Recharts pattern — define a `linearGradient` in
`<defs>`, reference it as `fill="url(#eq)"`. The 5%→95% opacity ramp
gives the chart that "fading underneath the line" look without any
custom drawing.

### `PairsTable`

Live pair list with toggle + add. The add input is local state, the
list is polled state — that combination is common in admin UIs.

### `DecisionFeed`

Linked entries that navigate to `/decisions?focus={id}`. The detail
view (in `Decisions.tsx`) reads `focus` from the URL query string. URL
state lets you copy/paste a link to a specific decision — useful when
you want to share an audit trace.

### `DrawdownGauge` + `RiskPanel`

Two simple read-only widgets driven by `/api/v1/risk/drawdown` and
`/api/v1/risk/limits`. The drawdown bar's colour reflects the SM
state — green/amber/red maps directly to NORMAL/SOFT/HARD.

## `Dashboard.tsx`

Composition over abstraction:

```tsx
return (
  <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
    <div className="lg:col-span-2 space-y-4">
      <Section title="equity"><EquityCurve /></Section>
      <Section title="positions"><PositionsTable /></Section>
      <Section title="signals"><SignalsTable /></Section>
    </div>
    <div className="space-y-4">
      <DrawdownGauge />
      <RiskPanel />
      <DecisionFeed />
    </div>
  </div>
);
```

Tailwind's `grid grid-cols-1 lg:grid-cols-3` is the cleanest way to
get "stacked on mobile, 3-column on desktop" without media queries.

## `Decisions.tsx` — the audit page

The most information-dense page. Two views:

1. A scrolling list of decisions, filterable by pair.
2. When `?focus=ID` is set, a detail view above the list showing every
   step, the inputs/outputs JSON, and the reasoning blobs.

The `<details>` element is HTML-native collapsible — no need for a
JS-driven accordion:

```tsx
<details key={i} className="text-xs border border-slate-800 rounded">
  <summary className="cursor-pointer px-2 py-1 font-mono">
    <span className="text-emerald-300">{s.agent}</span>
    <span className="ml-2 text-slate-500">
      {new Date(s.finished_at).getTime() - new Date(s.started_at).getTime()} ms
    </span>
  </summary>
  <pre className="text-[11px] p-2 overflow-auto bg-slate-950 max-h-64">
    {JSON.stringify({ inputs: s.inputs, outputs: s.outputs }, null, 2)}
  </pre>
</details>
```

The agent's wall-clock latency is shown in the summary. A slow agent
step jumps out visually.

## `Research.tsx`

Two surfaces:

1. **Statements** — paginated list filtered by bank, with the
   LLM-extracted stance inline.
2. **Search** — full-text query against the FAISS index.

When the search returns hits, the score breakdown is exposed:
`score = cos × recency_weight`. Knowing why a hit ranked highly is part
of the audit story for RAG.

## `Settings.tsx`

Live risk-limit editor:

```tsx
const save = async () => {
  setBusy(true);
  try {
    let parsed: unknown = val;
    if (!isNaN(Number(val))) parsed = Number(val);
    else if (val === "true" || val === "false") parsed = val === "true";
    await api.setLimit(limit.key, parsed);
  } finally {
    setBusy(false);
  }
};
```

The cast-to-number-if-it-looks-like-one is deliberate. The backend
stores values as JSONB so we can change a number to a list or vice
versa without a migration — the frontend just has to format the value
correctly on save.

The cell shows a description from the DB. New keys can be added via
the API; the frontend will render them automatically.

## Production build

```bash
make ui-build
```

Produces a static bundle under `frontend/dist`. In a real deployment
you'd serve those statics from FastAPI (or nginx). For this NUC build,
running `npm run dev` is the intended path.

## Where to read next

- `09-observability.md` — Prometheus, Grafana, Loki, MLflow wiring.
