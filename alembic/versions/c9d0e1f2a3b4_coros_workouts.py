"""Coaching: today's session on the COROS watch (services/coros_watch)

Adds coros_connections.workouts_on_at: when the athlete turned it on (NULL, every existing link: off).

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c9d0e1f2a3b4'
down_revision: Union[str, None] = 'b8c9d0e1f2a3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('coros_connections', sa.Column('workouts_on_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('coros_connections', 'workouts_on_at')
