"""The athlete's sex and birth year (Réglages › Profil), both optional

Adds users.sex (« F » / « M », NULL: not said) and users.birth_year (NULL: not said). Owner, 2026-12-21: « Sexe et
année de naissance dans le profil. Aujourd'hui tout le monde est calculé comme un homme. » Banister 1991's women's
load constants (sante_training.LOAD_WOMEN) and Tanaka 2001's age-predicted maximum heart rate read them.

Revision ID: 5e1b2c3d4a96
Revises: b3c4d5e6f7a8
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = '5e1b2c3d4a96'
down_revision: Union[str, None] = 'b3c4d5e6f7a8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('sex', sa.String(length=1), nullable=True))
        batch.add_column(sa.Column('birth_year', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.drop_column('birth_year')
        batch.drop_column('sex')
