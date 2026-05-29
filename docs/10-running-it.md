# 10 — Running It

This is the runbook. If you're sitting at the NUC with a fresh clone
of this repo, do these steps in order.

## Prerequisites

Already on the NUC:

- Python 3.12 (`python3 --version`)
- Node 20 + npm
- Docker (`docker --version`) and the `docker compose` plugin
- Ollama running on `:11434` with `llama3.1:8b` and `nomic-embed-text`
  already pulled (`ollama list`)

Not needed for this build:

- NVIDIA CUDA drivers — we run CPU-default. Set `FX_USE_CUDA=1` later
  only after installing them; nothing in the code needs to change.

## 1 — Copy and fill `.env`

```bash
cp .env.example .env
```

Edit the three values that matter:

```
OANDA_API_TOKEN=<your practice token>
OANDA_ACCOUNT_ID=<your practice account id, e.g. 101-004-XXXXXXX-001>
FRED_API_KEY=<your FRED key>
```

The Postgres password defaults are fine for local dev. Change them if
you'd like — just keep `DATABASE_URL` and `DATABASE_URL_SYNC` aligned
with whatever you set.

## 2 — Create the venv and install deps

```bash
make install
```

This:

1. Creates `.venv/` with `python3 -m venv .venv`.
2. Installs the project in editable mode with dev extras.

If you hit a torch / sentence-transformers install issue on a fresh
system, install them in order of size:

```bash
.venv/bin/pip install torch
.venv/bin/pip install sentence-transformers
.venv/bin/pip install -e ".[dev]"
```

## 3 — Bring up the stack

```bash
make up
```

This brings up everything in `docker/docker-compose.yml`:

- `fx-postgres` on `:5435`
- `fx-prometheus` on `:9091`
- `fx-grafana` on `:3003`
- `fx-loki` on `:3101`
- `fx-mlflow` on `:5003`
- `fx-promtail`, `fx-pg-exporter` (no exposed ports)

Watch the start with `make logs` or `docker compose -f docker/docker-compose.yml ps`.

Sanity checks:

```bash
curl -s http://localhost:9091/-/healthy             # prometheus
curl -s http://localhost:3003/api/health            # grafana
curl -s http://localhost:5003                       # mlflow UI HTML
psql -h localhost -p 5435 -U fxagent -d fxagent -c 'SELECT 1'   # postgres
```

Open Grafana at `http://localhost:3003`. Default login `admin/admin`.
Five dashboards under the `fx-agent` folder, auto-provisioned.

## 4 — Apply migrations and seed pairs

```bash
make migrate
```

This runs `alembic upgrade head` and applies:

- `0001_initial_schema` — every table.
- `0002_seed_defaults` — the seven major USD pairs and the risk-config
  defaults (1% / 2% / 5% / 10%).

You can also drop into psql via `make psql` to inspect:

```sql
SELECT key, value FROM risk_config ORDER BY key;
SELECT symbol, active FROM pairs;
```

## 5 — Pull some data

In separate terminals or sequentially:

```bash
make ingest          # OANDA prices + FRED + COT + calendar + central banks
```

Watch the structured logs — each ingest source reports `*.upserted` or
`*.fetch_failed` with details. A clean run finishes in 30–90 seconds
depending on the central-bank scrape latency.

A first-run warning is normal:

- COT may fail with "COT TFF zip not yet published for {year}" if the
  current year hasn't been released yet — we'll pick it up next run.
- Some central banks may return zero new statements if all recent ones
  are already in the DB. That's also fine; we only insert deltas.

Check what landed:

```sql
SELECT pair, COUNT(*) FROM price_bars GROUP BY pair;
SELECT source, COUNT(*) FROM macro_events GROUP BY source;
SELECT bank, COUNT(*) FROM cb_statements GROUP BY bank;
```

## 6 — Build features and the FAISS index

```bash
make rag-ingest      # chunk + embed + Ollama JSON extraction
make features        # snapshot rows per pair
```

`make rag-ingest` is the heaviest step — it runs llama3.1:8b on every
new statement. Expect ~30s per statement on CPU; first run with all
banks may take 5-10 minutes. Subsequent runs are seconds.

Check:

