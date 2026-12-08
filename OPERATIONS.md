# OPERATIONS — fx-agent runbook

A single reference for running, maintaining, and reasoning about this
paper-trading system on the NUC. Captures every instruction, decision,
and caveat from the build/setup session so nothing depends on memory.

> If you're new to the codebase, also read `docs/00-overview.md` and
> `docs/10-running-it.md`. This file is the **runtime** counterpart:
> what's deployed, how to operate it, how to debug it.

---

## 1. What this system is

An autonomous-or-supervised FX paper-trading agent that:

- Trades the seven major USD pairs (EUR_USD, GBP_USD, USD_JPY, USD_CHF,
  USD_CAD, AUD_USD, NZD_USD) against the OANDA **practice** account.
- Decides daily (one tick per minute is the *cadence*; the agent's
  *features* are daily-bar). Pre-event, post-event, and central-bank
  communications all contribute.
- Sizes positions in **GBP** with a 1% per-trade risk budget and four
  hard drawdown limits (2% daily, 5% monthly soft, 10% monthly hard).
- Logs every decision with full reasoning chain to Postgres for audit.

Architecture in one line: `OANDA + FRED + COT + macro calendar + central
bank scrape -> Postgres -> features -> LightGBM+PyTorch ensemble + RAG
stance (Ollama llama3.1:8b) -> LangGraph 5-agent loop -> paper trades`.

For the long version, see `docs/00-overview.md`.

---

## 2. Your credentials (where they live)

All secrets live in `/home/hassan/projects/fx-agent/.env`, which is in
`.gitignore` and never committed.

| Key | Where it's used | Notes |
|---|---|---|
| `OANDA_API_TOKEN` | broker auth | rotate regularly |
| `OANDA_ACCOUNT_ID` | broker account | practice GBP account, starts at £100k |
| `FRED_API_KEY` | macro data | rotate regularly |
| `POSTGRES_PASSWORD` | local Postgres | local-only, set in `.env` |
| Grafana login | `admin / admin` | change via Grafana UI if exposed |

To rotate the OANDA token: log into <https://www.oanda.com> →
**Manage API Access** → revoke + generate new → paste into `.env` →
restart `fx-api` and `fx-agent-loop`.

---

## 3. URLs (from your laptop)

If you're on the same LAN as the NUC (which is `192.168.68.117`):

```
http://192.168.68.117:5173        Dashboard  (React frontend)
http://192.168.68.117:8181/docs   API Swagger
http://192.168.68.117:3003        Grafana    (admin/admin)
http://192.168.68.117:5003        MLflow
http://192.168.68.117:9091        Prometheus
http://192.168.68.117:3101        Loki (no UI, query via Grafana)
```

If you're remote, SSH tunnel everything to your laptop:

```bash
ssh -L 5173:localhost:5173 \
    -L 8181:localhost:8181 \
    -L 3003:localhost:3003 \
    -L 5003:localhost:5003 \
    -L 9091:localhost:9091 \
    hassan@192.168.68.117
```

then open `http://localhost:5173` etc.

---

## 4. What runs where

### Long-running host processes (survive SSH, NOT reboot)

| Service | Launch command | Logs |
|---|---|---|
| `fx-api` | `nohup .venv/bin/uvicorn fx_agent.api.main:app --host 0.0.0.0 --port 8181 > logs/fx-api.log 2>&1 &` | `logs/fx-api.log` |
| `vite` (frontend) | `cd frontend && nohup ./node_modules/.bin/vite --port 5173 --host > ../logs/fx-ui.log 2>&1 &` | `logs/fx-ui.log` |
| `fx-agent-loop` | `nohup .venv/bin/python -m fx_agent.cli.main agent run > logs/fx-agent-loop.log 2>&1 &` | `logs/fx-agent-loop.log` |
| `fx-stream` (optional) | `nohup .venv/bin/python -m fx_agent.cli.main stream > logs/fx-stream.log 2>&1 &` | `logs/fx-stream.log` |

