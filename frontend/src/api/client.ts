const API_BASE = "/api/v1";

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const r = await fetch(path.startsWith("/api") || path.startsWith("/healthz") ? path : `${API_BASE}${path}`, {
    headers: { "content-type": "application/json", ...(init.headers || {}) },
    ...init,
  });
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`HTTP ${r.status}: ${body}`);
  }
  if (r.status === 204) return undefined as T;
  return (await r.json()) as T;
}

export const api = {
  // pairs
  pairs: () => req<Pair[]>("/pairs"),
  addPair: (symbol: string) =>
    req<Pair>("/pairs", { method: "POST", body: JSON.stringify({ symbol, active: true }) }),
  togglePair: (symbol: string, active: boolean) =>
    req<Pair>(`/pairs/${symbol}`, { method: "PATCH", body: JSON.stringify({ active }) }),

  // prices
  prices: (pair: string, limit = 200) =>
    req<PriceBar[]>(`/prices/${pair}?limit=${limit}`),

  // signals
  latestSignals: () => req<Signal[]>("/signals/latest"),
  signalHistory: (pair: string) => req<Signal[]>(`/signals/${pair}?limit=200`),

  // decisions
  decisions: (pair?: string, outcome?: string) => {
    const qs = new URLSearchParams();
    if (pair) qs.set("pair", pair);
    if (outcome) qs.set("outcome", outcome);
    return req<Decision[]>(`/decisions?${qs.toString()}`);
  },
  decision: (id: number) => req<Decision>(`/decisions/${id}`),
  approve: (id: number, by: string, note?: string) =>
    req<{ status: string }>(`/decisions/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ approved_by: by, note }),
    }),

  // positions
  positions: (status?: string) =>
    req<Position[]>(`/positions${status ? `?status=${status}` : ""}`),
  equity: (limit = 500) => req<EquityPoint[]>(`/positions/equity?limit=${limit}`),

  // risk
  limits: () => req<RiskLimit[]>("/risk/limits"),
  setLimit: (key: string, value: unknown) =>
    req<RiskLimit>(`/risk/limits/${key}`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
  drawdown: () => req<Drawdown>("/risk/drawdown"),
  killSwitch: () => req<KillSwitch>("/risk/kill-switch"),
  killSwitchAction: (action: "trip" | "reset", reason?: string) =>
    req<KillSwitch>("/risk/kill-switch", {
      method: "POST",
      body: JSON.stringify({ action, reason }),
    }),
  riskEvents: () => req<RiskEvent[]>("/risk/events"),

  // mode
  mode: () => req<{ mode: string }>("/mode"),
  setMode: (mode: "supervised" | "autonomous") =>
    req<{ mode: string }>("/mode", { method: "PUT", body: JSON.stringify({ mode }) }),

  // research
  statements: (bank?: string) =>
    req<Statement[]>(`/research/statements${bank ? `?bank=${bank}` : ""}`),
  searchRAG: (query: string, bank?: string) =>
    req<RAGHit[]>(`/research/search?query=${encodeURIComponent(query)}${bank ? `&bank=${bank}` : ""}`),
};

export type Pair = {
  symbol: string;
  base_ccy: string;
  quote_ccy: string;
  active: boolean;
  display_name?: string;
  pip_size: number;
};
export type PriceBar = { ts: string; open: number; high: number; low: number; close: number; volume: number };
export type Signal = {
  ts: string;
  pair: string;
  prob_up: number;
  confidence: number;
  expected_return: number | null;
  feature_attribution: Record<string, number>;
  model_id: number | null;
  model_name: string | null;
  model_version: string | null;
};
export type Decision = {
  id: number;
  ts: string;
  pair: string;
  outcome: string;
  side: string | null;
  confidence: number | null;
  rationale: string | null;
  requested_units: number | null;
  risk_gbp: number | null;
  mode: string;
  approved_by: string | null;
  steps?: any[];
  reasoning?: any[];
};
export type Position = {
  id: number;
  pair: string;
  side: string;
  units: number;
  entry_price: number;
  stop_loss: number | null;
  take_profit: number | null;
  opened_at: string;
  closed_at: string | null;
  exit_price: number | null;
  status: string;
  realised_gbp: number | null;
  unrealised_gbp: number | null;
};
export type EquityPoint = {
  ts: string;
  equity_gbp: number;
  cash_gbp: number;
  open_pnl_gbp: number;
  realised_pnl_today_gbp: number;
  drawdown_pct: number;
};
export type RiskLimit = { key: string; value: unknown; description: string | null };
export type Drawdown = { state: string; daily_dd_pct: number; monthly_dd_pct: number };
export type KillSwitch = {
  active: boolean;
  triggered_at: string | null;
  reason: string | null;
  requires_manual_reenable: boolean;
};
export type RiskEvent = {
  ts: string;
  kind: string;
  severity: string;
  pair: string | null;
  message: string;
};
export type Statement = {
  id: number;
  bank: string;
  kind: string;
  title: string;
  url: string;
  published_at: string;
  extracted: Record<string, unknown> | null;
};
export type RAGHit = {
  bank: string;
  title: string;
  published_at: string;
  score: number;
  cosine: number;
  recency_weight: number;
  snippet: string;
};