```sql
SELECT COUNT(*) FROM cb_chunks;
SELECT bank, COUNT(*) FROM cb_statements WHERE extracted IS NOT NULL GROUP BY bank;
SELECT pair, COUNT(*) FROM feature_snapshots GROUP BY pair;
```

## 7 — Train baseline models

```bash
make train
```

This loops `train_pair` over the seven majors. Each pair logs to
MLflow with metrics. Open MLflow at `http://localhost:5003` — you
should see one experiment `fx-agent` with seven runs.

The validation metrics worth glancing at:

- `lgbm_val_auc` — > 0.55 is encouraging on FX daily-bar.
- `ens_val_ece` — < 0.05 means well-calibrated.
- `train.insufficient_data` warnings mean a pair has < 80 rows;
  re-run `make ingest` with longer history.

Active model is set in our DB:

```sql
SELECT name, version, pair, val_auc, val_brier, is_active
FROM models WHERE kind='ensemble' AND is_active ORDER BY pair;
```

## 8 — Start the API

```bash
make api
```

Sanity-check:

```bash
curl -s http://localhost:8181/healthz
curl -s http://localhost:8181/api/v1/pairs | jq .
curl -s http://localhost:8181/metrics | head
```

Open Swagger at `http://localhost:8181/docs`.

## 9 — Start the frontend

In another terminal:

```bash
make ui-install      # one-time
make ui              # runs Vite on :5173
```

Open `http://localhost:5173`. Dashboard, Pairs, Decisions, Research,
Settings. The header has a mode toggle (supervised default) and the
kill-switch badge.

## 10 — Start the agent loop

In yet another terminal:

```bash
make agent-loop
```

Watch the logs — every `agent_loop_interval_s` (60s default) you'll see
five `agent.*` events per pair plus an `equity.tick`. The Decisions
feed in the UI updates within seconds.

To run just one tick (e.g. for debugging):

```bash
.venv/bin/python -m fx_agent.cli.main agent tick
```

## Common issues

### `make up` says "port already allocated"

Something else on the host is using the port. Run the port-clash
check from `README.md`:

```bash
for p in 5435 8181 9091 3003 3101 5003; do
  ss -tln 2>/dev/null | grep -q ":$p " && echo "$p IN USE"
done
```

If any are in use, edit `.env` to a free port and `docker compose
down && up` again.

### "OANDA returned 401" at startup

`OANDA_API_TOKEN` or `OANDA_ACCOUNT_ID` is wrong. Practice tokens look
like `1de6f08...-560909d...`; account IDs look like `101-004-XXXXXXX-001`.

### Ollama errors

Verify Ollama is responsive:

```bash
ollama list
curl http://localhost:11434/api/tags
```

If `llama3.1:8b` is missing, pull it: `ollama pull llama3.1:8b`.
Likewise for `nomic-embed-text`.

### "no active ensemble for EUR_USD" warnings

Models haven't been trained yet. Run `make train` first. Until you do,
the Signal agent emits `prob_up=0.5, confidence=0.0` and the Risk
agent rejects with `confidence_below_min`. That's the expected safe
default — no model, no trade.

### Migrations fail with "duplicate database mlflow"

Migration 0001 creates the `mlflow` database via `op.execute("CREATE
DATABASE mlflow")`. If you've already created it manually, the
migration fails. Drop it: `psql -p 5435 -U fxagent postgres -c 'DROP
DATABASE mlflow'` and rerun migrations.

### The frontend shows "no signals"

Order matters: pull data → features → train → start the loop. Until
the loop runs, the `predictions` table is empty and `latestSignals()`
returns `[]`. After one tick you should see rows in `predictions`.

## End-to-end verification

```bash
make verify
```

Runs `fx_agent.cli.main verify`, which:

1. Connects to Postgres.
2. Pings OANDA `get_account_summary` (if creds set).
3. Loads the embedder (sentence-transformers or Ollama).

Output looks like:

```json
{"db": "ok",
 "oanda": "ok balance=250000.0",
 "embeddings": "ok dim=384"}
```

Any `skip` or `fail` shows what's missing.

## Where to read next

- `11-extending-it.md` — how to add a pair, feature, model, or agent
  without churning the rest of the codebase.
