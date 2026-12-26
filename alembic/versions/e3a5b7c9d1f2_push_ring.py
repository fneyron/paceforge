"""« Ton coach t'appelle » rings: push_tokens.ring

Owner, 2026-12-26: « Ok et pour l'appel coach ça n'a même pas sonnée ». A phone whose app holds the coach's ringtone
and its Android channel; an older build is told with the phone's own sound.

Revision ID: e3a5b7c9d1f2
Revises: d2f4a6b8c0e1
"""

import sqlalchemy as sa

from alembic import op

revision: str = 'e3a5b7c9d1f2'
down_revision: str | None = 'd2f4a6b8c0e1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('push_tokens') as batch:
        batch.add_column(sa.Column('ring', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('push_tokens') as batch:
        batch.drop_column('ring')
