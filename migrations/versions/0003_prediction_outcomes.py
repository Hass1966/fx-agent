"""prediction_outcomes table — live calibration tracking (Q2 Tier 1)

Revision ID: 0003
Revises: 0002
Create Date: 2026-05-31

Stores realised outcomes of past predictions. Populated daily by
`health/outcome_backfill.py`. Used for:
  - measuring live ECE vs train-time ECE
  - per-pair hit-rate by confidence bucket
  - validating that baseline+ai's prob_up matches reality

Backwards compatible: dropping this table breaks nothing else.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prediction_outcomes",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("prediction_id", sa.BigInteger, sa.ForeignKey("predictions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("pair", sa.String(16), nullable=False),
        sa.Column("prediction_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prob_up", sa.Float, nullable=False),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("realised_return", sa.Float, nullable=False),
        sa.Column("realised_direction", sa.Integer, nullable=False),
        sa.Column("correct", sa.Boolean, nullable=False),
        sa.Column("confidence_bucket", sa.Float, nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("prediction_id", name="uq_prediction_outcomes_pid"),
    )
    op.create_index(
        "ix_prediction_outcomes_pair_ts",
        "prediction_outcomes", ["pair", "prediction_ts"],
    )


def downgrade() -> None:
    op.drop_index("ix_prediction_outcomes_pair_ts", table_name="prediction_outcomes")
    op.drop_table("prediction_outcomes")