### Docker containers (survive reboot if Docker daemon does)

Compose file: `docker/docker-compose.yml`.

```
fx-postgres        :5435   data store
fx-prometheus      :9091   metrics
fx-grafana         :3003   dashboards
fx-loki            :3101   logs
fx-mlflow          :5003   experiment tracking
fx-pg-exporter     :9187   postgres metrics for prometheus
fx-promtail        -       log shipper to Loki
```

### Cron jobs (`crontab -l`)

```cron
15 22 * * *  cd /home/hassan/projects/fx-agent && .venv/bin/python -m fx_agent.cli.main ingest --all       >> logs/cron-ingest.log    2>&1
30 22 * * *  cd /home/hassan/projects/fx-agent && .venv/bin/python -m fx_agent.cli.main features --build  >> logs/cron-features.log  2>&1
 0 23 * * *  cd /home/hassan/projects/fx-agent && .venv/bin/python -m fx_agent.cli.main rag ingest --limit 50 >> logs/cron-rag.log    2>&1
30 23 * * 0  cd /home/hassan/projects/fx-agent && .venv/bin/python -m fx_agent.cli.main train --all       >> logs/cron-train.log     2>&1
```

What they do:

- **22:15** — nightly market-data refresh from OANDA + FRED + CFTC COT + ForexFactory calendar + 8 central bank scrapers.
- **22:30** — rebuild feature snapshots from the refreshed data.
- **23:00** — re-scrape and LLM-extract any new central bank statements.
- **23:30 Sundays only** — full ensemble retrain across all 7 pairs.

(All in UTC. The NUC's TZ is Europe/London but cron uses local time; the
schedules are tight enough for either to work since they run after
markets close.)

---

## 5. Start the whole thing from cold (after reboot or everything killed)

In order. The exact same as `docs/10-running-it.md` but condensed.

```bash
cd /home/hassan/projects/fx-agent

# 1. docker stack (postgres + LGTM + mlflow)
docker compose -f docker/docker-compose.yml --env-file .env up -d

# 2. wait for postgres healthcheck (~10s)
sleep 10

# 3. apply migrations (idempotent — safe to re-run)
.venv/bin/alembic upgrade head

# 4. start fx-api in background
nohup .venv/bin/uvicorn fx_agent.api.main:app --host 0.0.0.0 --port 8181 > logs/fx-api.log 2>&1 &

# 5. start frontend in background
cd frontend && nohup ./node_modules/.bin/vite --port 5173 --host > ../logs/fx-ui.log 2>&1 &
cd ..

# 6. start the agent loop (the thing that ticks every 60s)
nohup .venv/bin/python -m fx_agent.cli.main agent run > logs/fx-agent-loop.log 2>&1 &

# (cron schedule is already installed — no action needed)
```

Verify in 30 seconds:

```bash
curl -s http://localhost:8181/healthz                         # {"status":"ok"}
curl -s http://localhost:5173 | head -c 80                    # <!doctype html>...
pgrep -fa "agent run|uvicorn fx_agent|vite --port"            # 3 processes
docker compose -f docker/docker-compose.yml ps                # all 7 Up
```

If anything's red, check section **§11 Troubleshooting** below.

---

## 6. Stop everything cleanly

```bash
cd /home/hassan/projects/fx-agent
pkill -f "agent run"
pkill -f "rag ingest"        # if running
pkill -f "stream"            # only if started
pkill -f "uvicorn fx_agent"
pkill -f "vite --port 5173"
docker compose -f docker/docker-compose.yml down
```

`docker compose down -v` would also delete the volumes (Postgres, Prometheus,
Grafana, Loki, MLflow artifacts). **Don't do that** unless you want a clean
slate — you'd lose every decision, prediction, equity row, and trained model.

---

## 7. Status checks (the 30-second look)

