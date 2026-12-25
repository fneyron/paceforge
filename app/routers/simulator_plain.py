"""The simulator's races without a GPX (services/plain_race): made from « Mes courses », changed on their own page."""
import asyncio
import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_user, get_db
from app.models.route import Route
from app.models.user import User
from app.routers.simulator_shared import (
    _commit,
    _file_title,
    _get_owned_route,
    _gpx_error,
    _imported,
    _iso_date,
    _room_for_a_route,
    templates,
)
from app.services import plain_race as pr
from app.services import sante_training as st
from app.services import tri_estimate
from app.services.gpx import GpxError, import_course
from app.services.race_plan import TARGET_VERSION

logger = logging.getLogger(__name__)
router = APIRouter(tags=["simulator"])


def form_context(today, route: Route | None = None, sport: str = pr.ROAD) -> dict:
    """What partials/race_form.html draws."""
    return {"v": pr.form_values(route, sport), "sports": pr.SPORTS, "road_km": pr.ROAD_KM, "tri_formats": pr.TRI_FORMATS,
            "tri_other": pr.OTHER,
            "day_min": None if route else today.isoformat(),
            "day_max": (today + timedelta(days=pr.AHEAD_DAYS)).isoformat()}


@router.post("/partials/simulator/course", response_class=HTMLResponse)
async def create_race(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """« Créer la course »: no file. The answer leads to its page, or says in the form what is missing."""
    try:
        values = pr.clean(await request.form(), await st.athlete_today(db, user.id))
        await _room_for_a_route(db, user)
    except (pr.Invalid, GpxError) as exc:
        return _gpx_error(str(exc))
    route = Route(user_id=user.id, **values)
    db.add(route)
    await db.flush()
    await _commit(db)
    logger.info("Route %d created without a course for user %d (%s)", route.id, user.id, route.sport_type)
    return _imported(route, None)


@router.post("/api/simulator/routes/{route_id}/course", response_class=HTMLResponse)
async def update_race(route_id: int, request: Request, user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    route = await _get_owned_route(route_id, user, db)
    if not route or not pr.is_plain(route):
        return HTMLResponse("", status_code=404)
    form = await request.form()
    try:
        values = pr.clean(form, await st.athlete_today(db, user.id), kept_day=route.race_date)
        target = pr.clean_target(form.get("h"), form.get("min"))
    except pr.Invalid as exc:
        return _gpx_error(str(exc))
    params = {**(route.params_json or {}), "target_v": TARGET_VERSION}  # an objective of the athlete's own
    legs = values.pop("params_json", {}).get("legs")
    if route.sport_type == pr.TRI:
        same_course = legs == list(pr.tri_legs(route)[1:])
    else:
        same_course = (values["sport_type"], values["total_distance_km"]) == (
            route.sport_type, round(route.total_distance_km or 0, 1))
    params.pop("legs", None)
    if legs:
        params["legs"] = legs
    if same_course:
        del values["total_distance_km"]  # a GPX gave it to the metre, the form shows it to 100 m
    else:
        params.pop("profile", None)  # drawn from another course
    if not same_course or values["race_date"] != route.race_date:
        route.result_json = route.result_activity_id = None  # found again on the new day and distance
    for key, value in values.items():
        setattr(route, key, value)
    route.target_time_s, route.params_json = target, params
    await db.flush()
    await _commit(db)
    return _imported(route, None)


async def read_ride(content: bytes, filename: str | None, name: str | None = None):
    """(the columns a cycling GPX gives, its profile, the notice): the trace is read, not kept."""
    course, _, parsed = await asyncio.to_thread(import_course, content, name, _file_title(filename, "Parcours vélo"))
    columns = {"total_distance_km": course.total_distance_km, "total_elevation_gain": course.total_elevation_gain,
               "total_elevation_loss": course.total_elevation_loss}
    return course.name, columns, pr.light_profile(course.elevation_points), parsed.notice


async def create_ride(content: bytes, filename: str | None, name: str, race_date: str, user: User,
                      db: AsyncSession) -> HTMLResponse:
    """« Nouvelle course » › Vélo › « Importer un GPX »."""
    title, columns, profile, notice = await read_ride(content, filename)
    route = Route(user_id=user.id, name=name or title, race_date=_iso_date(race_date), sport_type=pr.BIKE,
                  params_json={"profile": profile}, **columns)
    db.add(route)
    await db.flush()
    await _commit(db)
    return _imported(route, notice)


async def tri_view(db: AsyncSession, user: User, legs: pr.Legs, today) -> dict | None:
    """The triathlon's possible time as its page draws it, or None without a form to read."""
    from app.routers.simulator import _hm

    try:
        got = await tri_estimate.for_athlete(db, user, legs[1:], today)
    except Exception:  # the page stands without it
        logger.exception("triathlon estimate failed for user %s", user.id)
        return None
    if got is None:
        return None
    return {"total": _hm(tri_estimate.rounded(got["total_s"])), "low": _hm(tri_estimate.rounded(got["low_s"])),
            "high": _hm(tri_estimate.rounded(got["high_s"])), "change": round(got["change_s"] / 60),
            "legs": {x["key"]: {"time": _hm(tri_estimate.rounded(x["s"])) if x["s"] >= 3600 else f"{round(x['s'] / 60)} min",
                                "own": x["own"], "share": round(100 * x["s"] / got["total_s"])} for x in got["legs"]}}


async def plain_page(request: Request, route: Route, db: AsyncSession, user: User,
                     compare: int | None = None) -> HTMLResponse:
    """The page of a race without a course: what is known of it, its preparation, and the way to add the GPX.
    ``compare``: an activity chosen on its own page (« Comparer à un parcours »)."""
    from app.routers.simulator import _hm, _min, _real_elapsed_s, _route_card
    from app.services import coaching
    from app.services.race_match import auto_link, race_day
    from app.services.race_plan import _objective_s
    from app.services.race_prep import prep_context, without_taper

    today = await st.athlete_today(db, user.id)
    day = race_day(route)
    if compare and route.sport_type != pr.TRI:
        from app.routers.simulator_result import _link_chosen

        await _link_chosen(route, compare, db, user)
    if day is not None and day <= today and not route.result_json and route.sport_type != pr.TRI:
        try:
            await auto_link(db, user.id, route)
        except Exception:
            logger.exception("automatic race link failed for route %s", route.id)
    setattr(route, "days_to", (day - today).days if day else None)  # template metadata, not a stored Route field
    result = route.result_json or {}
    real = _real_elapsed_s(result)
    objective = _objective_s(route)
    entry = await coaching.race_entry(db, user, route)
    legs = pr.tri_legs(route) if route.sport_type == pr.TRI else None
    estimate = await tri_view(db, user, legs, today) if legs and not real and (day is None or day >= today) else None
    return templates.TemplateResponse(request, "simulator_route_plain.html", headers={"Cache-Control": "no-store"}, context={
        "user": user, "route": route, "card": _route_card(route, real, objective, today=today),
        "real": _hm(_min(real) * 60) if real else None, "result": result,
        "legs": legs, "estimate": estimate, "over": day is not None and day < today,
        "coaching": entry, "prep": without_taper(await prep_context(db, user, route), entry),
        "form": form_context(today, route)})
