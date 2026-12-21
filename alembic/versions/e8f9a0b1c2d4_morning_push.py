"""« Séance du jour » sent by the server: push_tokens.morning and coaching_plans.morning_push_on

Owner, 2026-12-21: « Notification du matin à jour. « Séance du jour » annonce la séance telle que le plan l'a ajustée
le matin même, et plus celle de votre dernière ouverture de l'app. vas y ». A phone whose app takes the morning
notification by push (an older build keeps its own, scheduled on the phone); the day it was last sent (never twice).

Revision ID: e8f9a0b1c2d4
Revises: b3c4d5e6f7a8
"""

import sqlalchemy as sa

from alembic import op

revision: str = 'e8f9a0b1c2d4'
down_revision: str | None = 'b3c4d5e6f7a8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('push_tokens') as batch:
        batch.add_column(sa.Column('morning', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table('coaching_plans') as batch:
        batch.add_column(sa.Column('morning_push_on', sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('coaching_plans') as batch:
        batch.drop_column('morning_push_on')
    with op.batch_alter_table('push_tokens') as batch:
        batch.drop_column('morning')
