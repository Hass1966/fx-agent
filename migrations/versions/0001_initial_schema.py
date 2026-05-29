"""initial schema — all fx-agent tables

Revision ID: 0001
Revises:
Create Date: 2026-05-26

Why a single migration: this is a fresh project — splitting tables across
multiple migrations adds ceremony without value. Subsequent schema changes
will get their own migrations (auto-generated from model edits).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---------- pairs ----------
    op.create_table(
        "pairs",
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("base_ccy", sa.String(3), nullable=False),
        sa.Column("quote_ccy", sa.String(3), nullable=False),
        sa.Column("pip_size", sa.Float, nullable=False, server_default="0.0001"),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("display_name", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # ---------- price_bars ----------
    op.create_table(
        "price_bars",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("pair", sa.String(16), sa.ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False),
        sa.Column("granularity", sa.String(8), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Float, nullable=False),
        sa.Column("high", sa.Float, nullable=False),
        sa.Column("low", sa.Float, nullable=False),
        sa.Column("close", sa.Float, nullable=False),
        sa.Column("volume", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("complete", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("pair", "granularity", "ts", name="uq_price_bar"),
    )
    op.create_index("ix_price_bars_pair_ts", "price_bars", ["pair", "ts"])

    # ---------- feature_snapshots ----------
    op.create_table(
        "feature_snapshots",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("pair", sa.String(16), sa.ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("features", postgresql.JSONB, nullable=False),
        sa.Column("label_next_day_return", sa.Float),
        sa.Column("label_next_day_direction", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("pair", "ts", name="uq_feature_snapshot"),
    )
    op.create_index("ix_feature_snapshots_pair_ts", "feature_snapshots", ["pair", "ts"])

    # ---------- macro_events ----------
    op.create_table(
        "macro_events",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(128), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("impact", sa.String(16)),
        sa.Column("forecast", sa.Float),
        sa.Column("previous", sa.Float),
        sa.Column("actual", sa.Float),
        sa.Column("surprise", sa.Float),
        sa.Column("raw", postgresql.JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("source", "external_id", name="uq_macro_event_source_id"),
    )
    op.create_index("ix_macro_events_ts", "macro_events", ["ts"])
    op.create_index("ix_macro_events_currency_ts", "macro_events", ["currency", "ts"])

    # ---------- cot_reports ----------
    op.create_table(
        "cot_reports",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("contract", sa.String(64), nullable=False),
        sa.Column("report_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("non_comm_long", sa.BigInteger),
        sa.Column("non_comm_short", sa.BigInteger),
        sa.Column("non_comm_net", sa.BigInteger),
        sa.Column("comm_long", sa.BigInteger),
        sa.Column("comm_short", sa.BigInteger),
        sa.Column("open_interest", sa.BigInteger),
        sa.Column("raw", postgresql.JSONB),
        sa.Column("source_url", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("contract", "report_date", name="uq_cot_contract_date"),
    )
    op.create_index("ix_cot_reports_contract_date", "cot_reports", ["contract", "report_date"])

    # ---------- cb_statements ----------
    op.create_table(
        "cb_statements",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("bank", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("extracted", postgresql.JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("bank", "url", name="uq_cb_statement_bank_url"),
    )
    op.create_index("ix_cb_statements_bank_ts", "cb_statements", ["bank", "published_at"])

    # ---------- cb_chunks ----------
    op.create_table(
        "cb_chunks",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("statement_id", sa.BigInteger, sa.ForeignKey("cb_statements.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("token_count", sa.Integer),
        sa.Column("embedding_model", sa.String(128)),
        sa.Column("embedded_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_cb_chunks_statement", "cb_chunks", ["statement_id"])

    # ---------- models ----------
    op.create_table(
        "models",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("pair", sa.String(16), sa.ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False),
        sa.Column("trained_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("val_auc", sa.Float),
        sa.Column("val_logloss", sa.Float),
        sa.Column("val_brier", sa.Float),
        sa.Column("train_rows", sa.Integer),
        sa.Column("feature_list", postgresql.JSONB),
        sa.Column("hyperparams", postgresql.JSONB),
        sa.Column("mlflow_run_id", sa.String(64)),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("name", "version", name="uq_models_name_version"),
    )
    op.create_index("ix_models_name_pair_trained", "models", ["name", "pair", "trained_at"])

    # ---------- predictions ----------
    op.create_table(
        "predictions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pair", sa.String(16), sa.ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False),
        sa.Column("model_id", sa.BigInteger, sa.ForeignKey("models.id", ondelete="SET NULL")),
        sa.Column("prob_up", sa.Float, nullable=False),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("expected_return", sa.Float),
        sa.Column("feature_attribution", postgresql.JSONB),
    )
    op.create_index("ix_predictions_pair_ts", "predictions", ["pair", "ts"])

    # ---------- calibrations ----------
    op.create_table(
        "calibrations",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("model_version", sa.String(32)),
        sa.Column("pair", sa.String(16)),
        sa.Column("ece", sa.Float, nullable=False),
        sa.Column("brier", sa.Float),
        sa.Column("n_samples", sa.Integer, nullable=False),
        sa.Column("notes", sa.Text),
    )
    op.create_index("ix_calibrations_model_computed", "calibrations", ["model_name", "computed_at"])

    # ---------- decisions ----------
    op.create_table(
        "decisions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pair", sa.String(16), sa.ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("side", sa.String(8)),
        sa.Column("confidence", sa.Float),
        sa.Column("rationale", sa.Text),
        sa.Column("requested_units", sa.Integer),
        sa.Column("risk_gbp", sa.Float),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("approved_by", sa.String(64)),
        sa.Column("inputs_digest", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_decisions_pair_ts", "decisions", ["pair", "ts"])
    op.create_index("ix_decisions_outcome_ts", "decisions", ["outcome", "ts"])

    # ---------- decision_steps ----------
    op.create_table(
        "decision_steps",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("decision_id", sa.BigInteger, sa.ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("inputs", postgresql.JSONB),
        sa.Column("outputs", postgresql.JSONB),
        sa.Column("error", sa.Text),
    )
    op.create_index("ix_decision_steps_decision", "decision_steps", ["decision_id"])

    # ---------- reasoning_log ----------
    op.create_table(
        "reasoning_log",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("decision_id", sa.BigInteger, sa.ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_id", sa.BigInteger, sa.ForeignKey("decision_steps.id", ondelete="CASCADE")),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False),
    )
    op.create_index("ix_reasoning_log_decision", "reasoning_log", ["decision_id"])

    # ---------- orders ----------
    op.create_table(
        "orders",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("pair", sa.String(16), sa.ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False),
        sa.Column("decision_id", sa.BigInteger, sa.ForeignKey("decisions.id", ondelete="SET NULL")),
        sa.Column("broker_order_id", sa.String(64)),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("units", sa.Integer, nullable=False),
        sa.Column("order_type", sa.String(16), nullable=False, server_default="MARKET"),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("stop_loss", sa.Float),
        sa.Column("take_profit", sa.Float),
        sa.Column("reject_reason", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_orders_pair_ts", "orders", ["pair", "submitted_at"])
    op.create_index("ix_orders_status", "orders", ["status"])

    # ---------- fills ----------
    op.create_table(
        "fills",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.BigInteger, sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("broker_fill_id", sa.String(64)),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("units", sa.Integer, nullable=False),
        sa.Column("price", sa.Float, nullable=False),
        sa.Column("commission_gbp", sa.Float, nullable=False, server_default="0"),
        sa.Column("financing_gbp", sa.Float, nullable=False, server_default="0"),
    )
    op.create_index("ix_fills_order", "fills", ["order_id"])

    # ---------- positions ----------
    op.create_table(
        "positions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("pair", sa.String(16), sa.ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("units", sa.Integer, nullable=False),
        sa.Column("entry_price", sa.Float, nullable=False),
        sa.Column("stop_loss", sa.Float),
        sa.Column("take_profit", sa.Float),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("exit_price", sa.Float),
        sa.Column("status", sa.String(8), nullable=False, server_default="OPEN"),
        sa.Column("realised_gbp", sa.Float),
        sa.Column("unrealised_gbp", sa.Float),
        sa.Column("opening_order_id", sa.BigInteger, sa.ForeignKey("orders.id", ondelete="SET NULL")),
        sa.Column("closing_order_id", sa.BigInteger, sa.ForeignKey("orders.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_positions_pair_status", "positions", ["pair", "status"])

    # ---------- equity_curve ----------
    op.create_table(
        "equity_curve",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("equity_gbp", sa.Float, nullable=False),
        sa.Column("cash_gbp", sa.Float, nullable=False),
        sa.Column("open_pnl_gbp", sa.Float, nullable=False, server_default="0"),
        sa.Column("realised_pnl_today_gbp", sa.Float, nullable=False, server_default="0"),
        sa.Column("drawdown_pct", sa.Float, nullable=False, server_default="0"),
        sa.Column("peak_equity_gbp", sa.Float),
    )
    op.create_index("ix_equity_curve_ts", "equity_curve", ["ts"])

    # ---------- risk_config ----------
    op.create_table(
        "risk_config",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", postgresql.JSONB, nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # ---------- drawdown_state ----------
    op.create_table(
        "drawdown_state",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("state", sa.String(16), nullable=False, server_default="NORMAL"),
        sa.Column("daily_dd_pct", sa.Float, nullable=False, server_default="0"),
        sa.Column("monthly_dd_pct", sa.Float, nullable=False, server_default="0"),
        sa.Column("daily_start_equity_gbp", sa.Float),
        sa.Column("monthly_start_equity_gbp", sa.Float),
        sa.Column("peak_equity_gbp", sa.Float),
        sa.Column("last_reset_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # ---------- kill_switch ----------
    op.create_table(
        "kill_switch",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("triggered_at", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.Text),
        sa.Column("requires_manual_reenable", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # ---------- risk_events ----------
    op.create_table(
        "risk_events",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("pair", sa.String(16)),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("context", postgresql.JSONB),
    )
    op.create_index("ix_risk_events_ts", "risk_events", ["ts"])

    # NOTE: the separate `mlflow` database that MLflow Server uses is
    # created outside this migration (see migrations/env.py), because
    # PostgreSQL forbids CREATE DATABASE inside a transaction and Alembic
    # wraps each migration in one.


def downgrade() -> None:
    for tbl in (
        "risk_events",
        "kill_switch",
        "drawdown_state",
        "risk_config",
        "equity_curve",
        "positions",
        "fills",
        "orders",
        "reasoning_log",
        "decision_steps",
        "decisions",
        "calibrations",
        "predictions",
        "models",
        "cb_chunks",
        "cb_statements",
        "cot_reports",
        "macro_events",
        "feature_snapshots",
        "price_bars",
        "pairs",
    ):
        op.drop_table(tbl)
