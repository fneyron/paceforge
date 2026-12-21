"""Merge: the profile's sex and birth year (PR 88) and the coaching sport (PR 90), both on e8f9a0b1c2d4

Two migrations merged the same day from the same parent left two heads: `alembic upgrade head` refused to run (CI
on PostgreSQL and the production start, 21 Dec. 2026). They touch different columns; this revision only joins them.

Revision ID: a7b8c9d0e1f2
Revises: 5e1b2c3d4a96, d5e6f7a8b9c0
"""
from typing import Sequence, Union

revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, Sequence[str], None] = ('5e1b2c3d4a96', 'd5e6f7a8b9c0')
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
