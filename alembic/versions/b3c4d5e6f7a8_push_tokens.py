"""Push notifications after a run: push_tokens and coaching_sessions.ressenti_asked_at

Owner, 2026-12-20: « Met les notification des appli quand une séance est détecté non ? Pour le ressenti ? ». The
phone's Expo push token, per account; the session whose « C'était comment ? » was sent (never twice).

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'b3c4d5e6f7a8'
down_revision: Union[str, None] = 'a2b3c4d5e6f7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'push_tokens',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('token', sa.String(200), nullable=False, unique=True),
        sa.Column('platform', sa.String(8), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_push_tokens_user_id', 'push_tokens', ['user_id'])
    with op.batch_alter_table('coaching_sessions') as batch:
        batch.add_column(sa.Column('ressenti_asked_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('coaching_sessions') as batch:
        batch.drop_column('ressenti_asked_at')
    op.drop_index('ix_push_tokens_user_id', table_name='push_tokens')
    op.drop_table('push_tokens')
