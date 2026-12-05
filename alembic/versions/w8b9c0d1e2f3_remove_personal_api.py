"""The personal API removed (owner, 5 Dec. 2026: « Supprime la partie api pour les user non ? »): every stored API
key is deleted, live or revoked (its name, first characters, SHA-256, scopes and dates). They were credentials: none
may stay usable, nor stored. Nothing else is touched.

The table stays, empty, as the former Garmin link's did (v7a8b9c0d1e2): no model maps it any more and nothing
writes to it; a later release may drop it.

Irreversible: the downgrade restores nothing (the keys are gone, and must stay gone); it changes no schema either.

Revision ID: w8b9c0d1e2f3
Revises: c4d5e6f7a8b9 (Coaching: the plan adjusted by an AI)
"""
from alembic import op

revision = "w8b9c0d1e2f3"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM api_tokens")


def downgrade() -> None:
    # Irreversible by design: the deleted API keys are not restored.
    pass
