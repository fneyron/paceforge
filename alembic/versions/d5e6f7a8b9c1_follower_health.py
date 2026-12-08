"""Coaching › « Partager mon plan »: the athlete's choice, per person following the plan, to show them their heart rate
and recovery (owner, 8 Dec 2026: « Je veux voir toute ces données en fait »; docs/coaching.md › « Ce que voit la
personne qui suit ton plan »). coaching_links.health_shared_at: when the athlete turned it on for that person; NULL
(every existing link, and the default) means off — the follower sees exactly what they saw before.

Revision ID: d5e6f7a8b9c1
Revises: c4d5e6f7a8b9 (the plan adjusted by an AI)
"""
import sqlalchemy as sa

from alembic import op

revision = "d5e6f7a8b9c1"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("coaching_links", sa.Column("health_shared_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("coaching_links", "health_shared_at")
