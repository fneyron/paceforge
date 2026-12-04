"""Synthetic preview of the Garmin contract's attribution (services/garmin_data): the Coaching preview's athlete
(tests/browser/coaching_preview.py), whose every run and health row came through the official Garmin connector —
raw_data.via / details.via « garmin_connect_api », the device named as an Activity API summary names it
(« deviceName », assumed: connectors/garmin_connect.py); the run outside the plan from a second device. Bind to
localhost only; fake data in a temporary database, nothing calls Garmin.

    PF_COACHING_AS=athlete uvicorn tests.browser.garmin_preview:app --port 9861
    (PF_COACHING_AS=coach: the person who follows the plan — the runs attributed, never a health word)
"""
from contextlib import asynccontextmanager

from sqlalchemy import select

from app.models.activity import Activity
from app.models.health import HealthMetric
from app.services import garmin_data
from tests.browser import coaching_preview
from tests.browser import preview_app as preview

DEVICE, OTHER_DEVICE = "Forerunner 965", "Instinct 3"
app = coaching_preview.app
_inner = coaching_preview.lifespan


@asynccontextmanager
async def lifespan(app):
    async with _inner(app):
        async with preview.factory() as db:
            athlete_id = app.state.coaching_ids["athlete"]
            acts = (await db.execute(select(Activity).where(Activity.user_id == athlete_id))).scalars().all()
            for n, act in enumerate(acts, start=1):
                device = OTHER_DEVICE if act.name == "Footing avec Léa" else DEVICE
                act.garmin_activity_id, act.strava_activity_id = 21_000_000 + n, None
                act.raw_data = {**(act.raw_data or {}), "source": "garmin", "via": garmin_data.VIA,
                                "deviceName": device}
            rows = (await db.execute(select(HealthMetric).where(HealthMetric.user_id == athlete_id,
                                                                HealthMetric.metric != "feel"))).scalars().all()
            for row in rows:
                row.source, row.details = garmin_data.SOURCE, {**(row.details or {}), "via": garmin_data.VIA}
            await db.commit()
        yield


app.router.lifespan_context = lifespan
