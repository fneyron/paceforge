"""The watch's own reading of an outing Strava also has (docs/mcp.md)

Adds activities.watch_json (NULL: filled by the next syncs). On a row Strava and a watch share, the columns hold
Strava's values; what an assistant may read is the watch's.

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
"""
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'f2a3b4c5d6e7'
down_revision: Union[str, None] = 'e1f2a3b4c5d6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('activities', sa.Column('watch_json', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'),
                                          nullable=True))


def downgrade() -> None:
    op.drop_column('activities', 'watch_json')
