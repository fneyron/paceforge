"""Activity detail page — light version (laps drawn and listed).

The AI-analysis flow that used to live here is gone; this page must never
promise it. What it does offer: a bridge to the simulator
("Comparer à un parcours"), which is what feeds the prediction calibration.
"""

import logging
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.dependencies import get_current_user, get_db
from app.exceptions import ActivityNotFoundError
from app.models.activity import Activity
from app.models.route import Route
from app.models.user import User
from app.schemas.activity import ActivityDetail
from app.services.activity_dedupe import sport_group
from app.services import coros_data, garmin_data, session_result
from app.services.coaching_plan import RESSENTI
from app.services.viz import d_short, fr_int, fr_num

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")
templates.env.filters["fr_num"] = fr_num
templates.env.filters["fr_int"] = fr_int
templates.env.filters["d_short"] = d_short

router = APIRouter(tags=["activity"])

# A saved route is a plausible match for this outing if distances agree.
_COMPARE_DISTANCE_TOL = 0.35
_COMPARE_MAX = 5
# The detail renders these schema fields and the computed summary. Provider
# payloads, GPS streams and legacy AI analyses can be much larger than the page.
_DETAIL_COLUMNS = tuple(getattr(Activity, name) for name in ActivityDetail.model_fields
                        if name not in {"has_analysis", "is_duplicate", "is_false_start", "best_efforts", "source"}) + (
    Activity.computed_metrics, Activity.coros_activity_id, Activity.garmin_activity_id,
    Activity.wahoo_activity_id, Activity.polar_activity_id,
)


@router.get("/activity/{activity_id}", response_class=HTMLResponse)
async def activity_detail(
    request: Request,
    activity_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(*_DETAIL_COLUMNS).where(Activity.id == activity_id, Activity.user_id == user.id)
    )
    activity = result.one_or_none()
    if not activity:
        raise ActivityNotFoundError(activity_id)

    detail = ActivityDetail.model_validate(activity)
    # the COROS contract (art. 14.5): « Données fournies par COROS » (and the watch, when its data names it)
    # (the raw payload itself is never read here: only its source and the keys that may name the watch)
    keys = ("source", *coros_data.DEVICE_KEYS)
    found = None if activity.coros_activity_id is None else (await db.execute(
        select(Activity.coros_activity_id, *(Activity.raw_data[k].as_string() for k in keys))
        .where(Activity.id == activity_id))).one_or_none()
    source = None if found is None else SimpleNamespace(
        coros_activity_id=found[0], raw_data={k: v for k, v in zip(keys, found[1:], strict=True) if v is not None})

    # Routes worth comparing against (foot activities only), closest first: their id, name and distance (a
    # course_json weighs up to 300 KiB a route; the link needs none of it).
    compare_routes: list = []
    if sport_group(activity.sport_type) in ("run", "trail") and activity.distance:
        dist_km = activity.distance / 1000
        routes_q = await db.execute(
            select(Route.id, Route.name, Route.total_distance_km)
            .where(Route.user_id == user.id, Route.sport_type.notin_(("bike", "triathlon", "velo", "tri")))
        )
        candidates = [
            r for r in routes_q.all()
            if r.total_distance_km
            and abs(r.total_distance_km - dist_km) / max(r.total_distance_km, 1.0) <= _COMPARE_DISTANCE_TOL
        ]
        candidates.sort(key=lambda r: abs(r.total_distance_km - dist_km))
        compare_routes = candidates[:_COMPARE_MAX]

    # the result drawn, then its figures: the module Coaching reads too (services/session_result)
    outcome = {
        "chart": session_result.chart(detail.laps, detail.sport_type, distance=detail.distance,
                                      seconds=detail.moving_time),
        "facts": session_result.facts(
            detail.sport_type, distance=detail.distance, seconds=detail.moving_time, speed=detail.average_speed,
            dplus=detail.total_elevation_gain, hr=detail.average_heartrate, hr_max=detail.max_heartrate,
            cadence=detail.average_cadence, watts=detail.average_watts, calories=detail.calories)}

    garmin_source = ((await garmin_data.sources_of(db, [activity_id])).get(activity_id)
                     if activity.garmin_activity_id is not None else None)
    coros_source = coros_data.activity_source(source) if source is not None else None
    # Wahoo's API agreement (§5: attribute the use of Wahoo Data) and Polar's (3.1.5: name Polar as the source), in the
    # same quiet line as COROS and Garmin; text only, the brand's logo needs its own media kit and consent
    brand_source = next(({"source": key, "line": f"Données fournies par {name}"}
                         for key, name, ident in (("wahoo", "Wahoo", activity.wahoo_activity_id),
                                                  ("polar", "Polar", activity.polar_activity_id))
                         if ident is not None and garmin_source is None and coros_source is None), None)
    # its session in the plan: what was planned, the ressenti, the note — the one page of a session done
    # (docs/coaching.md › « La page d’une séance faite »). Last: a plan that fails to be read never hides the run
    from app.routers.coaching import activity_session

    session = None
    try:
        session = await activity_session(db, user, activity_id, activity.start_date)
    except Exception:
        logger.exception("Activity %d: its session could not be read", activity_id)
        db.expunge(user)  # the page still reads the account: its values survive the rollback
        await db.rollback()

    return templates.TemplateResponse(
        request, "activity_detail.html",
        context={
            "user": user,
            "activity": detail,
            "compare_routes": compare_routes,
            "result": outcome,
            "back": _back(request, session),
            "seance": session,
            "ressenti": list(enumerate(RESSENTI, start=1)),
            "refused": request.query_params.get("refus") == "1",
            "coros_source": coros_source,
            # the Garmin contract (services/garmin_data): « Données fournies par Garmin [modèle] » under the date and in
            # the laps' card (a fold: an expanded view says it too)
            "garmin_source": garmin_source,
            "brand_source": brand_source,
        },
    )


_BACK_LISTS = {"/activities": "Activités", "/sante": "Santé"}


def _back(request: Request, session: dict | None = None) -> dict:
    """Where « ‹ » leads without JS: the list this page was opened from on this site (Activités with its filter, or
    Santé), else its session's day in Coaching, else Activités. With JS the link goes back in the history instead, so the list comes back as it was
    left (its loaded weeks, its scroll): activity_detail.html."""
    ref = urlsplit(request.headers.get("referer", ""))
    if ref.netloc != request.url.netloc or ref.path not in _BACK_LISTS:
        if session is not None:
            return {"href": f"/coaching?jour={session['day']}", "label": "Coaching"}
        return {"href": "/activities", "label": "Activités"}
    query = urlencode([(k, v) for k, v in parse_qsl(ref.query) if k != "app_nav"])
    return {"href": ref.path + (f"?{query}" if query else ""), "label": _BACK_LISTS[ref.path]}
