"""Who may change a shared coaching plan: coaching_links.can_edit and coaching_invites.can_edit

True (every link made before, and the default): the person may change the plan, its sessions and its settings; False:
they only look at it. Owner, 2026-12-20: « est-ce que plusieurs personnes peuvent regarder le plan de coaching de
quelqu'un, le mettre à jour, créer des séances et le modifier ? », then « les deux » (a read-only role for relatives,
and the plan's settings for the coach).

Revision ID: a2b3c4d5e6f7
Revises: p1e2v3e4n5t6
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a2b3c4d5e6f7'
down_revision: Union[str, None] = 'p1e2v3e4n5t6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ('coaching_links', 'coaching_invites'):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column('can_edit', sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    for table in ('coaching_links', 'coaching_invites'):
        with op.batch_alter_table(table) as batch:
            batch.drop_column('can_edit')
