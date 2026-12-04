"""The former Garmin link closed (owner, 4 Dec. 2026: « J'accepte garmin et ferme l'ancienne »): every stored
session of the Garmin Connect login (e-mail and password typed in PaceForge, which the Garmin Connect Developer
Program Agreement forbids, art. 15.8) is deleted: its encrypted access and refresh tokens, Garmin's client id, the
profile name, the sync state. Nothing else is touched: the activities (``activities.garmin_activity_id``) and the
health rows of source « Garmin » it brought stay, the athlete's history, which the official connection continues
under the same source.

The table stays, empty: the official connector (app.connectors.base.legacy_connected / replace_legacy) still reads
it, and nothing writes to it any more.

Irreversible: the downgrade restores nothing (the tokens are gone, and must stay gone); it changes no schema either.

Revision ID: v7a8b9c0d1e2
Revises: u6e7f8a9b0c1 (Coaching: « Mon agenda » accounts)
"""
from alembic import op

revision = "v7a8b9c0d1e2"
down_revision = "u6e7f8a9b0c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM garmin_connections")


def downgrade() -> None:
    # Irreversible by design: the deleted Garmin sessions are not restored.
    pass
