"""Événements: group runs, training camps and races done together, and who comes (docs/evenements.md)

Adds events and event_members. Owner, 2026-12-20: « pareil pour organiser des evenements regroupement il faudrait
pouvoir le faire ».

Revision ID: p1e2v3e4n5t6
Revises: n8d2e3f4a5b6
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'p1e2v3e4n5t6'
down_revision: Union[str, None] = 'n8d2e3f4a5b6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'events',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('kind', sa.String(12), nullable=False),
        sa.Column('title', sa.String(80), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('start_min', sa.Integer(), nullable=True),
        sa.Column('ends_on', sa.Date(), nullable=True),
        sa.Column('place', sa.String(160), nullable=False, server_default=''),
        sa.Column('details', sa.String(1000), nullable=False, server_default=''),
        sa.Column('distance_km', sa.Float(), nullable=True),
        sa.Column('climb_m', sa.Integer(), nullable=True),
        sa.Column('pace', sa.String(60), nullable=False, server_default=''),
        sa.Column('capacity', sa.Integer(), nullable=True),
        sa.Column('route_id', sa.Integer(), sa.ForeignKey('routes.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('invite_token', sa.String(255), nullable=True),
        sa.Column('invite_token_hash', sa.String(64), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_events_starts_on', 'events', ['starts_on'])
    op.create_index('ix_events_invite_token_hash', 'events', ['invite_token_hash'], unique=True)
    op.create_table(
        'event_members',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('event_id', sa.Integer(), sa.ForeignKey('events.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('role', sa.String(12), nullable=False, server_default='participant'),
        sa.Column('answer', sa.String(10), nullable=True),
        sa.Column('invited_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('answered_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('event_id', 'user_id', name='uq_event_members_event_user'),
    )
    op.create_index('ix_event_members_event_id', 'event_members', ['event_id'])
    op.create_index('ix_event_members_user_id', 'event_members', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_event_members_user_id', table_name='event_members')
    op.drop_index('ix_event_members_event_id', table_name='event_members')
    op.drop_table('event_members')
    op.drop_index('ix_events_invite_token_hash', table_name='events')
    op.drop_index('ix_events_starts_on', table_name='events')
    op.drop_table('events')