```bash
cd /home/hassan/projects/fx-agent

# host processes
pgrep -fa "agent run|uvicorn fx_agent|vite --port|rag ingest"

# docker stack
docker compose -f docker/docker-compose.yml ps

# is the agent loop actually ticking?
PGPASSWORD=fxagent_local_dev_pw psql -h localhost -p 5435 -U fxagent -d fxagent -c \
  "SELECT MAX(ts) AS last_equity, COUNT(*) AS rows FROM equity_curve;"

# growth in the last 5 minutes
PGPASSWORD=fxagent_local_dev_pw psql -h localhost -p 5435 -U fxagent -d fxagent -c "
  SELECT
    COUNT(*) FILTER (WHERE ts > now() - interval '5 minutes') AS decisions_last_5min,
    COUNT(*) AS decisions_total
  FROM decisions;"

# tail the loop log
tail -20 logs/fx-agent-loop.log
```

A healthy system shows `decisions_last_5min` in the range of 35 (7 pairs × 5 ticks).

---

## 8. Reading the dashboard

http://192.168.68.117:5173 — five pages, controlled from the header.

### Dashboard (default)

- **Equity (GBP)** — area chart of the GBP balance over time. Currently
  flat at £100k (OANDA practice starting balance, no trades opened).
- **Open positions** — table; empty until autonomous mode opens trades
  or you approve one in supervised mode.
- **Latest signals** — most recent `prob_up` and `confidence` per pair
  from the active ensemble model.
- **Right column** — Monthly drawdown gauge, risk panel (current DD vs
  limits), recent decisions feed.

### Pairs

Toggle which pairs the agent trades. Add new pairs (e.g. EUR_GBP) by
typing the OANDA symbol and clicking **add**. The agent picks them up
on the next tick. Train a model for the new pair before expecting
useful signals: `.venv/bin/python -m fx_agent.cli.main train --pair EUR_GBP`.

### Decisions

Filter by pair; click a row to see the full **reasoning chain** for
that tick:
- All 5 agent steps with inputs/outputs as JSON.
- LLM raw extractions and RAG hits ("reasoning blobs").
- Wall-clock latency per step.

In supervised mode, OPEN-pending decisions get an **"approve & dispatch"**
button. Approval is recorded; dispatch via `fx agent execute-decision <id>`
(small follow-on script — wire it up when you start approving).

### Research

- **Statements** — list of every central-bank statement scraped, with
  hawkishness score (-1 dovish to +1 hawkish), rate direction, and
  one-line summary from the LLM.
- **Search** — free-text RAG query against the FAISS index, with
  per-hit cosine score and recency decay broken out.

### Settings

Live edit of risk-config keys. Changes take effect on the **next tick**
(the agent reads `risk_config` every tick — no restart needed). The
keys that matter most day-to-day:

| Key | What it does | Default |
|---|---|---|
| `risk_per_trade_pct` | Max equity-at-risk per single position | 0.01 (1%) |
| `daily_drawdown_hard_pct` | When crossed: flatten + halt for the day | 0.02 (2%) |
| `monthly_drawdown_soft_pct` | When crossed: halve per-trade risk | 0.05 (5%) |
| `monthly_drawdown_hard_pct` | When crossed: halt, manual re-enable | 0.10 (10%) |
| `min_signal_confidence` | Below this, agent won't propose a trade | 0.55 |
| `max_open_positions` | Soft cap on simultaneous positions | 7 |
| `correlation_high_threshold` | \|rho\| above this clusters pairs for sizing | 0.6 |

### Header controls

- **Mode toggle** — supervised (amber dot) ↔ autonomous (green dot).
  Stored in DB; UI changes take effect on the next tick.
- **Kill switch badge** — click to manually trip or reset. When tripped,
  all new trades are rejected until reset.

---

## 9. Daily / weekly maintenance

You shouldn't need to touch this often, but here's the cycle:

### Each morning (30 seconds)

