"""Coaching › « Discuter de mon plan » (services/plan_chat; owner, 24 Dec 2026): the athlete's consent
(users.plan_chat_consent_at) and the messages (plan_messages).

Revision ID: e7a9b1c3d5f6
Revises: d6f8a0b2c4e5
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e7a9b1c3d5f6"
down_revision: str | None = "d6f8a0b2c4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("plan_chat_consent_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "plan_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column("proposal", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("call_id", sa.Integer(), sa.ForeignKey("plan_ai_calls.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_plan_messages_user_created", "plan_messages", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_plan_messages_user_created", table_name="plan_messages")
    op.drop_table("plan_messages")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("plan_chat_consent_at")
