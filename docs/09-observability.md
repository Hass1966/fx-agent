# 09 — Observability (LGTM + MLflow)

Every layer emits structured JSON logs and Prometheus metrics from day
one. This isn't an afterthought — when something goes wrong at 2am the
only thing between you and a destroyed paper account is a tight feedback
loop.

## Stack

| Tool | Job | Port |
|---|---|---|
| Postgres | source of truth | 5435 |
| Prometheus | time-series metrics | 9091 |
| Grafana | dashboards + log explorer | 3003 |
| Loki | log aggregation | 3101 |
| Promtail | log shipper (sidecar to Loki) | n/a |
| MLflow | experiment tracking | 5003 |
| postgres-exporter | DB metrics for Prometheus | 9187 |

All run via `docker/docker-compose.yml`. The compose file names them
with `fx-` prefixes so they don't clash with Alpha Signal's existing
LGTM stack on the same host.

## Prometheus metrics

The registry lives in `src/fx_agent/metrics.py`. Every counter/gauge
is defined once at module load — never inline.

```python
agent_decisions_total = Counter(
    "fx_agent_decisions_total",
    "Agent decisions emitted",
    labelnames=("pair", "outcome"),
)
prediction_confidence = Gauge(
    "fx_prediction_confidence",
    "Latest prediction confidence by pair",
    labelnames=("pair",),
)
http_request_duration_seconds = Histogram(
    "fx_http_request_duration_seconds",
    "HTTP request duration in seconds",
    labelnames=("method", "route"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
```

### Naming convention

- All metrics start with `fx_` — easy to filter the registry.
- Counters end in `_total`.
- Gauges and histograms reflect their unit (`_seconds`, `_pct`, `_gbp`).
- Labels are bounded — `pair` (~7 values), `agent` (5), `session` (4),
  `outcome` (4). Never put unbounded values in labels (e.g. user IDs).

### How metrics get exposed

Two endpoints serve `/metrics`:

1. **FastAPI app** — `src/fx_agent/api/main.py` mounts a `/metrics`
   handler that calls `metrics.render()` and returns the Prometheus
   text format.
2. **Agent loop** — `src/fx_agent/agents/loop.py` starts a tiny
   `BaseHTTPRequestHandler` on a separate port (`8282` by default) so
   the long-running loop can be scraped without FastAPI.

The Prometheus config has both jobs:

```yaml
- job_name: fx-api
  metrics_path: /metrics
  static_configs:
    - targets: ["host.docker.internal:8181"]
- job_name: fx-agent-loop
  metrics_path: /metrics
  static_configs:
    - targets: ["host.docker.internal:8282"]
```

`host.docker.internal` is the Linux convention for "the host from
inside a container", enabled via `extra_hosts` in compose.

## Structured logging → Loki

`src/fx_agent/logging_setup.py` configures structlog to emit JSON.
The shape is identical across every module:

```json
{"timestamp": "2026-05-26T19:00:00.000Z",
 "level": "info",
 "logger": "fx_agent.execution.orders",
 "event": "execution.order.filled",
 "pair": "EUR_USD",
 "units": 10000,
 "price": 1.0892,
 "request_id": "abc123...",
 "app": "fx-agent"}
```

Two transport paths to Loki:

1. **Containers** (postgres, mlflow, etc.): Promtail uses
   `docker_sd_configs` to discover container stdout and tail it
   directly.
2. **Host-running services** (fx-api, fx-agent-loop, fx-stream): the
   systemd units write to `logs/*.log`. Promtail tails those files via
   the `__path__: /var/log/fx-agent/*.log` config (the directory is
   bind-mounted into Promtail).

The `pipeline_stages` in `promtail-config.yml` parse the JSON line and
promote selected fields to Loki labels:

```yaml
pipeline_stages:
  - json:
      expressions:
        level: level
        logger: logger
        event: event
        request_id: request_id
        pair: pair
        agent: agent
  - labels:
      level:
      logger:
      agent:
      pair:
```

Then in Grafana you can do `{project="fx-agent", agent="risk"}` or
`{pair="EUR_USD"} |= "rejected"` and see exactly what the risk agent
rejected for that pair.

## Grafana dashboards

Five dashboards live under `docker/grafana/dashboards/`:

| File | Story |
|---|---|
| `00-system-health.json` | Are all components up? Request rate, p95 latency, recent logs. |
| `01-trading-pnl.json`   | Equity curve (GBP), daily P&L, open positions table. |
| `02-agent-decisions.json` | Decisions per outcome, recent decisions with rationales. |
| `03-model-quality.json` | Confidence per pair, ECE per model, top-PSI features. |
| `04-risk-bias.json`     | Drawdown vs limit, trade frequency by pair and session (bias detection). |

