"""Muscle field tests (calves, hamstrings, hop, trunk), isolated by athlete; no change to recovery scores."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'm7c1e2f3a4b5'
down_revision = 'e6f7a8b9c0d1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('muscle_tests',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('tested_on', sa.Date(), nullable=False),
        sa.Column('results', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=False),
        sa.Column('notes', sa.String(1000), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index('ix_muscle_tests_user_day', 'muscle_tests', ['user_id', 'tested_on'])


def downgrade():
    op.drop_index('ix_muscle_tests_user_day', table_name='muscle_tests')
    op.drop_table('muscle_tests')
