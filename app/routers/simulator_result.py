"""The simulator's débrief: the race's activity laid over the plan, section by section (the activity found
automatically near the race date, or the one he chose), kept with the route or set aside."""
import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_user, get_db
from app.models.route import Route
from app.models.user import User
from app.routers.simulator import (
    _date_fr,
    _min,
    _pacing_guide_for,
    _plan_bundle,
    _plan_finish_s,
    _real_elapsed_s,
)
from app.routers.simulator_shared import _commit, _get_owned_route, templates

logger = logging.getLogger(__name__)
router = APIRouter(tags=["simulator"])


async def _result_compare_context(request: Request, route: Route, db: AsyncSession, user: User, auto: bool = True) -> dict:
    """The débrief card. Nothing linked yet: the race's activity is found by itself once the start
    has come (app.services.race_match) and linked with the request; else the card says why not — no
    date, a race ahead, nothing on race day. ``auto`` False: this request refused an activity chosen
    on purpose, the card carries that alone (no other one linked unasked under it)."""
    from datetime import datetime as _dt
    from datetime import timedelta as _td
    from datetime import timezone as _tz

    from app.models.activity import Activity
    from app.services.race_match import (
        athlete_offset,
        auto_link,
        excluded_ids,
        local_start,
        not_run_yet,
        race_day,
    )

    ctx = {"request": request, "route_id": route.id, "result": None, "lead": None, "debrief": None, "basis": "plan", "state": None}
    if not route.result_json:
        day = race_day(route)
        if day is None:
            ctx["state"] = "nodate"
        else:
            now, offset = _dt.now(_tz.utc), await athlete_offset(db, user.id, route)
            if not_run_yet(route, now, offset):
                ctx["state"] = "future"
            elif auto and await auto_link(db, user.id, route, now=now, offset=offset) is None:
                ctx.update(state="none", day=_date_fr(day), race_km=int(round(route.total_distance_km or 0)), excluded=len(excluded_ids(route)))
    result = route.result_json
    if not result:
        return ctx

    b = await _plan_bundle(route, db, user)
    # Leg-by-leg debrief against the PLAN the athlete actually ran with (target
    # + aid stops) — or the prediction when no target was set.
    from app.services.debrief import close_to_plan, leg_debrief

    debrief = None
    act = None
    if result.get("activity_id"):
        act = (await db.execute(select(Activity).where(Activity.id == result["activity_id"], Activity.user_id == user.id))).scalar_one_or_none()
    if act and act.splits_metric:
        from app.services.pacing_guide import leg_instructions

        hr_caps = [None] * len(b["sections"])
        if b["sport"] != "bike":
            guide = await _pacing_guide_for(route, db, user, b)
            hr_caps = [row["hr_cap"] for row in leg_instructions(guide, b["sections"])]
        debrief = leg_debrief(
            act.splits_metric, b["sections"], route.total_distance_km,
            use_target=b["use_target"], stop_s_per_aid=b["stop_min"] * 60,
            hr_caps=hr_caps, named_plan=b["has_objective"],
        )
        if not debrief.get("legs"):
            debrief = None
    # ONE gap, on one basis, the one « Mes courses » shows: the real time (stops included) vs the
    # plan's finish (stops included), between times rounded to the minute as they are shown;
    # neutral exactly when the verdict would call the race « proche du plan »
    actual_s, plan_s = _real_elapsed_s(result, act), _plan_finish_s(b)
    delta_min = _min(actual_s) - _min(plan_s) if (actual_s and plan_s) else None
    lead = {
        "actual_s": actual_s, "plan_s": plan_s, "delta_min": delta_min,
        "tone": None if delta_min is None or close_to_plan(delta_min * 60, plan_s) else ("bad" if delta_min > 0 else "ok"),
    }
    # the activity's day in words, as the app writes dates (on its own clock when its source kept it)
    day = local_start(act, _td(0)).date() if act and act.start_date else None
    if day is None and result.get("activity_date"):
        from datetime import datetime as _dt

        try:
            day = _dt.strptime(result["activity_date"], "%d/%m/%Y").date()
        except ValueError:
            day = None
    lead["day"] = _date_fr(day) if day else None
    ctx.update(result=result, lead=lead, debrief=debrief, basis="plan" if b["has_objective"] else "prediction")
    # the Garmin contract (services/garmin_data): the real time and the legs read from a Garmin session say so
    from app.services import garmin_data

    aid = result.get("activity_id")
    ctx["garmin_source"] = (await garmin_data.sources_of(db, [aid])).get(aid) if isinstance(aid, int) else None
    return ctx


async def _link_chosen(route: Route, activity_id: int, db: AsyncSession, user: User) -> str | None:
    """« Comparer à un parcours » from an activity page: link that activity, whatever the rule would
    find — unless its distance is off (the message comes back inside the card). Already linked: nothing."""
    from app.models.activity import Activity
    from app.services.race_match import distance_mismatch, excluded_ids, link_result

    if (route.result_json or {}).get("activity_id") == activity_id:
        return None
    activity = (await db.execute(select(Activity).where(Activity.id == activity_id, Activity.user_id == user.id))).scalar_one_or_none()
    if not activity:
        return "Activité introuvable."
    if error := distance_mismatch(route, activity):
        return error
    if activity_id in excluded_ids(route):  # chosen on purpose: no longer set aside
        route.params_json = {**(route.params_json or {}), "result_excluded": sorted(excluded_ids(route) - {activity_id})}
    await link_result(db, route, activity, user.id)
    return None


@router.get("/api/simulator/routes/{route_id}/result", response_class=HTMLResponse)
async def result_compare_card(
    route_id: int,
    request: Request,
    preselect: int | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        return HTMLResponse("", status_code=404)
    error = await _link_chosen(route, preselect, db, user) if preselect else None
    ctx = await _result_compare_context(request, route, db, user, auto=error is None)
    ctx["error"] = error
    return templates.TemplateResponse(
        request, "partials/result_compare.html", context=ctx,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/api/simulator/routes/{route_id}/result", response_class=HTMLResponse)
async def save_route_result(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    activity_id: int = Form(...),
):
    """Link a chosen activity to this route (the explicit flow); the card comes back."""
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        return HTMLResponse("", status_code=404)
    error = await _link_chosen(route, activity_id, db, user)
    ctx = await _result_compare_context(request, route, db, user, auto=error is None)
    ctx["error"] = error
    return templates.TemplateResponse(request, "partials/result_compare.html", context=ctx)


@router.post("/api/simulator/routes/{route_id}/result/clear", response_class=HTMLResponse)
async def clear_route_result(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """« Ce n'est pas la bonne activité »: set it aside for good, then look again without it."""
    from app.services.race_match import excluded_ids

    route = await _get_owned_route(route_id, user, db)
    if not route:
        return HTMLResponse("", status_code=404)
    act_id = (route.result_json or {}).get("activity_id") or route.result_activity_id
    if act_id:
        route.params_json = {**(route.params_json or {}), "result_excluded": sorted(excluded_ids(route) | {int(act_id)})}
    route.result_activity_id = None
    route.result_json = None
    await db.flush()
    if not route.course_json:  # a race without a course: its page looks again, without that activity
        await _commit(db)
        return HTMLResponse(status_code=204, headers={"HX-Redirect": f"/simulator/routes/{route.id}"})
    ctx = await _result_compare_context(request, route, db, user)
    return templates.TemplateResponse(request, "partials/result_compare.html", context=ctx)
