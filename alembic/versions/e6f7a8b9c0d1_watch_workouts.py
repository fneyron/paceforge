"""Coaching › « Envoyer mes séances sur ma montre Garmin » (owner, 8 Dec 2026: « Il faut que le plan soit envoyé à sa
montre maintenant »; app/services/watch_targets). official_connections.workouts_on_at: when the athlete turned it on
(NULL, every existing link: off) and workouts_claimed_at (the worker sending for that link); watch_workouts: each
session as it was sent (the provider's workout and schedule ids, the day, the hashes), with the account (cascade).

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c1 (a follower shown the athlete's heart rate and recovery)
"""
import sqlalchemy as sa

from alembic import op

revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("official_connections", sa.Column("workouts_on_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("official_connections", sa.Column("workouts_claimed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "watch_workouts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("coaching_sessions.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("workout_id", sa.BigInteger(), nullable=False),
        sa.Column("schedule_id", sa.BigInteger(), nullable=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("provider", "session_id", name="uq_watch_workouts_provider_session"),
    )
    op.create_index("ix_watch_workouts_user_provider", "watch_workouts", ["user_id", "provider"])


def downgrade() -> None:
    op.drop_index("ix_watch_workouts_user_provider", table_name="watch_workouts")
    op.drop_table("watch_workouts")
    op.drop_column("official_connections", "workouts_claimed_at")
    op.drop_column("official_connections", "workouts_on_at")
