"""The problems met in the apps and on the site (services/problems; owner, 25 Dec 2026): app_problems, and the
connections begun and not finished yet (connect_attempts).

Revision ID: a9c1d3e5f7b8
Revises: f8b0c2d4e6a7
"""
import sqlalchemy as sa

from alembic import op

revision: str = "a9c1d3e5f7b8"
down_revision: str | None = "f8b0c2d4e6a7"
branch_labels = None
depends_on = None


def _text(name: str, size: int) -> sa.Column:
    return sa.Column(name, sa.String(size), server_default="", nullable=False)


def upgrade() -> None:
    op.create_table(
        "app_problems",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("fingerprint", sa.String(64), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("source", sa.String(12), nullable=False),
        _text("version", 40), _text("device", 60), _text("brand", 16), _text("screen", 120),
        sa.Column("message", sa.String(300), nullable=False),
        sa.Column("detail", sa.Text(), server_default="", nullable=False),
        sa.Column("step", sa.Integer(), nullable=True),
        sa.Column("count", sa.Integer(), server_default="1", nullable=False),
        sa.Column("first_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("solved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_app_problems_user_id", "app_problems", ["user_id"])
    op.create_index("ix_app_problems_last_at", "app_problems", ["last_at"])
    op.create_table(
        "connect_attempts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand", sa.String(16), nullable=False),
        sa.Column("source", sa.String(12), nullable=False),
        _text("version", 40), _text("device", 60),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "brand", name="uq_connect_attempts_user_brand"),
    )
    op.create_index("ix_connect_attempts_updated_at", "connect_attempts", ["updated_at"])


def downgrade() -> None:
    op.drop_table("connect_attempts")
    op.drop_table("app_problems")
