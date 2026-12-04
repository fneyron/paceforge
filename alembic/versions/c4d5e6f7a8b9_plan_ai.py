"""Coaching › the plan adjusted by an AI (docs/coaching.md › « L’ajustement par une IA »; owner, 4 Dec 2026): the
athlete's consent (users.plan_ai_consent_at), the plan's queue (coaching_plans.ai_state), each call's cost
(plan_ai_calls: tokens, never the dossier sent — its SHA-256) and each change applied, with the session before and
after so that it can be undone (plan_adjustments).

Revision ID: c4d5e6f7a8b9
Revises: v7a8b9c0d1e2 (the former Garmin link closed)
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "c4d5e6f7a8b9"
down_revision = "v7a8b9c0d1e2"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("users", sa.Column("plan_ai_consent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("coaching_plans", sa.Column("ai_state", JSON, nullable=True))
    op.create_table(
        "plan_ai_calls",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("trigger", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("input_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cache_write_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("dossier_hash", sa.String(length=64), nullable=True),
        sa.Column("proposal", JSON, nullable=True),
        sa.Column("kept", sa.Integer(), server_default="0", nullable=False),
        sa.Column("dropped", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_ai_calls_user_id", "plan_ai_calls", ["user_id"])
    op.create_index("ix_plan_ai_calls_created", "plan_ai_calls", ["created_at"])
    op.create_table(
        "plan_adjustments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=True),
        sa.Column("call_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("trigger", sa.String(length=40), nullable=False),
        sa.Column("action", sa.String(length=12), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("day_before", sa.Date(), nullable=True),
        sa.Column("before", JSON, nullable=True),
        sa.Column("after", JSON, nullable=False),
        sa.Column("reason", sa.String(length=160), nullable=False),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_id"], ["coaching_plans.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id"], ["coaching_sessions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["call_id"], ["plan_ai_calls.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_adjustments_plan_id", "plan_adjustments", ["plan_id"])
    op.create_index("ix_plan_adjustments_session_id", "plan_adjustments", ["session_id"])
    op.create_index("ix_plan_adjustments_user_created", "plan_adjustments", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_plan_adjustments_user_created", table_name="plan_adjustments")
    op.drop_index("ix_plan_adjustments_session_id", table_name="plan_adjustments")
    op.drop_index("ix_plan_adjustments_plan_id", table_name="plan_adjustments")
    op.drop_table("plan_adjustments")
    op.drop_index("ix_plan_ai_calls_created", table_name="plan_ai_calls")
    op.drop_index("ix_plan_ai_calls_user_id", table_name="plan_ai_calls")
    op.drop_table("plan_ai_calls")
    op.drop_column("coaching_plans", "ai_state")
    op.drop_column("users", "plan_ai_consent_at")
