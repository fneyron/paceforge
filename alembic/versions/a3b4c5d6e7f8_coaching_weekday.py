"""Coaching: the time the athlete has on a weekday (« En semaine, par jour »)

Adds coaching_plans.weekday_minutes (minutes, NULL: no limit). Owner, 2026-12-23: « J’ai pas autant de dispo en
semaine il faut pouvoir ajuster ».

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a3b4c5d6e7f8'
down_revision: Union[str, None] = 'f2a3b4c5d6e7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.add_column(sa.Column('weekday_minutes', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.drop_column('weekday_minutes')
