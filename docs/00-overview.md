# 00 — Overview

## What this system does

`fx-agent` is an event-driven FX paper-trading agent. It runs locally on
a NUC, paper-trades the seven major USD pairs against the OANDA practice
account, and combines:

- A **classical ML stack** (LightGBM baseline + small PyTorch ensemble on
  top, isotonic-calibrated, MLflow-tracked).
- A **RAG layer** over the eight major central banks' statements,
  feeding a small structured-extraction LLM step (Ollama `llama3.1:8b`)
  whose outputs become engineered features.
- A **LangGraph agentic loop** with five agents (Calendar,
  Communications, Signal, Risk, Execution) that runs on a fixed cadence
  and writes a complete audit trail of every decision to Postgres.
- A **risk core** with four hard limits — 1% per trade, 2% daily DD,
  5% monthly soft DD, 10% monthly hard DD — plus correlation-aware
  sizing and a kill switch that flattens on broker disconnect.
- A **React 19 frontend** for monitoring (dashboard), control (mode
  toggle, kill switch), pairs management, research (RAG search and CB
  stance), and settings (live risk-limit editing).
- The **LGTM observability stack** (Loki + Grafana + Tempo-replacement
  via direct postgres + MLflow) — every component emits Prometheus
  metrics and structured JSON logs.

## Why these design choices

| Decision | Why |
|---|---|
| **Daily-bar + event-driven, not intraday** | The thesis is that macro events and central-bank communications drive G10 FX over multi-day horizons. Daily bars filter most noise and let us train calibrated classifiers on workable sample sizes. Pre-event positioning is added explicitly via event features rather than emergent from intraday data. |
| **LightGBM + PyTorch ensemble** | LightGBM gives strong tabular performance with native missing-value handling and clean feature importance. A small MLP on top of LightGBM's probability + the same features captures smooth interactions LightGBM misses. The ensemble's calibration matters more than its raw AUC for this use case — sizing depends on probability being meaningful. |
| **Isotonic over Platt calibration** | Probability calibration is the difference between "the model is right when it says 65%" and "the model says 65% when it means 55%". Sizing multiplies confidence by capital — bad calibration = systematic risk. Isotonic is non-parametric, handles boundary saturation, and is cheap to fit per pair. |
| **LangGraph for the agentic layer** | A graph of typed agents with shared state is the natural fit for the "calendar -> comms -> signal -> risk -> execute" pipeline. Every step's input and output is persisted, which is the foundation for Responsible-AI audit. |
| **Ollama running locally, llama3.1:8b** | The RAG extractor only needs structured JSON output — `format: "json"` plus llama3.1:8b is sufficient and stays on the NUC. No external API spend and no data egress. |
| **OANDA practice, GBP-denominated** | Paper-only. The account base currency is GBP; every P&L number flows through `fx_conversion.py` so the dashboard always shows GBP regardless of which crosses are open. |
| **Postgres for everything trade-side** | One source of truth, one transaction boundary. FAISS is a sidecar that can be rebuilt from `cb_chunks`. MLflow has its own DB and artifact volume. |
| **Prefect, not Airflow** | Local-first, code-native, ephemeral server mode. No separate metadata DB or scheduler container required for a NUC-scale deployment. |
| **No Redis** | We don't have an intraday tick volume that warrants it. Postgres + in-process asyncio is sufficient for the cadences we care about. (Alpha Signal already owns the host's 6379 anyway.) |
| **Postgres on 5435, not 5434** | Alpha Signal already uses 5434. We deliberately use a separate DB instance on a separate port to keep blast radius small. |
| **Mode toggle (supervised / autonomous)** | When you're new to the agent's behaviour you want to vet every order before it submits. When you trust it, autonomous frees you up. Toggle is in the DB (`risk_config.agent_mode_override`) so it persists and is UI-editable. |

## End-to-end data flow

