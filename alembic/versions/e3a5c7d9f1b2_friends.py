"""Le classement entre amis: who compares their training week with whom (docs/classement.md)

Adds friends and friend_links. Owner, 2026-12-26: « Est ce qu’on peut faire un leaderboard avec les amis ? ».

Revision ID: e3a5c7d9f1b2
Revises: d2f4a6b8c0e1
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e3a5c7d9f1b2'
down_revision: Union[str, None] = 'd2f4a6b8c0e1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'friends',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('friend_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('user_id', 'friend_id', name='uq_friends_user_friend'),
    )
    op.create_index('ix_friends_user_id', 'friends', ['user_id'])
    op.create_index('ix_friends_friend_id', 'friends', ['friend_id'])
    op.create_table(
        'friend_links',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('token', sa.String(255), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_friend_links_user_id', 'friend_links', ['user_id'], unique=True)
    op.create_index('ix_friend_links_token_hash', 'friend_links', ['token_hash'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_friend_links_token_hash', table_name='friend_links')
    op.drop_index('ix_friend_links_user_id', table_name='friend_links')
    op.drop_table('friend_links')
    op.drop_index('ix_friends_friend_id', table_name='friends')
    op.drop_index('ix_friends_user_id', table_name='friends')
    op.drop_table('friends')
