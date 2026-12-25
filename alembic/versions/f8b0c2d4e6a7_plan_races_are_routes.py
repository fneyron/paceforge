"""A race added from Coaching is a race of « Mes courses » (owner, 25 Dec 2026: « on a mis une course en objectif et elle
n'est pas dans course ça n'a pas de sens »). Those kept on the plan alone (race_name, race_date, race_km, race_target_s)
become a Route the plan aims at; one the athlete had also made in « Mes courses » (same day, same kind of sport, a
distance within 10 %) is the one aimed at, not doubled. The columns stay, empty: the version still running while this
one starts reads them.

Revision ID: f8b0c2d4e6a7
Revises: e7a9b1c3d5f6
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f8b0c2d4e6a7"
down_revision: str | None = "e7a9b1c3d5f6"
branch_labels = None
depends_on = None

plans = sa.table("coaching_plans", sa.column("id", sa.Integer), sa.column("user_id", sa.Integer),
                 sa.column("route_id", sa.Integer), sa.column("sport", sa.String), sa.column("race_name", sa.String),
                 sa.column("race_date", sa.Date), sa.column("race_km", sa.Float), sa.column("race_target_s", sa.Integer))
routes = sa.table("routes", sa.column("id", sa.Integer), sa.column("user_id", sa.Integer), sa.column("name", sa.String),
                  sa.column("race_date", sa.String), sa.column("sport_type", sa.String),
                  sa.column("total_distance_km", sa.Float), sa.column("total_elevation_gain", sa.Float),
                  sa.column("total_elevation_loss", sa.Float), sa.column("target_time_s", sa.Integer),
                  sa.column("params_json", sa.JSON(none_as_null=True).with_variant(
                      postgresql.JSONB(none_as_null=True), "postgresql")))
FOOT, BIKE = ("trail", "road", "run", "ultra", "marathon"), ("velo", "bike")


def upgrade() -> None:
    db = op.get_bind()
    for plan in db.execute(sa.select(plans).where(plans.c.race_date.is_not(None), plans.c.race_km.is_not(None))).all():
        route_id = plan.route_id
        if route_id is None:
            bike, day = plan.sport == "velo", plan.race_date.isoformat()
            there = [r for r in db.execute(sa.select(routes).where(
                routes.c.user_id == plan.user_id, routes.c.race_date == day,
                routes.c.sport_type.in_(BIKE if bike else FOOT)).order_by(routes.c.id)).all()
                if abs(r.total_distance_km - plan.race_km) <= 0.1 * plan.race_km]
            if there:
                route_id = there[0].id
                if plan.race_target_s and not there[0].target_time_s:
                    db.execute(sa.update(routes).where(routes.c.id == route_id).values(target_time_s=plan.race_target_s))
            else:
                target = plan.race_target_s
                route_id = db.execute(sa.insert(routes).values(
                    user_id=plan.user_id, name=plan.race_name or "Ma course", race_date=day,
                    sport_type="velo" if bike else "road", total_distance_km=plan.race_km, total_elevation_gain=0,
                    total_elevation_loss=0, target_time_s=target, params_json={"target_v": 2} if target else None,
                ).returning(routes.c.id)).scalar_one()
        db.execute(sa.update(plans).where(plans.c.id == plan.id).values(
            route_id=route_id, race_name=None, race_date=None, race_km=None, race_target_s=None))


def downgrade() -> None:
    """The races stay in « Mes courses », where the version before reads them too."""
