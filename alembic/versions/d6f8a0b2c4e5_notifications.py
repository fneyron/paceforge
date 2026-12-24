"""Notifications: what is to be told (notifications) and what each athlete wants (users.notification_prefs)

Owner, 2026-12-24: « Fait un tour complet des notifs de l'application […] ainsi que les notifs mails et il faut pouvoir
gérer les notifs ».

Revision ID: d6f8a0b2c4e5
Revises: c5e7a9b1d3f4
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = 'd6f8a0b2c4e5'
down_revision: str | None = 'c5e7a9b1d3f4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'notifications',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.Column('key', sa.String(80), nullable=False),
        sa.Column('title', sa.String(120), nullable=False),
        sa.Column('body', sa.String(400), nullable=False),
        sa.Column('path', sa.String(200), nullable=False),
        sa.Column('mail', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('not_before', sa.DateTime(timezone=True), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_notifications_sent_at_not_before', 'notifications', ['sent_at', 'not_before'])
    op.create_index('ix_notifications_user_key', 'notifications', ['user_id', 'key'])
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('notification_prefs', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.drop_column('notification_prefs')
    op.drop_index('ix_notifications_user_key', table_name='notifications')
    op.drop_index('ix_notifications_sent_at_not_before', table_name='notifications')
    op.drop_table('notifications')
