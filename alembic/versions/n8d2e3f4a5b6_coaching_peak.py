"""Coaching: the peak weeks' volume the athlete chooses (« Semaines de pic »)

Adds coaching_plans.peak_minutes (minutes, NULL: the plan's own peak, scaled to the race). Owner, 2026-12-19:
« On choisi la durée sur les semaines de pic ».

Revision ID: n8d2e3f4a5b6
Revises: m7c1e2f3a4b5
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'n8d2e3f4a5b6'
down_revision: Union[str, None] = 'm7c1e2f3a4b5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.add_column(sa.Column('peak_minutes', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.drop_column('peak_minutes')
