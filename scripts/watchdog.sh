#!/usr/bin/env bash
# =============================================================================
# fx-agent watchdog
#
# Cron-friendly. Runs every N minutes and ensures the three host-side
# processes that make the system "unattended" are alive:
#   - fx-api      (uvicorn)
#   - fx-agent-loop  (the LangGraph orchestrator)
#   - vite        (frontend dev server)
#
# Relaunches each one (in the background, via `setsid`) if missing.
# Logs everything to logs/watchdog.log so you can audit when things
# restarted, why, and how often.
#
# Idempotent. Safe to run from cron AND from your shell simultaneously
# (uses pgrep checks, not pidfiles).
#
# Install:
#   crontab -e
#   */2 * * * * /home/hassan/projects/fx-agent/scripts/watchdog.sh >/dev/null 2>&1
#
# Reboot survival is bought via @reboot:
#   @reboot /home/hassan/projects/fx-agent/scripts/watchdog.sh >/dev/null 2>&1
# =============================================================================
set -uo pipefail

REPO="/home/hassan/projects/fx-agent"
cd "$REPO" || { echo "ERR: cannot cd $REPO"; exit 2; }

LOG="$REPO/logs/watchdog.log"
mkdir -p "$REPO/logs"

ts() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }
log() { echo "[$(ts)] $*" >> "$LOG"; }

# ---------- guard: docker stack must be up; if not, try to bring it up ----------
ensure_docker_stack() {
  if ! command -v docker >/dev/null 2>&1; then
    log "WARN docker not found; skipping stack check"
    return 0
  fi
  if ! docker ps --format '{{.Names}}' 2>/dev/null | grep -q "^fx-postgres$"; then
    log "INFO docker stack down; bringing it up"
    (cd "$REPO" && docker compose -f docker/docker-compose.yml --env-file .env up -d) \
      >> "$LOG" 2>&1 || log "WARN docker compose up returned non-zero"
  fi
}

# ---------- per-process check ----------
check_proc() {
  local name="$1"
  local match_pat="$2"
  local cmd="$3"
  local logfile="$4"
  if pgrep -f -- "$match_pat" >/dev/null 2>&1; then
    return 0
  fi
  log "INFO $name is DOWN; restarting"
  # Use setsid so the child fully detaches from the cron environment.
  setsid bash -c "cd '$REPO' && $cmd > '$logfile' 2>&1 &" </dev/null
  sleep 3
  if pgrep -f -- "$match_pat" >/dev/null 2>&1; then
    log "INFO $name relaunched ok"
  else
    log "ERR $name failed to start (see $logfile)"
  fi
}

ensure_docker_stack

# pgrep patterns are anchored on the actual interpreter so they won't
# match a shell whose command line happens to mention the same string.
check_proc \
  "fx-api" \
  "[u]vicorn fx_agent\.api\.main" \
  ".venv/bin/uvicorn fx_agent.api.main:app --host 0.0.0.0 --port 8181" \
  "$REPO/logs/fx-api.log"

check_proc \
  "fx-agent-loop" \
  "[p]ython.*fx_agent\.cli\.main agent run" \
  ".venv/bin/python -m fx_agent.cli.main agent run" \
  "$REPO/logs/fx-agent-loop.log"

check_proc \
  "vite-ui" \
  "[n]ode.*vite --port 5173" \
  "cd frontend && ./node_modules/.bin/vite --port 5173 --host" \
  "$REPO/logs/fx-ui.log"

# Heartbeat: how stale is the equity curve?
if command -v psql >/dev/null 2>&1; then
  pw="$(grep -E '^POSTGRES_PASSWORD=' "$REPO/.env" 2>/dev/null | cut -d= -f2-)"
  if [ -n "$pw" ]; then
    last_age=$(PGPASSWORD="$pw" psql -h localhost -p 5435 -U fxagent -d fxagent -t -A \
      -c "SELECT EXTRACT(EPOCH FROM (now() - MAX(ts)))::int FROM equity_curve;" 2>/dev/null)
    if [ -n "$last_age" ] && [ "$last_age" -gt 600 ]; then
      log "WARN last equity tick is ${last_age}s old (>600s); loop may be stuck"
    fi
  fi
fi

exit 0
