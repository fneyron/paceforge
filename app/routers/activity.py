"""Activity detail page — light version (laps drawn and listed, splits).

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
from app.services import coros_data, garmin_data
from app.services.activity_laps import auto_laps, lap_chart, own_laps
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

    # « Intervalles » (the table and its chart): more than two laps, unless the watch cut them by itself at each
    # kilometre (activity_laps.auto_laps; then « Par kilomètre » says it)
    if detail.sport_group != "bike":  # the auto-lap's cuts inside a session's own laps joined again
        detail.laps = own_laps(detail.laps)
    laps = detail.laps or []
    show_laps = len(laps) > 2 and not auto_laps(laps)

    garmin_source = ((await garmin_data.sources_of(db, [activity_id])).get(activity_id)
                     if activity.garmin_activity_id is not None else None)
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
            "show_laps": show_laps,
            # the laps as bars above their table, shown with it
            "laps_chart": lap_chart(detail.laps, detail.sport_group) if show_laps else None,
            "back": _back(request, session),
            "seance": session,
            "ressenti": list(enumerate(RESSENTI, start=1)),
            "refused": request.query_params.get("refus") == "1",
            "coros_source": coros_data.activity_source(source) if source is not None else None,
            # the Garmin contract (services/garmin_data): « Données fournies par Garmin [modèle] » under the date and in
            # the laps' card (a fold: an expanded view says it too)
            "garmin_source": garmin_source,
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
