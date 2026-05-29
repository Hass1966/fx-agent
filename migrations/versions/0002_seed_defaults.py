"""seed default pairs + risk_config defaults

Revision ID: 0002
Revises: 0001
Create Date: 2026-05-26

Seeds the seven major USD pairs and writes the configurable risk-limit
defaults into the `risk_config` table. The UI edits this table; the
agent reads it every tick.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


PAIRS = [
    ("EUR_USD", "EUR", "USD", 0.0001, "Euro / US Dollar"),
    ("GBP_USD", "GBP", "USD", 0.0001, "British Pound / US Dollar"),
    ("USD_JPY", "USD", "JPY", 0.01,   "US Dollar / Japanese Yen"),
    ("USD_CHF", "USD", "CHF", 0.0001, "US Dollar / Swiss Franc"),
    ("USD_CAD", "USD", "CAD", 0.0001, "US Dollar / Canadian Dollar"),
    ("AUD_USD", "AUD", "USD", 0.0001, "Australian Dollar / US Dollar"),
    ("NZD_USD", "NZD", "USD", 0.0001, "New Zealand Dollar / US Dollar"),
]


RISK_DEFAULTS = [
    ("starting_capital_gbp", 250000.0,
     "Notional starting equity for paper trading. Used as denominator for monthly-DD until first month closes."),
    ("risk_per_trade_pct", 0.01,
     "Max equity-at-risk per single position. 1% = £2,500 of £250k. Hard cap, never exceeded."),
    ("daily_drawdown_hard_pct", 0.02,
     "Daily DD circuit breaker. 2% = £5,000. When crossed: flatten all + halt for the day."),
    ("monthly_drawdown_soft_pct", 0.05,
     "Soft monthly DD. 5% = £12,500. When crossed: per-trade risk halved (0.5%) for the rest of the month."),
    ("monthly_drawdown_hard_pct", 0.10,
     "Hard monthly DD. 10% = £25,000. When crossed: halt all trading until manually re-enabled via UI."),
    ("max_open_positions", 7,
     "Soft cap on simultaneously-open positions. Prevents over-diversifying into noise."),
    ("max_correlated_cluster_risk_pct", 0.01,
     "When multiple proposed positions are highly correlated (e.g. all long-USD), their combined risk respects this single per-trade limit, not 1% each."),
    ("min_signal_confidence", 0.55,
     "Below this calibrated probability the Signal agent will not propose a trade."),
    ("correlation_window_days", 60,
     "Rolling window used to estimate cross-pair return correlation."),
    ("correlation_high_threshold", 0.6,
     "|rho| above this clusters positions for sizing."),
]


def upgrade() -> None:
    # ---- pairs ----
    pairs_tbl = sa.table(
        "pairs",
        sa.column("symbol", sa.String),
        sa.column("base_ccy", sa.String),
        sa.column("quote_ccy", sa.String),
        sa.column("pip_size", sa.Float),
        sa.column("active", sa.Boolean),
        sa.column("display_name", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(timezone.utc)
    op.bulk_insert(
        pairs_tbl,
        [
            {
                "symbol": p[0],
                "base_ccy": p[1],
                "quote_ccy": p[2],
                "pip_size": p[3],
                "active": True,
                "display_name": p[4],
                "created_at": now,
                "updated_at": now,
            }
            for p in PAIRS
        ],
    )

    # ---- risk_config ----
    risk_tbl = sa.table(
        "risk_config",
        sa.column("key", sa.String),
        sa.column("value", postgresql.JSONB),
        sa.column("description", sa.Text),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        risk_tbl,
        [
            {
                "key": k,
                "value": json.dumps(v),   # JSONB accepts json strings
                "description": d,
                "created_at": now,
                "updated_at": now,
            }
            for k, v, d in RISK_DEFAULTS
        ],
    )

    # ---- singletons ----
    op.execute(
        "INSERT INTO drawdown_state (id, state, daily_dd_pct, monthly_dd_pct) "
        "VALUES (1, 'NORMAL', 0, 0)"
    )
    op.execute(
        "INSERT INTO kill_switch (id, active, requires_manual_reenable) "
        "VALUES (1, FALSE, TRUE)"
    )


def downgrade() -> None:
    op.execute("DELETE FROM kill_switch WHERE id = 1")
    op.execute("DELETE FROM drawdown_state WHERE id = 1")
    op.execute("DELETE FROM risk_config")
    op.execute("DELETE FROM pairs")
