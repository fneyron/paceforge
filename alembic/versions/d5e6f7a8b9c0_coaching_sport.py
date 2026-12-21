"""Cycling plans in Coaching: coaching_plans.sport

Owner, 2026-12-21: « il faut aussi pouvoir faire des séances à vélo dans l'application et objectifs vélo ». « velo »:
a cycling plan (its sessions are rides, its race a cycling one); None, every plan made before: running. A ride added
to a running plan (or a run to a cycling one) says its sport in its structure: no column for the sessions.

Revision ID: d5e6f7a8b9c0
Revises: b3c4d5e6f7a8
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd5e6f7a8b9c0'
down_revision: Union[str, None] = 'b3c4d5e6f7a8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.add_column(sa.Column('sport', sa.String(8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.drop_column('sport')