1. Open the dashboard.
2. Check the equity curve is *moving* (new ticks every minute).
3. Check the decisions feed shows recent timestamps.
4. Glance at the drawdown gauge — should be NORMAL/green.

### Each week

1. Glance at MLflow (<http://192.168.68.117:5003>) → experiment `fx-agent`.
2. Sort runs by `start_time` descending. The Sunday-night retrain
   creates a new run per pair.
3. Compare `lgbm_val_auc` and `ens_val_ece` to the previous run.
4. If a pair's AUC drops below 0.5, consider widening the feature window
   (more historical data) before next retrain.

### If you see warnings in `logs/fx-agent-loop.log`

- `agents.comms.retriever_failed` — FAISS index missing or corrupt;
  rerun `.venv/bin/python -m fx_agent.cli.main rag ingest --limit 100`.
- `loop.pricing_failed` — OANDA hiccup; benign if not repeated.
- `loop.pnl_failed` — likely fx-conversion couldn't reach OANDA; benign.
- Repeated `BrokerDisconnected` — token expired or revoked; rotate.

### When OANDA changes a central-bank URL (the websites drift)

You'll see `cb.list_failed` in logs. Fix:

1. Open the bank's website manually, find the new index URL.
2. Edit the scraper file: `src/fx_agent/data/central_banks/<bank>.py`.
3. Rerun: `.venv/bin/python -m fx_agent.cli.main ingest --cb`.

Each scraper is small and self-contained — see `docs/02-data-layer.md`
section "central_banks/" for the pattern.

---

## 10. Common operations

### Pause all trading immediately

UI: click the **kill switch badge** in the header → "Trip kill switch".

Or API:

```bash
curl -X POST http://localhost:8181/api/v1/risk/kill-switch \
  -H 'content-type: application/json' \
  -d '{"action":"trip","reason":"manual"}'
```

To resume:

```bash
curl -X POST http://localhost:8181/api/v1/risk/kill-switch \
  -H 'content-type: application/json' \
  -d '{"action":"reset","reason":"manual"}'
```

### Switch to autonomous mode

UI: click the mode toggle (amber → green). Or:

```bash
curl -X PUT http://localhost:8181/api/v1/mode \
  -H 'content-type: application/json' \
  -d '{"mode":"autonomous"}'
```

In autonomous mode, when the Risk agent approves a trade, the Execution
agent immediately submits it to OANDA. In supervised, it waits for an
explicit approval via the Decisions page.

### Change a risk limit at runtime

UI: Settings page → edit the value, click **save**.

API:

```bash
curl -X PUT http://localhost:8181/api/v1/risk/limits/min_signal_confidence \
  -H 'content-type: application/json' \
  -d '{"value":0.52}'
```

### Add a new currency pair

UI: Pairs page → enter symbol (e.g. `EUR_GBP`) → **add**.

Then train a model for it:

```bash
.venv/bin/python -m fx_agent.cli.main train --pair EUR_GBP
```

Until trained, the agent will REJECT all decisions for that pair
("no active model"). After training, the next tick will use it.

### Trigger a one-off ingest / feature build / retrain

```bash
cd /home/hassan/projects/fx-agent
.venv/bin/python -m fx_agent.cli.main ingest --all      # all sources
.venv/bin/python -m fx_agent.cli.main ingest --prices   # just OANDA candles
.venv/bin/python -m fx_agent.cli.main rag ingest --limit 100
.venv/bin/python -m fx_agent.cli.main features --build
.venv/bin/python -m fx_agent.cli.main train --all
.venv/bin/python -m fx_agent.cli.main train --pair EUR_USD
.venv/bin/python -m fx_agent.cli.main agent tick        # one orchestrator tick
```

### Inspect a specific decision

UI: Decisions page → click the row → see the agent steps and reasoning.

Or via DB:

```bash
PGPASSWORD=fxagent_local_dev_pw psql -h localhost -p 5435 -U fxagent -d fxagent
```

```sql
SELECT ts, pair, outcome, side, confidence, rationale
FROM decisions ORDER BY ts DESC LIMIT 20;

SELECT agent, finished_at - started_at AS dur, outputs
FROM decision_steps WHERE decision_id = <id> ORDER BY id;
```

---

## 11. Troubleshooting

### "Equity curve hasn't updated in 10 minutes"

```bash
pgrep -fa "agent run"
# if nothing: relaunch
cd /home/hassan/projects/fx-agent
nohup .venv/bin/python -m fx_agent.cli.main agent run > logs/fx-agent-loop.log 2>&1 &
tail -20 logs/fx-agent-loop.log
```

### "Frontend won't load / cors error"

```bash
pgrep -fa "vite --port 5173"
# if nothing:
cd /home/hassan/projects/fx-agent/frontend
nohup ./node_modules/.bin/vite --port 5173 --host > ../logs/fx-ui.log 2>&1 &
```

### "API /healthz returns 000"

```bash
pgrep -fa "uvicorn fx_agent"
# if nothing:
cd /home/hassan/projects/fx-agent
nohup .venv/bin/uvicorn fx_agent.api.main:app --host 0.0.0.0 --port 8181 > logs/fx-api.log 2>&1 &
tail -20 logs/fx-api.log
```

### "Postgres connection refused"

```bash
docker compose -f docker/docker-compose.yml ps    # is fx-postgres healthy?
# if not:
docker compose -f docker/docker-compose.yml up -d
```

### "Migrations fail with 'database mlflow already exists'"

That's fine — the migration is idempotent and creates `mlflow` only if missing.
If you re-init from scratch, drop the database first:

```bash
PGPASSWORD=fxagent_local_dev_pw psql -h localhost -p 5435 -U fxagent -d postgres -c "DROP DATABASE IF EXISTS mlflow"
.venv/bin/alembic upgrade head
```

### "MLflow says 'Could not establish connection'"

Container is up but the `mlflow` database wasn't created yet. Run
migrations first (above), then `docker restart fx-mlflow`.

### "Grafana dashboards are empty"

The agent loop hasn't been running long enough yet to produce data
in the underlying tables, or Prometheus hasn't scraped fx-api yet.
Wait 2 minutes. If still empty, check the Prometheus targets page
(<http://localhost:9091/targets>) — fx-api should show `UP`.

### "Ollama returns timeout / 503"

```bash
ollama list                          # is the daemon up?
curl -s http://localhost:11434/api/tags
ollama pull llama3.1:8b              # re-pull if missing
ollama pull nomic-embed-text
```

### "I deleted .env by accident"

The example template is in `.env.example`. Copy it and re-paste:

- OANDA token: regenerate via OANDA UI → "Manage API Access".
- OANDA account ID: shown in the OANDA practice account dashboard.
- FRED key: regenerate at <https://fred.stlouisfed.org/docs/api/api_key.html>.
- Postgres password: the value used when the Docker volume was created (or change it and recreate the volume).

---

## 12. Bugs fixed during the build/setup (so old logs make sense)

Five real issues were found and fixed during execution. If you see
mentions of these in older logs, they were already patched:

1. **`CREATE DATABASE mlflow` in Alembic migration** — PostgreSQL forbids
   CREATE DATABASE inside a transaction. Moved to `migrations/env.py`
   using an AUTOCOMMIT engine that runs before Alembic begins its
   transaction.

2. **`asyncio.run` in a dict-comprehension** — each call spun up a new
   event loop, but the asyncpg pool was bound to the first one. Fixed
   `features` CLI to wrap the whole pair loop in one `asyncio.run`.

3. **PyTorch MLP receiving NaN features** — `BCELoss` rejects NaN
   targets/predictions. LightGBM tolerates NaN natively, but the MLP
   doesn't. Added `np.nan_to_num` in `build_meta_features` (`ml/ensemble.py`).

4. **MLflow artifact upload trying to write `/mlartifacts`** — the
   MLflow server returns a docker-internal artifact root that the host
   client can't write to. Wrapped artifact upload in try/except so
   training succeeds even when artifact log fails. Local checkpoints
   in `models/checkpoints/` are the source of truth anyway.

5. **JSONB rejecting `NaN` in `feature_attribution`** — Postgres JSONB
   disallows non-finite float tokens. Added `_safe()` scrubber in
   `ml/predict.py` to coerce NaN/inf to 0.0 before persisting.

6. **OANDA `AccountSummary` Pydantic model missing `NAV` alias** — the
   field is `NAV` (uppercase) in OANDA's response, not `nav`. Added the
   alias in `data/oanda/rest.py`.

If you grep the diff against the initial commit, these are the only
non-cosmetic edits made during the live run.

---

## 13. What's intentionally NOT running

### `fx-stream` (OANDA pricing stream)

The daily-bar agent doesn't need it. It would only matter for:
- Real-time kill switch on broker disconnect.
- Future intraday extensions.

To turn it on:

```bash
cd /home/hassan/projects/fx-agent
nohup .venv/bin/python -m fx_agent.cli.main stream > logs/fx-stream.log 2>&1 &
```

### `fx-prefect` (Prefect scheduler)

We installed plain cron instead (simpler, no extra daemon). The Prefect
flows in `src/fx_agent/scheduling/flows.py` are still valid and can be
used by running:

```bash
sudo systemctl enable --now fx-prefect.service   # requires systemd install first
```

### Alerting (Telegram / Discord / email)

The dispatcher is wired but the credentials are blank in `.env`. To
turn on:

1. Telegram: create a bot via BotFather, get the bot token and your
   chat ID. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`.
2. Discord: server settings → Integrations → Webhooks → create.
   Paste the URL into `DISCORD_WEBHOOK_URL`.
3. Email: SMTP host/user/password into `EMAIL_*` vars.

Restart `fx-api` and `fx-agent-loop`. Test with:

```bash
curl -X POST http://localhost:8181/api/v1/alerts/test \
  -H 'content-type: application/json' \
  -d '{"tier":"important","title":"hello","body":"test from fx-agent"}'
```

### Persistent systemd services (survive reboot)

The unit files are in `deploy/systemd/`. To install:

```bash
sudo bash deploy/install-services.sh
sudo systemctl enable --now fx-api.service
sudo systemctl enable --now fx-agent-loop.service
# optional:
sudo systemctl enable --now fx-stream.service
sudo systemctl enable --now fx-prefect.service
```

After installing, the `nohup ...` background launches from §5 are no
longer needed — systemd will keep them up across reboots. You'd
still kill the nohup'd processes one last time before enabling the
units, so they don't double up.

---

## 14. Caveats and honest limitations

- **Models are weak right now.** Trained on 500 daily bars (~2 years)
  with no RAG sentiment features (the first ingest happened before the
  first extraction). The Sunday-night retrain (cron, 23:30 UTC) will
  pick up real sentiment features and should improve significantly.
- **AUC under 0.55 for half the pairs.** Expected for a baseline.
  The infrastructure is the moat, not the v1 model. Add features
  (see `docs/11-extending-it.md`) and retrain.
- **No live trading guard.** `OANDA_ENV=live` is *refused* in the
  config validator, but be careful to never paste a live token.
  Practice tokens look identical in format, so the env-var name is
  your safety net.
- **No backup of the Docker volumes.** If the NUC disk dies, you lose
  everything. Not an issue for paper trading but worth knowing.
- **The two central banks that 403/404'd during ingest** (BoE, RBNZ)
  will keep failing until their scrapers are updated. Decisions still
  work without their stance — sentiment features default to 0.0.

---

## 15. Tomorrow's first 15 minutes

A quick check-in routine:

1. Open <http://192.168.68.117:5173>.
2. Equity curve — should have ~1,400 ticks (60s cadence × 24h), still
   flat at £100k because supervised mode + low confidence = no trades.
3. Decisions feed — scroll. Most will be REJECT. Click one to see
   the full reasoning. Note: the Calendar step shows upcoming events;
   the Communications step shows CB stance scores; the Signal step
   shows `prob_up` and feature attribution; the Risk step shows the
   sizing decision (or rejection reason).
4. Research page → Statements. By morning the RAG ingest should be
   done — stance values should be visible.
5. If you want to see *actual* trades happen, either:
   - Drop `min_signal_confidence` to 0.51 in Settings (you'll see more
     OPEN-pending decisions in the feed).
   - Flip the mode toggle to **autonomous**. Trades will execute
     automatically when Risk approves. The 1% per-trade risk and the
     drawdown circuit breakers still apply.
6. Glance at Grafana — Trading P&L dashboard.

If the equity curve is empty/flat for the whole day, run §7 status
checks; the agent loop probably died and needs relaunching per §5.

---

## 16. Where the code lives

```
fx-agent/
├── src/fx_agent/        Python source — one package per layer
├── frontend/            React + Vite + Tailwind
├── docker/              compose file + Prometheus/Grafana/Loki/MLflow configs
├── deploy/systemd/      unit files for permanent install
├── migrations/          Alembic
├── tests/               pytest
├── docs/00-overview.md  ← architecture and rationale
│   ├── 01-python-foundations.md   Python idioms with examples
│   ├── 02-data-layer.md            every file in src/fx_agent/data/
│   ├── 03-feature-engineering.md   feature pipeline walkthrough
│   ├── 04-ml-pipeline.md           LightGBM + MLP + isotonic
│   ├── 05-rag-layer.md             chunk + embed + FAISS + Ollama
│   ├── 06-agentic-layer.md         the LangGraph agents
│   ├── 07-service-layer.md         FastAPI routers
│   ├── 08-frontend.md              React structure
│   ├── 09-observability.md         Prometheus/Grafana/Loki/MLflow
│   ├── 10-running-it.md            from-scratch runbook (cold start)
│   └── 11-extending-it.md          recipes (add pair, feature, model, agent)
├── README.md            top-level summary
└── OPERATIONS.md        this file
```

Read order if you want to learn: `00 → 01 → 02 → 03 → 04 → 05 → 06 →
07 → 08 → 09 → 10 → 11`. The docs are written assuming you read them
side-by-side with the actual code in `src/`.

---

## 17. One-liner cheat sheet

```bash
cd /home/hassan/projects/fx-agent

# start everything cold
docker compose -f docker/docker-compose.yml --env-file .env up -d && \
sleep 10 && \
.venv/bin/alembic upgrade head && \
nohup .venv/bin/uvicorn fx_agent.api.main:app --host 0.0.0.0 --port 8181 > logs/fx-api.log 2>&1 & \
(cd frontend && nohup ./node_modules/.bin/vite --port 5173 --host > ../logs/fx-ui.log 2>&1 &) && \
nohup .venv/bin/python -m fx_agent.cli.main agent run > logs/fx-agent-loop.log 2>&1 &

# stop everything
pkill -f "agent run|rag ingest|stream|uvicorn fx_agent|vite --port 5173"; \
docker compose -f docker/docker-compose.yml down

# status check
pgrep -fa "agent run|uvicorn fx_agent|vite --port" && \
docker compose -f docker/docker-compose.yml ps && \
PGPASSWORD=fxagent_local_dev_pw psql -h localhost -p 5435 -U fxagent -d fxagent -c \
  "SELECT MAX(ts) AS last_tick, COUNT(*) FROM equity_curve;"
```

---

*Last updated: 2026-05-28, during the live build + commissioning session.*
*Update this file (not just memory) whenever you change how the system
runs — that's the whole point.*
