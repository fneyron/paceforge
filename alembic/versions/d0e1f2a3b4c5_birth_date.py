"""The athlete's whole birth date, asked at sign-up and in Réglages › Profil

Adds users.birth_date (NULL: every existing account, until its athlete types it). Owner, 2026-12-22: « met la date de
naissance complète demandée à l'inscription ». users.birth_year stays: the year alone, typed before, still read
until the whole date replaces it (services/heart_rate_reference).

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd0e1f2a3b4c5'
down_revision: Union[str, None] = 'c9d0e1f2a3b4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('birth_date', sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'birth_date')
