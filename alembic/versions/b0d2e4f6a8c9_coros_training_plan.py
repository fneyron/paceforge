"""The training plan PaceForge keeps in the athlete's COROS calendar (services/coros_watch; owner, 25 Dec 2026).

Adds coros_connections.workouts_plan and workouts_claimed_at (NULL: nothing sent yet, no worker writing).

Revision ID: b0d2e4f6a8c9
Revises: a9c1d3e5f7b8
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b0d2e4f6a8c9"
down_revision: str | None = "a9c1d3e5f7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("coros_connections", sa.Column(
        "workouts_plan", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True))
    op.add_column("coros_connections", sa.Column("workouts_claimed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("coros_connections", "workouts_claimed_at")
    op.drop_column("coros_connections", "workouts_plan")
