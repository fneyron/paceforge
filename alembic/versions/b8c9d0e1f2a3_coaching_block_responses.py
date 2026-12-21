"""Coaching: what each block of the plan changed (« Progression par bloc »)

Adds coaching_plans.block_responses (JSON, JSONB on PostgreSQL, NULL: no block judged yet; services/block_response).

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
"""
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'b8c9d0e1f2a3'
down_revision: Union[str, None] = 'a7b8c9d0e1f2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.add_column(sa.Column('block_responses', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.drop_column('block_responses')
