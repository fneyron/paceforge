"""Signing in with Google or Apple (models/signin_identity; owner, 25 Dec 2026).

Revision ID: d2f4a6b8c0e1
Revises: c1e3f5a7b9d0
"""
import sqlalchemy as sa

from alembic import op

revision: str = "d2f4a6b8c0e1"
down_revision: str | None = "c1e3f5a7b9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signin_identities",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(10), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("provider", "subject", name="uq_signin_identities_provider_subject"),
    )
    op.create_index("ix_signin_identities_user_id", "signin_identities", ["user_id"])


def downgrade() -> None:
    op.drop_table("signin_identities")