```
                            ┌──────────────────────────────────────┐
                            │  Prefect schedule (or `make ingest`) │
                            └──────────────────────────────────────┘
                                          │
        ┌─────────────────────────────────┼─────────────────────────────────┐
        ▼                ▼                ▼                ▼                ▼
   OANDA REST          FRED            CFTC COT         Calendar       Central banks
   candles +           macro &         (weekly)         (FF JSON       (HTML scrape +
   account             rates                            or HTML)        PDF parse)
        │                │                │                │                │
        ▼                ▼                ▼                ▼                ▼
                               postgres @ 5435  (single source of truth)
                                          │
                                          ▼
                                  feature pipeline
                                  (per pair, JSONB)
                                          │
                                          ▼
                        ┌─────────────────┴─────────────────┐
                        ▼                                   ▼
                  ML training (MLflow)                RAG ingest:
                  - LightGBM                          chunk → embed → FAISS
                  - PyTorch MLP                       Ollama JSON extract
                  - isotonic calibrator                       │
                        │                                   ▼
                        │                          extracted stance per
                        ▼                          statement (JSONB)
                  prediction(pair)                          │
                        │                                   │
                        └────────────────┬──────────────────┘
                                         ▼
                             LangGraph orchestrator loop
              (Calendar → Communications → Signal → Risk → Execution)
                                         │
                ┌────────────────────────┼────────────────────────┐
                ▼                        ▼                        ▼
        order submission              decision row +         Prometheus
        (OANDA practice)              full reasoning         metrics +
                                      audit chain            structured logs
                                                                     │
                                                                     ▼
                                                              Loki + Grafana
```

## Repo layout (one-line tour)

```
fx-agent/
├── pyproject.toml             dependencies, ruff, mypy, pytest config
├── Makefile                   single entrypoint to everything
├── README.md                  quickstart
├── docker/                    LGTM + Postgres + MLflow compose stack
├── deploy/systemd/            unit files for the four long-running services
├── alembic.ini, migrations/   DB migrations (0001 schema, 0002 seed)
├── src/fx_agent/
│   ├── config.py              Pydantic Settings (env -> typed object)
│   ├── constants.py           pairs, sessions, BASE_CURRENCY
│   ├── logging_setup.py       structlog → JSON → Promtail → Loki
│   ├── metrics.py             prometheus_client registry
│   ├── exceptions.py          domain hierarchy: Risk/Broker/ML/RAG/Agent
│   ├── db/
│   │   ├── engine.py          async SQLAlchemy engine + session factory
│   │   └── models/            one file per concern (instruments, prices,
│   │                          features, events, communications, ml,
│   │                          decisions, trading, risk)
│   ├── data/                  LAYER 1: ingestion
│   │   ├── oanda/             REST + stream + instrument metadata
│   │   ├── fred/              FRED REST client + curated series catalog
│   │   ├── cot/               CFTC TFF parser
│   │   ├── calendar/          ForexFactory (JSON-first, HTML fallback)
│   │   ├── central_banks/     8 scrapers behind a `CBScraper` base
│   │   ├── fx_conversion.py   THE GBP path — every cross-ccy ₤ goes here
│   │   └── flows.py           composable ingest funcs (Prefect-wrapped later)
│   ├── features/              LAYER 2: price/macro/positioning/event/sentiment
│   ├── ml/                    LAYER 3: LightGBM + PyTorch + ensemble + MLflow
│   ├── rag/                   LAYER 4: chunk + embed + FAISS + Ollama extract
│   ├── agents/                LAYER 5: LangGraph 5-agent orchestrator
│   ├── risk/                  limits, drawdown SM, correlation, kill switch
│   ├── execution/             OANDA broker facade, order/fill/position writes
│   ├── api/                   FastAPI app + routers + metrics endpoint
│   ├── alerts/                tier router → Telegram/Discord/email
│   ├── scheduling/            Prefect flows + deployments
│   └── cli/                   Typer CLI (`fx ingest`, `fx train`, `fx agent run`)
├── frontend/                  React 19 + Vite + Tailwind
├── tests/                     pytest (unit + integration + live)
└── docs/                      the 12 tutorial markdowns you're reading
```

## Where to read next

- **New to Python idioms in this codebase?** -> `01-python-foundations.md`
- **Building a mental model of the data flow?** -> `02-data-layer.md`
- **Curious about the model architecture and calibration?** -> `04-ml-pipeline.md`
- **Want to run the whole thing locally?** -> `10-running-it.md`

The docs assume you read with the codebase open in another pane.
Every code excerpt has a file path you can paste into your editor.
