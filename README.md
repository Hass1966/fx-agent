# fx-agent

Event-driven FX paper-trading agent for the seven major USD pairs. Runs locally
on a NUC against the OANDA **practice** account. Base currency is **GBP**;
all P&L and equity are GBP-converted.

## At a glance

| Layer | What | Where |
|---|---|---|
| Ingestion | OANDA REST + stream, FRED, CFTC COT, macro calendar, 8 central bank scrapers | `src/fx_agent/data/` |
| Features  | Price/macro/positioning/event/sentiment | `src/fx_agent/features/` |
| ML        | LightGBM baseline + PyTorch ensemble, MLflow-tracked | `src/fx_agent/ml/` |
| RAG       | sentence-transformers + FAISS + Ollama (llama3.1:8b) for CB stance extraction | `src/fx_agent/rag/` |
| Agents    | LangGraph: Calendar, Communications, Signal, Risk, Execution | `src/fx_agent/agents/` |
| Risk      | 1% / 2% / 5% / 10% limits, correlation-aware sizing, kill switch | `src/fx_agent/risk/` |
| Execution | OANDA practice orders, reconcile, GBP P&L | `src/fx_agent/execution/` |
| API       | FastAPI async, structured logs, Prometheus metrics | `src/fx_agent/api/` |
| Frontend  | React 19 + Vite + Tailwind | `frontend/` |
| Obs       | Prometheus, Grafana, Loki, MLflow (Docker Compose) | `docker/` |

## Ports

```
Postgres   5435   FastAPI    8181   Prometheus 9091
Grafana    3003   Loki       3101   MLflow     5003
Vite dev   5173   Ollama     11434  (reused)
```

These avoid the existing Alpha Signal services on this host.

## Quickstart

```bash
cp .env.example .env          # fill OANDA + FRED + DB password
make install                  # create .venv, install deps
make up                       # docker compose: postgres + LGTM + mlflow
make migrate                  # alembic upgrade head
make rag-ingest               # scrape central banks + build FAISS index
make ingest                   # pull prices, FRED, COT, calendar
make features                 # build feature snapshots
make train                    # train LightGBM + PyTorch ensemble
make api                      # FastAPI on :8181
make ui                       # React on :5173
make agent-loop               # LangGraph orchestrator (separate terminal)
make stream                   # OANDA pricing stream consumer (separate terminal)
```

See `docs/10-running-it.md` for the full runbook and verification steps.

## Safety

- `OANDA_ENV=live` is **refused** at startup. Practice only.
- Per-trade, daily, monthly soft & hard drawdown limits are enforced in
  `src/fx_agent/risk/` and cannot be exceeded by the agent regardless of
  model confidence.
- Broker disconnect triggers immediate position close + pause via
  `src/fx_agent/risk/kill_switch.py`.
- Every agent decision and its full chain of reasoning is written to Postgres
  for Responsible-AI audit.

## Day-to-day operations

For running, maintaining, and debugging the live system on this NUC —
including the OANDA account ID, cron schedule, troubleshooting tree,
and how to restart everything after a reboot — see **`OPERATIONS.md`**.

## Learning the codebase

12 tutorial documents in `docs/` are the recommended way to read this repo.
Start at `docs/00-overview.md`.

## Layout

See `docs/00-overview.md` for the directory map and the rationale behind each
module boundary.

## Verification status

- Unit-test suite (86 tests covering config, FX-to-GBP arithmetic, the four
  risk-limit budgets, drawdown logic, close-on-flip, correlation cluster
  sizing, feature engineering, isotonic calibration & ECE, backtesting, the
  live signal path, RAG chunker, alerts router): **passing**, and run by
  GitHub Actions (`.github/workflows/ci.yml`) on every push and pull request.
- Full install (`make install`) pulls the heavier deps (`torch`,
  `sentence-transformers`, `lightgbm`, `faiss-cpu`, `langgraph`, `fastapi`,
  `mlflow`, `prefect`) which are required to run training, the agent loop,
  and the API.
- Integration tests (`pytest -m integration`) require the Docker stack to be
  up (`make up && make migrate`).
