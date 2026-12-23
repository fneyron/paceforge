"""The assistants linked to an account through the MCP server (docs/mcp.md)

Adds mcp_grants: one row per assistant (Claude) an athlete linked, the hashes of its OAuth code and tokens. Owner, 23 Dec
2026: « Oui construis » (a Paceforge MCP server to connect to Claude).

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, None] = 'd0e1f2a3b4c5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    at = sa.DateTime(timezone=True)
    op.create_table(
        'mcp_grants',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('client_name', sa.String(60), nullable=False),
        sa.Column('client_hash', sa.String(64), nullable=False),
        sa.Column('scopes', sa.String(40), nullable=False, server_default='plan'),
        sa.Column('redirect_uri', sa.String(300), nullable=False),
        sa.Column('code_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('code_challenge', sa.String(64), nullable=False),
        sa.Column('code_expires_at', at, nullable=False),
        sa.Column('access_hash', sa.String(64), nullable=True, unique=True),
        sa.Column('access_expires_at', at, nullable=True),
        sa.Column('refresh_hash', sa.String(64), nullable=True, unique=True),
        sa.Column('previous_hash', sa.String(64), nullable=True),
        sa.Column('refreshed_at', at, nullable=True),
        sa.Column('created_at', at, server_default=sa.func.now(), nullable=False),
        sa.Column('last_used_at', at, nullable=True),
    )
    op.create_index('ix_mcp_grants_user_id', 'mcp_grants', ['user_id'])
    op.create_index('ix_mcp_grants_previous_hash', 'mcp_grants', ['previous_hash'])


def downgrade() -> None:
    op.drop_table('mcp_grants')
