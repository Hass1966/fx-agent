# =============================================================================
# fx-agent Makefile — single entrypoint to everything
# =============================================================================
SHELL := /bin/bash
.DEFAULT_GOAL := help

VENV       := .venv
PY         := $(VENV)/bin/python
PIP        := $(VENV)/bin/pip
UVICORN    := $(VENV)/bin/uvicorn
ALEMBIC    := $(VENV)/bin/alembic
PYTEST     := $(VENV)/bin/pytest
RUFF       := $(VENV)/bin/ruff
MYPY       := $(VENV)/bin/mypy

COMPOSE    := docker compose -f docker/docker-compose.yml --env-file .env
API_HOST   := 0.0.0.0
API_PORT   := 8181

# ---------------- meta ----------------
.PHONY: help
help:  ## show this help
	@awk 'BEGIN {FS=":.*##"; printf "Targets:\n"} /^[a-zA-Z0-9_.-]+:.*##/ {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ---------------- env / install ----------------
.PHONY: venv
venv:  ## create local venv with python3.12
	python3 -m venv $(VENV)
	$(PIP) install -U pip wheel

.PHONY: install
install: venv  ## install runtime + dev deps
	$(PIP) install -e ".[dev]"

# ---------------- stack ----------------
.PHONY: up
up:  ## start observability + db stack
	$(COMPOSE) up -d
	@echo "Postgres: 5435 | API: 8181 | Prom: 9091 | Grafana: 3003 | Loki: 3101 | MLflow: 5003"

.PHONY: down
down:  ## stop stack (volumes retained)
	$(COMPOSE) down

.PHONY: nuke
nuke:  ## stop stack AND delete volumes (data loss)
	$(COMPOSE) down -v

.PHONY: ps
ps:  ## stack status
	$(COMPOSE) ps

.PHONY: logs
logs:  ## tail stack logs
	$(COMPOSE) logs -f --tail=200

# ---------------- db ----------------
.PHONY: migrate
migrate:  ## apply alembic migrations
	$(ALEMBIC) upgrade head

.PHONY: migrate-new
migrate-new:  ## create migration: make migrate-new MSG="..."
	$(ALEMBIC) revision --autogenerate -m "$(MSG)"

.PHONY: psql
psql:  ## open psql shell to fxagent db
	PGPASSWORD=$$POSTGRES_PASSWORD psql -h localhost -p 5435 -U fxagent -d fxagent

# ---------------- runtime ----------------
.PHONY: api
api:  ## run FastAPI dev server
	$(UVICORN) fx_agent.api.main:app --host $(API_HOST) --port $(API_PORT) --reload

.PHONY: ingest
ingest:  ## one-shot ingest tick (oanda+fred+cot+calendar+CBs)
	$(PY) -m fx_agent.cli.main ingest --all

.PHONY: features
features:  ## build feature snapshots
	$(PY) -m fx_agent.cli.main features --build

.PHONY: train
train:  ## train LightGBM + PyTorch ensemble
	$(PY) -m fx_agent.cli.main train --all

.PHONY: rag-ingest
rag-ingest:  ## scrape CBs, chunk, embed, index
	$(PY) -m fx_agent.cli.main rag ingest

.PHONY: agent-loop
agent-loop:  ## run the LangGraph orchestrator loop
	$(PY) -m fx_agent.cli.main agent run

.PHONY: stream
stream:  ## start OANDA price stream consumer
	$(PY) -m fx_agent.cli.main stream

# ---------------- frontend ----------------
.PHONY: ui-install
ui-install:  ## install frontend deps
	cd frontend && npm install

.PHONY: ui
ui:  ## run frontend dev server
	cd frontend && npm run dev

.PHONY: ui-build
ui-build:  ## production build
	cd frontend && npm run build

# ---------------- quality ----------------
.PHONY: lint
lint:  ## ruff + mypy
	$(RUFF) check src tests
	$(MYPY) src

.PHONY: fmt
fmt:  ## ruff format
	$(RUFF) format src tests
	$(RUFF) check --fix src tests

.PHONY: test
test:  ## pytest (unit + integration excluding @live)
	$(PYTEST) -m "not live"

.PHONY: test-unit
test-unit:  ## fast unit tests only
	$(PYTEST) -m "unit"

.PHONY: test-live
test-live:  ## hit OANDA practice & FRED — opt-in
	$(PYTEST) -m "live"

# ---------------- systemd ----------------
.PHONY: systemd-install
systemd-install:  ## install service files (needs sudo)
	bash deploy/install-services.sh

# ---------------- verification ----------------
.PHONY: verify
verify:  ## end-to-end smoke
	$(PY) -m fx_agent.cli.main verify