Each is a plain JSON file Grafana auto-loads on startup via the
provisioning config:

```yaml
# docker/grafana/provisioning/dashboards/dashboards.yml
providers:
  - name: fx-agent
    folder: fx-agent
    type: file
    options:
      path: /var/lib/grafana/dashboards
```

### Mixed data sources in panels

Some panels query Postgres directly because the data isn't conveniently
exposed as a metric:

```json
{
  "type": "table",
  "datasource": {"type": "postgres", "uid": "pg_fxagent"},
  "targets": [{
    "format": "table",
    "rawSql": "SELECT pair, side, units, entry_price, unrealised_gbp, opened_at FROM positions WHERE status='OPEN' ORDER BY opened_at DESC"
  }]
}
```

This is the cleanest way to surface "open positions table" — it's a
row-oriented question, not a time-series question.

The Postgres datasource is provisioned with the same env vars as the
fx-agent app, so the connection just works:

```yaml
- name: Postgres-fxagent
  type: postgres
  url: postgres:5432
  user: ${POSTGRES_USER}
  secureJsonData: { password: ${POSTGRES_PASSWORD} }
```

### Bias monitoring

`04-risk-bias.json` has two panels grouped by `pair` and `session`:

```promql
sum by (pair) (rate(fx_trades_total[1d]))
sum by (session) (rate(fx_trades_total[1d]))
```

If the agent trades EUR_USD 50× per day and NZD_USD 0×, those panels
make it obvious. Same for sessions — if 95% of trades happen in
LONDON, that's a finding either way: opportunity for diversification
or a known regime tilt.

Trade-frequency *by itself* isn't a Responsible-AI metric, but it's
the easiest place to spot systematic skew that you'd then dig into.

## MLflow

MLflow runs as its own service (`fx-mlflow` container). Backend store
is in the fx-agent Postgres instance (separate `mlflow` database
created by migration 0001); artifacts go to the `fx_mlartifacts`
volume.

```yaml
mlflow:
  build:
    context: ./mlflow
  command: >
    mlflow server
    --host 0.0.0.0 --port 5000
    --backend-store-uri postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/mlflow
    --default-artifact-root /mlartifacts
    --serve-artifacts
```

In Python, `start_mlflow_run()` wraps the standard MLflow API:

```python
@contextmanager
def start_mlflow_run(run_name=None):
    settings = get_settings()
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment(settings.mlflow_experiment)
    with mlflow.start_run(run_name=run_name) as run:
        yield run
```

Every `train_pair` call logs:

- `pair`, `rows`, `features` (params)
- `lgbm_val_auc`, `lgbm_val_logloss`, `lgbm_val_brier` (metrics)
- `mlp_val_auc`, `mlp_val_logloss` (metrics)
- `ens_val_ece` — the most important calibration metric
- The booster and MLP artifacts

Browse at `http://localhost:5003`. Filter by `params.pair=EUR_USD` to
see only EUR_USD runs and watch the validation metrics over time.

## Alerting

`src/fx_agent/alerts/` has a three-tier router:

- **CRITICAL** → Telegram + Discord
- **IMPORTANT** → Discord
- **INFO** → email (daily summary)

The dispatcher checks each channel for configuration before sending:

```python
async def send_telegram(text: str) -> bool:
    settings = get_settings()
    token = settings.telegram_bot_token.get_secret_value()
    chat = settings.telegram_chat_id
    if not token or not chat:
        _log.info("alerts.telegram.skipped", reason="not configured")
        return False
    ...
```

Unconfigured channels silently no-op. That's why the system can start
without Telegram/Discord credentials and only require them once you're
ready to wire them up.

The `POST /api/v1/alerts/test` endpoint lets the frontend send a test
alert per tier — useful for verifying credentials end-to-end.

## What to watch in practice

When you log in to Grafana, in this order:

1. **00 System Health** — is everything up? Anything red? Any errors
   in the last 30 min?
2. **01 Trading P&L** — equity curve. Is the drawdown column behaving?
3. **02 Agent Decisions** — what has the agent been doing? Rationales
   live in the table; expand to read.
4. **04 Risk & Bias** — is daily DD near the limit? Are we trading
   disproportionately in one session or one pair?
5. **03 Model Quality** — only if 02 shows behaviour you don't expect.
   PSI > 0.25 on a feature warns of distribution shift; high ECE
   warns of stale calibration.

## Where to read next

- `10-running-it.md` — how to bring all this up from a cold start.
