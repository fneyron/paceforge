import asyncio
import html
import json
import logging
import re
import time
import unicodedata
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.dependencies import get_current_user, get_db
from app.exceptions import RouteNotFoundError
from app.features import cycling_enabled, hidden_sports, require_cycling, sport_hidden
from app.models.route import Route, RouteCheckpoint
from app.models.user import User
from app.services.auth import RETRY_AFTER, client_ip, over_quota
from app.services.gpx import GpxError, import_course
from app.services.plan_clock import PlanClock

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")

# Expose weather-code → icon-category / label helpers to all simulator templates.
from app.services.weather import WMO_LABELS, wmo_category  # noqa: E402

templates.env.globals["wmo_category"] = wmo_category
templates.env.globals["wmo_label"] = lambda code: WMO_LABELS.get(wmo_category(code), "")
templates.env.globals["cycling_enabled"] = cycling_enabled

router = APIRouter(tags=["simulator"])


@router.get("/simulator", response_class=HTMLResponse)
async def simulator_page(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Saved routes (bike / triathlon ones stay out while cycling is off), without their course: a 100-mile
    # course is ~0.7 MB of trace, the card draws 80 points of its elevation profile (read alone, below)
    from sqlalchemy.orm import defer

    query = select(Route).options(defer(Route.course_json)).where(Route.user_id == user.id)
    if hidden_sports():
        query = query.where(Route.sport_type.notin_(hidden_sports()))
    result = await db.execute(query.order_by(Route.created_at.desc()).limit(40))
    saved_routes = list(result.scalars().all())
    light = {}
    if saved_routes:
        light = {rid: (pts, imp) for rid, pts, imp in (await db.execute(
            select(Route.id, Route.course_json["elevation_points"], Route.course_json["predicted_total_time_s"])
            .where(Route.id.in_([rt.id for rt in saved_routes]))
        )).all()}
    for rt in saved_routes:
        pts, imp = light.get(rt.id, (None, None))
        rt.profile_points = pts if isinstance(pts, list) else []
        rt.imported_estimate_s = imp if isinstance(imp, (int, float)) else 0  # the course's import estimate (_objective_s)
        setattr(rt, "has_course", bool(rt.profile_points))  # template metadata, not a stored Route field
    # upcoming races first (soonest), then past ones (most recent first), then undated: on the athlete's day
    # (sante_training.athlete_today, the day Santé reads), not the server's UTC one
    from datetime import date as _date

    from app.services import sante_training as st

    today = await st.athlete_today(db, user.id)
    for rt in saved_routes:
        try:
            setattr(rt, "days_to", (_date.fromisoformat(str(rt.race_date)[:10]) - today).days if rt.race_date else None)
        except ValueError:
            setattr(rt, "days_to", None)
    saved_routes.sort(key=lambda rt: (0, rt.days_to) if rt.days_to is not None and rt.days_to >= 0 else (1, -rt.days_to) if rt.days_to is not None else (2, 0))
    # races run without their activity yet: found by itself (race day, course distance), the newest
    # first, at most 10 a page load — one small indexed query each, nothing predicted; the athlete's
    # profile (the tilt a linked race measures) built once for the page, and one odd activity never
    # takes the page down
    from datetime import datetime as _dt
    from datetime import timezone as _tz

    from app.services.race_match import athlete_offset, find_race_activity, link_result
    from app.services.race_simulator import build_athlete_gradient_profile

    profile = None
    todo = [rt for rt in saved_routes if rt.days_to is not None and rt.days_to <= 0 and not rt.result_json and rt.has_course][:10]
    if todo:
        now, offset = _dt.now(_tz.utc), await athlete_offset(db, user.id, todo[0])
        for rt in todo:
            try:
                act = await find_race_activity(db, user.id, rt, now=now, offset=offset)
                if act is None:
                    continue
                await db.refresh(rt, attribute_names=["course_json"])  # the match measures the tilt on the course
                if profile is None and act.splits_metric:
                    profile = await build_athlete_gradient_profile(db, user.id)
                await link_result(db, rt, act, user.id, profile=profile)
            except Exception:
                logger.exception("automatic race link failed for route %s", rt.id)
    profile = await _read_legacy_estimates(saved_routes, db, user, profile)
    estimates, profile = await _listed_estimates(saved_routes, db, user, profile=profile)
    run = await _races_vs_plan([rt for rt in saved_routes if rt.result_json], db, user, profile=profile)
    # the Garmin contract (services/garmin_data): a real time read from a session its official connector brought
    # names its device on the race's line
    from app.services import garmin_data

    results: dict[int, int] = {rt.id: aid for rt in saved_routes
                               if isinstance(aid := (rt.result_json or {}).get("activity_id"), int)}
    garmin = await garmin_data.sources_of(db, results.values())
    for rt in saved_routes:
        card = _route_card(rt, *run.get(rt.id, (None, None)), today=today, estimate_s=estimates.get(rt.id))
        aid = results.get(rt.id)
        card["source"] = garmin.get(aid) if card.get("real") and aid is not None else None
        rt.card = card

    return templates.TemplateResponse(
        request,
        "simulator.html",
        context={"user": user, "saved_routes": saved_routes},
    )


_DAYS_FR = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
_MONTHS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def _hm(s: int) -> str:
    return f"{s // 3600}h{(s % 3600) // 60:02d}"


def _min(s: float) -> int:
    """Seconds → minutes to the nearest minute, as the plan shows times: every gap is taken between
    rounded times, so the real time minus the plan's is the gap shown."""
    return int((float(s) + 30) // 60)


def _date_fr(d, with_year: bool = True) -> str:
    """« sam. 3 oct. 2026 »: a date in words, as the app writes it."""
    return f"{_DAYS_FR[d.weekday()]} {d.day} {_MONTHS_FR[d.month - 1]}" + (f" {d.year}" if with_year else "")


def _real_elapsed_s(result: dict, act=None) -> int | None:
    """A run race's real time, stops included, ONE way for « Mes courses » and the débrief: the total
    stored when the activity was linked; older results: the linked activity's; else the stored total."""
    from app.services.debrief import race_elapsed_s

    t = result.get("total_elapsed_s")
    if not t and act is not None:
        t = race_elapsed_s(act.splits_metric, act.elapsed_time, act.moving_time)
    t = t or result.get("total_actual_s")
    return int(t) if t else None


def _plan_finish_s(b: dict) -> int | None:
    """The plan's finish, stops included (the objective, or where the pins lead), else the estimate's."""
    if b.get("plan_total_s"):
        return int(b["plan_total_s"])
    end = b["sections"][-1] if b["sections"] else None
    return b["clock"].elapsed_of(end, plan=False) if end else None


async def _races_vs_plan(routes: list[Route], db: AsyncSession, user: User, profile=None) -> dict[int, tuple[int | None, int | None]]:
    """{route id: (real time, plan's finish)} for the races run: what the débrief leads with, so
    « Mes courses » shows the same real time and the same gap. The plan's finish is the objective;
    once points are pinned, where the pins lead (the plan is computed for those races only, on one
    athlete profile built once for the page — ``profile`` when the page already has it). No objective
    and no pin: no plan, the card shows the
    real time alone (« temps réel »), while the débrief, opened on purpose, compares it with the
    estimate and says so (« Écart avec ton estimation »): the estimate is not a plan the athlete set,
    and computing it for every race run would cost the page a prediction per race."""
    from app.models.activity import Activity
    from app.services.race_simulator import build_athlete_gradient_profile

    if not routes:
        return {}
    ids = [rt.result_json["activity_id"] for rt in routes if rt.result_json.get("activity_id") and not rt.result_json.get("total_elapsed_s")]
    acts = {}
    if ids:
        acts = {a.id: a for a in (await db.execute(select(Activity).where(Activity.id.in_(ids), Activity.user_id == user.id))).scalars()}
    pinned = set((await db.execute(
        select(RouteCheckpoint.route_id).where(RouteCheckpoint.route_id.in_([rt.id for rt in routes]), RouteCheckpoint.target_s.is_not(None))
    )).scalars())
    out = {}
    for rt in routes:
        plan = _objective_s(rt, legacy_s=getattr(rt, "legacy_estimate_s", 0), imported_s=getattr(rt, "imported_estimate_s", 0))
        if rt.id in pinned and getattr(rt, "has_course", True) and rt.sport_type != "bike":
            if "course_json" in inspect(rt).unloaded:  # « Mes courses » reads the routes without their course
                await db.refresh(rt, attribute_names=["course_json"])
            if not rt.course_json:
                continue
            if profile is None:
                profile = await build_athlete_gradient_profile(db, user.id)
            plan = _plan_finish_s(await _plan_bundle(rt, db, user, profile=profile))
        out[rt.id] = (_real_elapsed_s(rt.result_json, acts.get(rt.result_json.get("activity_id"))), plan)
    return out


async def _read_legacy_estimates(routes: list[Route], db: AsyncSession, user: User, profile=None):
    """A time an older page saved: his objective, or that page's own estimate (_objective_s), read on the course
    for those routes alone (per worker for a while: _legacy_estimate_s). Each route gets ``legacy_estimate_s``
    (0 when not read); its ``imported_estimate_s`` and ``has_course`` are read first (« Mes courses », the API's
    plan list). The athlete's profile, built here when needed, is handed back for the rest of the page."""
    from app.services.race_simulator import build_athlete_gradient_profile

    for rt in routes:
        rt.legacy_estimate_s = 0
        imp = rt.imported_estimate_s
        if (rt.target_time_s and rt.has_course and (rt.params_json or {}).get("target_v") != TARGET_VERSION
                and (rt.sport_type or "trail") not in ("bike", "triathlon")
                and not (imp and abs(rt.target_time_s - imp) <= LEGACY_TARGET_SHARE * imp)):  # the import's: settled
            try:
                known, m = _legacy_cached(rt)
                if not known:
                    if "course_json" in inspect(rt).unloaded:
                        await db.refresh(rt, attribute_names=["course_json"])
                    if profile is None:
                        profile = await build_athlete_gradient_profile(db, user.id)
                    m = _legacy_estimate_s(rt, await _legacy_profile(db, user.id, profile))
                rt.legacy_estimate_s = m or 0
            except Exception:
                logger.exception("legacy objective check failed for route %s", rt.id)
    return profile


async def _listed_estimates(routes: list[Route], db: AsyncSession, user: User,
                            profile=None) -> tuple[dict[int, int], Any]:
    """Current finish estimates for upcoming/undated foot races, without creating an objective.

    Read only their courses and checkpoints in two batches; completed races keep
    the light list read. Share one athlete profile with the rest of the page and
    use the detail page's prediction, stops, weather and minute rounding.
    """
    from app.schemas.simulator import CourseProfile
    from app.services.race_simulator import build_athlete_gradient_profile

    pending = [rt for rt in routes if (rt.days_to is None or rt.days_to >= 0) and not rt.result_json
               and rt.has_course and rt.sport_type not in ("bike", "triathlon")]
    if not pending:
        return {}, profile
    ids = [rt.id for rt in pending]
    courses: dict[int, dict | None] = dict((await db.execute(select(Route.id, Route.course_json).where(
        Route.user_id == user.id, Route.id.in_(ids)))).all())
    points: dict[int, list] = {}
    for cp in (await db.execute(select(RouteCheckpoint).where(
        RouteCheckpoint.route_id.in_(list(courses))).order_by(RouteCheckpoint.distance_km))).scalars():
        points.setdefault(cp.route_id, []).append(cp.as_dict())
    if profile is None:
        try:
            profile = await build_athlete_gradient_profile(db, user.id)
        except Exception:
            logger.exception("race list profile failed for user %s", user.id)
            return {}, profile
    estimates = {}
    for rt in pending:
        try:
            course = CourseProfile.model_validate(courses.get(rt.id))
            cps = points.get(rt.id, [])
            weather = rt.weather_json if isinstance(rt.weather_json, dict) else {}
            _, finish, _ = _estimate(
                course, profile, rt.start_hour if rt.start_hour is not None else 6, rt.start_minute or 0,
                await _race_clock(db, user.id, rt, course), cps, rt.stop_minutes, course.total_distance_km,
                bool(rt.weather_json), float(weather.get("heat_factor") or 1.0), weather.get("hourly"),
                _aid_kms_from_checkpoints(cps),
            )
            estimate = _to_minute(finish)
            if estimate > 0:
                estimates[rt.id] = estimate
        except Exception:
            logger.exception("race list estimate failed for route %s", rt.id)
    return estimates, profile


def _route_card(rt: Route, real_s: int | None = None, plan_s: int | None = None, today=None,
                estimate_s: int | None = None) -> dict:
    """What « Mes courses » shows for a race: the date, current estimate, objective and real
    time against the plan once run (the débrief's numbers: ``_races_vs_plan``), and a mini profile.
    ``today``: the athlete's day (the year shows for another year, the past carries it)."""
    from datetime import date as _date

    from app.services.debrief import close_to_plan

    today = today or _date.today()
    out: dict = {"date": None, "when": None, "objective": None, "estimate": None,
                 "real": None, "diff": None, "good": None, "profile": None}
    d = None
    try:
        d = _date.fromisoformat(str(rt.race_date)[:10]) if rt.race_date else None
    except ValueError:
        d = None
    if d:  # past races carry their year
        out["date"] = _date_fr(d, d.year != today.year or d < today)
    days = getattr(rt, "days_to", None)
    if days is not None and days >= 0:
        out["when"] = ("aujourd'hui" if days == 0 else "demain" if days == 1 else f"J-{days}" if days <= 14
                       else f"dans {round(days / 7)} sem." if days < 63 else f"dans {round(days / 30.4)} mois")
    if obj := _objective_s(rt, legacy_s=getattr(rt, "legacy_estimate_s", 0), imported_s=getattr(rt, "imported_estimate_s", 0)):
        out["objective"] = _hm(obj)
    if estimate_s and estimate_s > 0:
        out["estimate"] = _hm(estimate_s)
    if real_s:
        out["real"] = _hm(_min(real_s) * 60)
        if plan_s:
            diff = _min(real_s) - _min(plan_s)
            out["diff"] = ("−" if diff < 0 else "+") + (f"{abs(diff)} min" if abs(diff) < 60 else _hm(abs(diff) * 60))
            # neutral when the débrief calls it « proche du plan » (its gap is neutral there too)
            out["good"] = None if close_to_plan(diff * 60, plan_s) else diff < 0
    # mini profile: 80 points, 400 × 70 viewBox (the course's elevation points, read alone on « Mes courses »)
    pts = getattr(rt, "profile_points", None)
    if pts is None:
        pts = (rt.course_json or {}).get("elevation_points") or []
    if len(pts) > 2:
        step = max(1, len(pts) // 80)
        sample = pts[::step] + ([pts[-1]] if (len(pts) - 1) % step else [])
        total = float(sample[-1]["distance_km"]) or 1.0
        lo = min(p["elevation"] for p in sample)
        hi = max(p["elevation"] for p in sample)
        span = (hi - lo) or 1.0
        coords = [(round(p["distance_km"] / total * 400, 1), round(66 - (p["elevation"] - lo) / span * 60, 1)) for p in sample]
        line = "M" + " L".join(f"{x} {y}" for x, y in coords)
        out["profile"] = {"line": line, "area": line + " L400 70 L0 70 Z"}
    return out


# A GPX import is parsed on the web worker: a few an hour per account are plenty (QUOTAS); the answer goes in the
# form's own error box (app.js swaps a 429 in). An export is cheap but is a file of the athlete's data.
TOO_MANY_IMPORTS = "Trop d’imports pour l’instant. Réessaie dans une heure."
TOO_MANY_EXPORTS = "Trop d’exports pour l’instant. Réessaie dans une heure."


def _too_many_imports() -> HTMLResponse:
    return HTMLResponse(f'<div class="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-600">{TOO_MANY_IMPORTS}</div>',
                        status_code=429, headers={"Retry-After": RETRY_AFTER})


def _too_many_exports() -> JSONResponse:
    return JSONResponse({"error": TOO_MANY_EXPORTS}, status_code=429, headers={"Retry-After": RETRY_AFTER})


@router.post("/partials/simulator/gpx-upload", response_class=HTMLResponse)
async def gpx_upload(
    request: Request,
    gpx_file: UploadFile,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Parse an uploaded GPX, persist it as a new Route, then redirect (via
    HX-Redirect) to its own detail page — so refresh/share/back work natively."""
    from app.services.race_simulator import build_athlete_gradient_profile, predict_course

    if await over_quota("gpx", user=user.id):
        return _too_many_imports()
    try:
        await _room_for_a_route(db, user)
        content = await _read_gpx_upload(gpx_file)
        # the parse, the profile and the snapping are CPU-bound: off the event loop
        course, snapped_wpts, parsed = await asyncio.to_thread(
            import_course, content, None, _file_title(gpx_file.filename, "Course"))

        # Build athlete profile and predict
        profile = await build_athlete_gradient_profile(db, user.id)
        course = predict_course(course, profile)

        course_data = json.loads(course.model_dump_json())
        route = Route(
            user_id=user.id,
            name=course.name,
            total_distance_km=course.total_distance_km,
            total_elevation_gain=course.total_elevation_gain,
            total_elevation_loss=course.total_elevation_loss,
            course_json=course_data,
            sport_type="trail",
        )
        db.add(route)
        await db.flush()

        for wpt in snapped_wpts:
            db.add(RouteCheckpoint(
                route_id=route.id,
                name=wpt.get("name", ""),
                distance_km=wpt.get("distance_km", 0),
                elevation=wpt.get("elevation"),
            ))
        await db.flush()
        await _commit(db)

        logger.info("Route %d created from GPX for user %d", route.id, user.id)
        return _imported(route, parsed.notice)
    except GpxError as exc:
        return _gpx_error(str(exc))
    except Exception:
        logger.exception("GPX upload failed")
        return _gpx_error("Erreur lors de l'analyse du fichier GPX. Vérifiez le format du fichier.")


def _script_json(obj) -> str:
    """JSON for a <script> block: '</' would end the block (a checkpoint named
    '</script>…' must not run)."""
    return json.dumps(obj).replace("</", "<\\/")


def _clock_to_s(clock: str) -> int | None:
    """'HH:MM' → seconds since midnight, None if malformed."""
    try:
        hh, mm = clock.strip().split(":")[:2]
        return int(hh) * 3600 + int(mm) * 60
    except (ValueError, AttributeError):
        return None


def _leg_details(guide: dict, sections: list[dict]) -> list[dict]:
    """What a passage row says once opened, one entry per section (the leg that ENDS
    at that point): how to run it (heart-rate ceiling of its terrain, computed at
    the leg's own midpoint), the steep bits. Never fails the table: on any error
    the rows open without these lines."""
    try:
        from markupsafe import Markup

        from app.services.pacing_guide import (
            effort_sentence,
            leg_instructions,
            steep_on_leg,
            steep_sentence,
        )

        li = leg_instructions(guide, sections)
        walk = float((guide.get("caps") or {}).get("walk_grade") or 18)
        out = []
        for i, sec in enumerate(sections):
            ins = li[i] if i < len(li) else {}
            cls, hr = ins.get("cls"), ins.get("hr_cap")
            steep = steep_on_leg(ins.get("steep"), float(sec.get("start_km") or 0), float(sec.get("end_km") or 0))
            effort = effort_sentence(cls, hr, walk)
            out.append({
                "hr_cap": hr, "terrain": (ins.get("block") or {}).get("label"), "cls": cls,
                "effort": Markup(effort) if effort else None,
                "steep": steep, "steep_text": steep_sentence(steep) if steep and cls != "stairs" else None,
            })
        return out
    except Exception:
        logger.exception("leg details failed")
        return []


async def _passage_table_context(
    db: AsyncSession, user_id: int, course, checkpoints: list[dict], target_time_s: int | None, heat_factor: float,
    start_hour: int, start_minute: int, hourly_weather: dict | None, route_obj: Route | None, stop_minutes: int | None,
    anchor_km: float | None, anchor_clock: str | None, profile=None, route_id: int | None = None,
    estimate_s: int | None = None, race_date: str | None = None, weather_clock: dict | None = None,
) -> dict:
    """Everything partials/passage_times.html needs: the (re)planned sections, scenarios, plan data.
    Used by the recalculation endpoint and by the page itself, so the first paint already has the table.

    ``target_time_s``: his objective (the page sends it only when he set one), else None: the plan then runs on
    the estimate read now, with these points, stops and weather (``estimate_s`` when the caller has it), and the
    plan data carries it back, so the page's hero and field follow every edit. ``race_date`` / ``weather_clock``:
    the page's date and the zone of the weather it fetched, not saved yet (race_match.race_clock)."""
    from app.services.checkpoints import annotate_cutoffs, autonomy_legs
    from app.services.race_simulator import (
        _elevation_at_km,
        _fine_terrain,
        build_athlete_gradient_profile,
        compute_passage_times,
        objective_moving_s,
        predict_course,
    )

    # Aid-station stops: the typed checkpoints; the stop duration comes from the
    # live input (fallback: saved value), else the stop model at the plan's finish.
    aid_kms: set = _aid_kms_from_checkpoints(checkpoints)
    params: dict = {}
    if route_obj:
        if stop_minutes is None:
            stop_minutes = route_obj.stop_minutes
        params = route_obj.params_json or {}
    stop_min = stop_minutes or 0

    # Re-predict so the night penalty reflects the chosen start time, and the
    # plan's fatigue and night the objective's clock. Heat is applied once, in
    # compute_passage_times.
    profile = profile or await build_athlete_gradient_profile(db, user_id)
    # no weather (no date, nothing fetched): the level at the heat his races were run in (predict_course)
    own_weather = hourly_weather is not None or heat_factor != 1.0 or bool(route_obj and route_obj.weather_json)
    total_km = course.total_distance_km
    clock = await _race_clock(db, user_id, route_obj, course, race_date=race_date, weather=weather_clock,
                              start_hour=start_hour, start_minute=start_minute)  # night by the sun once dated
    start_offset_s = start_hour * 3600 + start_minute * 60
    plan_clock = PlanClock(start_offset_s, clock.get("race_date"), clock.get("tz"))  # the rows' wall clock, a DST change included
    fine = _fine_terrain(course, profile)
    if estimate_s is None:  # the estimate now (these points, stops and weather): the hero and the field follow it
        course, est, _ = _estimate(course, profile, start_hour, start_minute, clock, checkpoints, stop_minutes, total_km,
                                   own_weather, heat_factor, hourly_weather, aid_kms, fine)
        estimate_s = _to_minute(est)
    target = target_time_s or estimate_s  # the plan: on his objective, else on the estimate (to the minute)
    aid_stops = _aid_stops(checkpoints, stop_minutes, float(target), total_km)
    course = predict_course(
        course, profile, start_hour=start_hour, start_minute=start_minute,
        plan_moving_s=objective_moving_s(target, course.total_distance_km, checkpoints, stop_min * 60, aid_kms, aid_stops),
        fine_terrain=fine, aid_stops=aid_stops, own_weather=own_weather, **clock,
    )
    sections = compute_passage_times(
        course, checkpoints, target, heat_factor,
        start_hour, start_minute, hourly_weather,
        stop_s_per_aid=stop_min * 60, aid_kms=aid_kms, aid_stops=aid_stops, objective=target_time_s is not None,
        clock=plan_clock,
    )
    has_weather = any(s.get("temperature_c") is not None for s in sections)

    # Race day: "I'm at <checkpoint> at <clock>" → re-plan the remainder.
    replan = None
    if anchor_km is not None and anchor_clock:
        from app.services.race_simulator import replan_from_passage

        anchor_clock_s = _clock_to_s(anchor_clock)
        if anchor_clock_s is not None:
            sections, replan = replan_from_passage(
                sections, start_offset_s, target,
                anchor_km, anchor_clock_s, stop_s_per_aid=stop_min * 60, aid_kms=aid_kms, aid_stops=aid_stops,
                clock=plan_clock,
            )
    # Cutoff margins and autonomy legs read the (re)planned clocks, so they
    # come after the replan: on race day the margin is THE number he checks.
    sections = annotate_cutoffs(sections, checkpoints, start_offset_s, clock=plan_clock)
    autonomy = autonomy_legs(checkpoints, course.total_distance_km, sections)

    from app.services.checkpoints import KINDS
    from app.services.race_simulator import build_scenarios, plan_total_s

    sc_set = _scenario_settings(params, profile, course, await _known_course(db, user_id, route_obj))
    scenarios = None if replan else build_scenarios(
        sections, start_offset_s, target,
        fast_pct=sc_set["fast_pct"], safe_pct=sc_set["safe_pct"],
        switch_km=params.get("switch_km"),
        total_distance_km=course.total_distance_km,
        clock=plan_clock,
    )
    # What the profile draws: night, terrain bands, clocks, cutoffs.
    from app.services.pacing_guide import build_pacing_guide, resolve_hr_caps
    from app.services.plan_view import build_plan_data
    from app.services.training_zones import estimate_training_zones

    zones = await estimate_training_zones(db, user_id)
    rc = resolve_hr_caps(params, zones.get("max_hr"))
    plan_s = plan_total_s(sections, start_offset_s, target, clock=plan_clock)
    guide = build_pacing_guide(
        course, plan_s, hr_cap_climb=rc["climb"], hr_cap_flat=rc["flat"], hr_release_descent=rc["descent"],
        walk_grade=rc["walk_grade"], plan_sections=sections,
    )
    from app.services.race_simulator import sun_clock

    sun = sun_clock(course, clock.get("race_date"), start_hour, start_minute, clock.get("utc_offset_s")) if clock else None
    plan_data = build_plan_data(sections, start_offset_s, True, course.total_distance_km,
                                guide["blocks"], scenarios, autonomy=autonomy, dark=sun.is_dark if sun else None,
                                clock=plan_clock)
    plan_data["estimate_s"] = estimate_s  # the page's « Estimation » now: its hero, field and slider follow it
    legs = _leg_details(guide, sections)
    return {
        "legs": legs,
        "plan_data": _script_json(plan_data),
        "sections": sections,
        "has_target": True,  # the plan's own times: on the objective, else on the estimate
        "replan": replan,
        "has_weather": has_weather,
        "predicted_total": course.predicted_total_time_s,
        "target_total": target_time_s,
        "start_offset_s": start_offset_s,
        "start_elevation": _elevation_at_km(course, 0.0),
        "total_distance_km": course.total_distance_km,
        "autonomy": autonomy,
        "scenarios": scenarios,
        "kinds": KINDS,
        "route_id": route_id,
        "has_coords": bool(course.route_coords),  # « Voir sur la carte » only when there is a map
    }


PLAN_UNREADABLE = "Plan illisible : recharge la page."


@router.post("/partials/simulator/passage-times", response_class=HTMLResponse)
async def passage_times(
    request: Request,
    course_json: str = Form(default=""),
    checkpoints_json: str = Form(default="[]"),
    target_time_s: int | None = Form(default=None),
    heat_factor: float = Form(default=1.0),
    start_hour: int = Form(default=6),
    start_minute: int = Form(default=0),
    hourly_json: str = Form(default=""),
    route_id: int | None = Form(default=None),
    stop_minutes: int | None = Form(default=None),
    anchor_km: float | None = Form(default=None),
    anchor_clock: str | None = Form(default=None),
    race_date: str | None = Form(default=None),
    wx_tz: str | None = Form(default=None),
    wx_offset_s: int | None = Form(default=None),
    wx_date: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.schemas.simulator import CourseProfile
    from app.services.checkpoints import normalize_checkpoint
    from app.services.route_validation import read_json

    # what the page posted, read first: unreadable, it is refused (400), never a calculation failure (500)
    try:
        posted_course = CourseProfile.model_validate(read_json(course_json)) if course_json else None
        posted_points = read_json(checkpoints_json)
        if not isinstance(posted_points, list):
            raise ValueError("Liste de passages invalide")
        checkpoints = [normalize_checkpoint(c) for c in posted_points]
        hourly_weather = read_json(hourly_json) if hourly_json else None
    except (ValueError, TypeError, AttributeError, OverflowError, RecursionError):  # pydantic's errors are ValueErrors
        return HTMLResponse(f'<div class="text-sm text-red-600">{PLAN_UNREADABLE}</div>', status_code=400)

    try:
        # The course is 175 KB+ of GPX points: once the route is saved the
        # client sends only its id and the server reads the course from the db.
        route_obj = None
        if route_id:
            r_res = await db.execute(
                select(Route).where(Route.id == route_id, Route.user_id == user.id)
            )
            route_obj = _visible(r_res.scalar_one_or_none())
        if posted_course is not None:
            course = posted_course
        elif route_obj and route_obj.course_json:
            course = CourseProfile(**route_obj.course_json)
        else:
            return HTMLResponse('<div class="text-sm text-red-600">Parcours introuvable.</div>', status_code=404)
        if hourly_weather is None and route_obj and route_obj.weather_json:
            hourly_weather = (route_obj.weather_json or {}).get("hourly")
            if heat_factor == 1.0:
                heat_factor = float((route_obj.weather_json or {}).get("heat_factor") or 1.0)

        # the page's date and the zone of the weather it fetched, ahead of the save that will keep them
        page_date = None if race_date is None else (_iso_date(race_date) or "")
        page_wx = ({"tz": wx_tz, "utc_offset_s": wx_offset_s, "date": wx_date}
                   if wx_tz or wx_offset_s is not None or wx_date else None)
        ctx = await _passage_table_context(
            db, user.id, course, checkpoints, target_time_s, heat_factor, start_hour, start_minute, hourly_weather,
            route_obj, stop_minutes, anchor_km, anchor_clock, route_id=route_id, race_date=page_date,
            weather_clock=page_wx,
        )
        return templates.TemplateResponse(request, "partials/passage_times.html", context=ctx)
    except Exception:
        logger.exception("Passage time calculation failed")
        return HTMLResponse("", status_code=500)  # the page keeps its last table and offers « réessayer »


@router.post("/partials/simulator/bike-gpx-upload", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def bike_gpx_upload(
    request: Request,
    gpx_file: UploadFile,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.cycling_simulator import estimate_cda, predict_cycling_course
    from app.services.power_calculator import ftp_for_user

    if await over_quota("gpx", user=user.id):
        return _too_many_imports()
    try:
        await _room_for_a_route(db, user)
        content = await _read_gpx_upload(gpx_file)
        course, snapped_wpts, parsed = await asyncio.to_thread(
            import_course, content, None, _file_title(gpx_file.filename, "Parcours vélo"))

        ftp = await ftp_for_user(db, user)
        rider_weight = await _rider_weight(db, user)
        cda_est = await estimate_cda(db, user.id, rider_weight)
        cda_default = cda_est.estimated_cda if cda_est else 0.32
        # Default target power: 75% of FTP (endurance) if known, else 200W
        default_target = round(ftp.estimated_ftp * 0.75) if ftp else 200

        predict_cycling_course(
            course,
            target_power_watts=default_target,
            rider_weight_kg=rider_weight,
            cda=cda_default,
            ftp_watts=ftp.estimated_ftp if ftp else None,
        )

        # Persist like trail uploads: bike routes get their own detail page.
        course_data = json.loads(course.model_dump_json())
        route = Route(
            user_id=user.id,
            name=course.name,
            total_distance_km=course.total_distance_km,
            total_elevation_gain=course.total_elevation_gain,
            total_elevation_loss=course.total_elevation_loss,
            course_json=course_data,
            sport_type="bike",
        )
        db.add(route)
        await db.flush()
        for wpt in snapped_wpts:
            db.add(RouteCheckpoint(route_id=route.id, name=wpt.get("name", ""), distance_km=wpt.get("distance_km", 0), elevation=wpt.get("elevation")))
        await db.flush()
        await _commit(db)
        logger.info("Bike route %d created from GPX for user %d", route.id, user.id)
        return _imported(route, parsed.notice)
    except GpxError as exc:
        return _gpx_error(str(exc))
    except Exception:
        logger.exception("Bike GPX upload failed")
        return _gpx_error("Erreur lors de l'analyse du fichier GPX velo.")


# ── Save / Load routes ──

@router.post("/api/simulator/routes")
async def save_route(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    course_json: str = Form(default=""),
    checkpoints_json: str = Form(default="[]"),
    name: str = Form(default=""),
    route_id: int | None = Form(default=None),
    target_time_s: int | None = Form(default=None),
    race_date: str | None = Form(default=None),
    start_hour: int | None = Form(default=None),
    start_minute: int | None = Form(default=None),
    sport_type: str = Form(default="trail"),
    weather_json: str | None = Form(default=None),
    stop_minutes: int | None = Form(default=None),
):
    if sport_hidden(sport_type):
        sport_type = "trail"  # no new bike / triathlon routes while cycling is off
    from app.services.route_validation import checkpoints_data, read_json
    from app.services.route_validation import course_data as validate_course

    form = await request.form()
    try:
        course_data = validate_course(course_json) if course_json else None
        cps = checkpoints_data(checkpoints_json)
        weather_data = read_json(weather_json) if weather_json else None
        if weather_data is not None and not isinstance(weather_data, dict):
            raise ValueError("Météo invalide")
        if len(name) > 200 or sport_type not in {"trail", "running", "bike", "triathlon"}:
            raise ValueError("Nom ou sport invalide")
        if target_time_s is not None and not 0 < target_time_s <= 7 * 86400:
            raise ValueError("Objectif invalide")
        if start_hour is not None and not 0 <= start_hour <= 23:
            raise ValueError("Heure de départ invalide")
        if start_minute is not None and not 0 <= start_minute <= 59:
            raise ValueError("Minute de départ invalide")
        if stop_minutes is not None and not 0 <= stop_minutes <= 1440:
            raise ValueError("Durée d’arrêt invalide")
        if race_date and _iso_date(race_date) != race_date.strip():
            raise ValueError("Date invalide")
    except (ValueError, TypeError, OverflowError, RecursionError):
        return JSONResponse({"error": "Données invalides : vérifie le parcours, les passages et la date."}, status_code=422)

    try:
        # Update existing route or create new one
        route = None
        if route_id is not None:
            result = await db.execute(
                select(Route).where(Route.id == route_id, Route.user_id == user.id)
            )
            route = _visible(result.scalar_one_or_none())
            if route is None:
                return JSONResponse({"error": "Parcours introuvable"}, status_code=404)
        if route is None and not course_data:  # a new route needs its course before its points are checked
            return JSONResponse({"error": "Parcours manquant"}, status_code=400)
        if route is None:
            await _room_for_a_route(db, user)
        total = course_data["total_distance_km"] if course_data else route.total_distance_km
        if any(cp["distance_km"] > total + 0.1 for cp in cps):
            return JSONResponse({"error": "Un passage dépasse la distance du parcours"}, status_code=422)
        async with db.begin_nested():
            if route:
                # Update existing (the course itself is re-sent only for a fresh import)
                route.name = name or route.name
                if course_data:
                    route.course_json = course_data
                    route.total_distance_km = course_data.get("total_distance_km", route.total_distance_km)
                    route.total_elevation_gain = course_data.get("total_elevation_gain", route.total_elevation_gain)
                    route.total_elevation_loss = course_data.get("total_elevation_loss", route.total_elevation_loss)
                # a page that saves only his objective says so (an older one saved its estimate there too); a tab
                # opened before this release re-saving his marked objective as it is leaves it his
                marked = form.get("target_v") == str(TARGET_VERSION) or (
                    (route.params_json or {}).get("target_v") == TARGET_VERSION and target_time_s == route.target_time_s)
                route.target_time_s = target_time_s
                p = {k: v for k, v in (route.params_json or {}).items() if k != "target_v"}
                route.params_json = {**p, "target_v": TARGET_VERSION} if marked else p
                if "race_date" in form: route.race_date = _iso_date(race_date)
                if start_hour is not None: route.start_hour = start_hour
                if start_minute is not None: route.start_minute = start_minute
                if sport_type: route.sport_type = sport_type
                if "weather_json" in form: route.weather_json = weather_data
                if stop_minutes is not None: route.stop_minutes = stop_minutes

                # Delete old checkpoints and replace
                from sqlalchemy import delete
                await db.execute(
                    delete(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id)
                )
            else:
                # Create new (its course checked above)
                route = Route(
                    user_id=user.id,
                    name=name or course_data.get("name", "Parcours"),
                    total_distance_km=course_data.get("total_distance_km", 0),
                    total_elevation_gain=course_data.get("total_elevation_gain", 0),
                    total_elevation_loss=course_data.get("total_elevation_loss", 0),
                    course_json=course_data,
                    target_time_s=target_time_s,
                    params_json={"target_v": TARGET_VERSION} if form.get("target_v") == str(TARGET_VERSION) else None,
                    race_date=_iso_date(race_date),
                    start_hour=start_hour,
                    start_minute=start_minute,
                    sport_type=sport_type or "trail",
                    weather_json=weather_data,
                    stop_minutes=stop_minutes,
                )
                db.add(route)

            await db.flush()

            for cp in cps:
                db.add(RouteCheckpoint(
                    route_id=route.id,
                    name=cp["name"],
                    distance_km=cp["distance_km"],
                    elevation=cp["elevation"],
                    kind=cp["kind"], crew=cp["crew"], drop_bag=cp["drop_bag"],
                    cutoff_clock=cp["cutoff_clock"], stop_s=cp.get("stop_s"), target_s=cp.get("target_s"),
                ))
            await db.flush()

        # A successful response must mean the plan is visible to the next
        # request (in particular an immediate export). Yield dependencies may
        # otherwise commit only after sending that response.
        await _commit(db)
        logger.info("Route %d saved for user %d: %s", route.id, user.id, route.name)
        return JSONResponse({"id": route.id, "name": route.name})
    except GpxError as exc:  # the account's routes are at their cap
        return JSONResponse({"error": str(exc)}, status_code=422)
    except Exception:
        logger.exception("Failed to save route")
        return JSONResponse({"error": "Erreur lors de la sauvegarde"}, status_code=500)


@router.post("/api/simulator/routes/{route_id}/reimport", response_class=HTMLResponse)
async def reimport_route_gpx(
    route_id: int,
    request: Request,
    gpx_file: UploadFile,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Refresh an existing route's GPS trace from a re-uploaded GPX, keeping its
    name, checkpoints, objective and conditions untouched.

    Lets users fix routes imported before the full-resolution export fix without
    losing the checkpoints/aid-stations they already set up.
    """
    if await over_quota("gpx", user=user.id):
        return _too_many_imports()
    route = await _get_owned_route(route_id, user, db)
    if not route:
        return HTMLResponse("Parcours non trouvé", status_code=404)

    try:
        content = await _read_gpx_upload(gpx_file)
        course, _, parsed = await asyncio.to_thread(import_course, content, route.name)
        course_data = json.loads(course.model_dump_json())

        # Update only the geometry/elevation; leave everything else as-is.
        route.course_json = course_data
        route.total_distance_km = course.total_distance_km
        route.total_elevation_gain = course.total_elevation_gain
        route.total_elevation_loss = course.total_elevation_loss
        await db.flush()
        await _commit(db)

        logger.info("Route %d trace re-imported for user %d", route.id, user.id)
        return _imported(route, parsed.notice, "p-3", reload=True)
    except GpxError as exc:
        return _gpx_error(str(exc), "p-3")
    except Exception:
        logger.exception("Route re-import failed")
        return _gpx_error("Erreur lors de la mise à jour de la trace.", "p-3")


_FR_WEEKDAYS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
_FR_MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")


def fr_date_label(iso: str | None, today=None) -> str:
    """« sam. 17 oct. » (the year only when it is not this year), whatever the browser's locale.
    The plan page's script writes the same text after an edit."""
    from datetime import date as _date

    if not iso:
        return ""
    try:
        d = _date.fromisoformat(str(iso)[:10])
    except ValueError:
        return ""
    today = today or _date.today()
    label = f"{_FR_WEEKDAYS[d.weekday()]} {d.day} {_FR_MONTHS[d.month - 1]}"
    return label if d.year == today.year else f"{label} {d.year}"


def debrief_mode(race_date: str | None, has_result: bool, today=None) -> str | None:
    """Where the debrief lives on the plan page: "primary" once the race is run (the main
    button), "menu" when the race has no date or is today, None before a dated race."""
    from datetime import date as _date

    if has_result:
        return "primary"
    if not race_date:
        return "menu"
    try:
        d = _date.fromisoformat(str(race_date)[:10])
    except ValueError:
        return "menu"
    today = today or _date.today()
    if d < today:
        return "primary"
    if d == today:
        return "menu"
    return None


async def _page_times(route: Route, db: AsyncSession, user_id: int):
    """The race page's two times, read ONE way: (the predicted course, the athlete's profile, the checkpoints as
    stored, the same normalised, the estimate, the objective)."""
    from app.schemas.simulator import CourseProfile
    from app.services.checkpoints import normalize_checkpoint
    from app.services.race_simulator import build_athlete_gradient_profile

    course = CourseProfile(**route.course_json)
    profile = await build_athlete_gradient_profile(db, user_id)
    cp_result = await db.execute(
        select(RouteCheckpoint)
        .where(RouteCheckpoint.route_id == route.id)
        .order_by(RouteCheckpoint.distance_km)
    )
    cps = [cp.as_dict() for cp in cp_result.scalars().all()]
    ncps = [normalize_checkpoint(c) for c in cps]
    w = route.weather_json if isinstance(route.weather_json, dict) else {}
    sh, sm = (route.start_hour if route.start_hour is not None else 6), (route.start_minute or 0)
    # « Estimation »: the finish with its heat and its planned stops, to the minute, as the printed plan, the
    # phone's copy and the débrief read it; the objective: the saved time, when more than a minute from it
    course, est, _ = _estimate(
        course, profile, sh, sm, await _race_clock(db, user_id, route, course), ncps, route.stop_minutes,
        course.total_distance_km, bool(route.weather_json), float(w.get("heat_factor") or 1.0), w.get("hourly"),
        _aid_kms_from_checkpoints(ncps),
    )
    return course, profile, cps, ncps, _to_minute(est), await _route_objective(db, route, profile)


async def race_times(db: AsyncSession, user_id: int, route_id: int) -> tuple[int | None, int | None] | None:
    """(objective, estimate) of a saved foot race, in seconds, exactly as its page prints them (« Objectif »,
    « Estimation »: _page_times, the page's own reading). What Coaching plans on (services/coaching.race_times): one
    source, never a second estimator. None for a race without a course, a bike or triathlon one, or one that is not
    the account's."""
    route = _visible((await db.execute(select(Route).where(Route.id == route_id, Route.user_id == user_id)
                                       .execution_options(populate_existing=True))).scalar_one_or_none())
    if route is None or not route.course_json or (route.sport_type or "trail") in ("bike", "triathlon"):
        return None
    *_, estimate_s, objective_s = await _page_times(route, db, user_id)
    return objective_s, (estimate_s if estimate_s and estimate_s > 0 else None)


async def _build_route_context(route: Route, db: AsyncSession, user_id: int) -> dict:
    """Shared context for the route detail page and its partial."""
    from app.schemas.simulator import CourseProfile

    course, profile, cps, ncps, estimate_s, objective_s = await _page_times(route, db, user_id)
    w = route.weather_json if isinstance(route.weather_json, dict) else {}
    sh, sm = (route.start_hour if route.start_hour is not None else 6), (route.start_minute or 0)

    coords = course.route_coords or []
    geojson = {
        "type": "Feature",
        "geometry": {
            "type": "LineString",
            "coordinates": [[c[1], c[0], c[3] if len(c) > 3 else 0] for c in coords],
        },
        "properties": {"name": course.name},
    }

    # The table itself, rendered now: no blank band and no round trip before the plan shows.
    initial_table_html = None
    try:
        live = route.live_json or {}
        # No objective: the plan runs on the estimate, to the minute, exactly as the page's own recalculations
        # do (they send no objective then, and the table reads the estimate again with every edit). The first
        # render and the next ones agree, and the hero's « Estimation » plus the start gives the arrival under it.
        tctx = await _passage_table_context(
            db, user_id, CourseProfile(**route.course_json), ncps, objective_s,
            float(w.get("heat_factor") or 1.0), sh, sm, w.get("hourly"), route, route.stop_minutes,
            live.get("anchor_km"), live.get("anchor_clock"), profile=profile, route_id=route.id, estimate_s=estimate_s,
        )
        initial_table_html = templates.get_template("partials/passage_times.html").render(tctx)
    except Exception:
        logger.exception("Initial passage table failed; the page will ask for it")

    p = route.params_json or {}
    from app.services import sante_training as st
    from app.services.training_zones import estimate_training_zones

    today = await st.athlete_today(db, user_id)  # the athlete's day: race day in Seoul is the 15th at 20:54 UTC on the 14th
    mode = debrief_mode(route.race_date, bool(route.result_json), today=today)

    zones = await estimate_training_zones(db, user_id)
    max_hr = zones.get("max_hr")
    try:
        own_cap = int(float(p.get("hr_cap_climb"))) if p.get("hr_cap_climb") not in (None, "") else None
    except (TypeError, ValueError):
        own_cap = None
    scenario = _scenario_settings(p, profile, course, await _known_course(db, user_id, route))
    own = own_values(route, cps, objective_s, scenario)
    return {
        # what he set in place of an estimate (« Revenir aux estimations »: reset_route_to_estimates)
        "own_values": own, "reset_sentence": reset_sentence(own),
        "course": course,
        "profile": profile,
        "initial_table_html": initial_table_html,
        # the debrief is reachable (primary button or menu) in every mode but "before a dated race"
        "debrief_mode": mode,
        "show_debrief": mode is not None,
        "race_date_label": fr_date_label(route.race_date, today=today),
        "start_label": "%02d:%02d" % (route.start_hour if route.start_hour is not None else 6, route.start_minute or 0),
        "scenario": scenario,
        "course_json": course.model_dump_json(),
        "gpx_waypoints": _script_json(cps),
        "geojson": json.dumps(geojson),
        "saved_route_id": route.id,
        "saved_route_name": route.name,
        "saved_target_time_s": route.target_time_s,
        "estimate_s": estimate_s, "objective_s": objective_s,
        "saved_race_date": route.race_date,
        "saved_start_hour": route.start_hour,
        "saved_start_minute": route.start_minute,
        "saved_sport_type": route.sport_type,
        "saved_weather_json": _script_json(route.weather_json) if route.weather_json else None,
        "saved_stop_minutes": route.stop_minutes,
        "saved_live_json": _script_json(route.live_json) if route.live_json else None,
        "race_calibration": getattr(profile, "race_calibration", None),
        "params": route.params_json or {},
        # The same confirmed or corroborated reference as Santé and the load model.
        "hr_cap_climb": own_cap,
        "hr_cap_default": int(round(max_hr * 0.75)) if max_hr and max_hr >= 120 else None,
        "max_hr": max_hr,
        "hr_reference": zones.get("hr_reference"),
    }


@router.get("/simulator/routes/{route_id}", response_class=HTMLResponse)
async def route_detail_page(
    route_id: int,
    request: Request,
    compare: int | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Full server-rendered detail page for a saved route (refresh-safe).

    ``compare`` = an activity id coming from "Comparer à un parcours": the page
    opens on the debrief tab with that activity linked.
    """
    result = await db.execute(
        select(Route).where(Route.id == route_id, Route.user_id == user.id)
    )
    route = _visible(result.scalar_one_or_none())
    if not route:
        raise RouteNotFoundError(route_id)  # full page: the app's 404 page, « Cette course n'existe plus. »

    if route.sport_type == "triathlon":
        ctx = await _tri_plan_context(request, route, db, user)
        ctx["compare_activity_id"] = compare
        return templates.TemplateResponse(
            request, "simulator_route_tri.html", context=ctx,
            headers={"Cache-Control": "no-store"},
        )

    if not route.course_json:
        raise RouteNotFoundError(route_id)

    if route.sport_type == "bike":
        ctx = await _bike_plan_context(request, route, db, user)
        return templates.TemplateResponse(
            request, "simulator_route_bike.html", context=ctx,
            headers={"Cache-Control": "no-store"},
        )

    # road / track / trail from OpenStreetMap, once per trace, in the background
    from app.services.surface import schedule_surface

    schedule_surface(route.id, route.course_json)

    ctx = await _build_route_context(route, db, user.id)
    ctx["user"] = user
    ctx["compare_activity_id"] = compare
    from app.services.race_prep import prep_context, without_taper

    ctx["prep"] = await prep_context(db, user, route)  # « Préparation » (#prep): taper, nights, race week
    from app.services import coaching

    ctx["coaching"] = await coaching.race_entry(db, user, route)  # its plan in Coaching, or the way to make one
    # a plan in Coaching prepares this race: its weeks are the taper, so the page's own taper chart goes and the line
    # to the plan stands in its place (owner, 2026-12-20: « remplacer le bloc Affûtage par un lien vers le plan »)
    ctx["prep"] = without_taper(ctx["prep"], ctx["coaching"])
    if compare:  # arrived from an activity: the debrief is the main action
        ctx["debrief_mode"] = "primary"
        ctx["show_debrief"] = True
    # Don't let the browser serve a stale page (kept hiding UI updates).
    return templates.TemplateResponse(
        request, "simulator_route.html", context=ctx,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/api/simulator/routes/{route_id}", response_class=HTMLResponse)
async def load_route(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Route).where(Route.id == route_id, Route.user_id == user.id)
    )
    route = _visible(result.scalar_one_or_none())
    if not route or not route.course_json:
        return JSONResponse({"error": "Parcours non trouvé"}, status_code=404)

    ctx = await _build_route_context(route, db, user.id)
    return templates.TemplateResponse(request, "partials/gpx_result.html", context=ctx)


@router.patch("/api/simulator/routes/{route_id}")
async def rename_route(
    route_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    name: str = Form(...),
):
    result = await db.execute(
        select(Route).where(Route.id == route_id, Route.user_id == user.id)
    )
    route = _visible(result.scalar_one_or_none())
    if not route:
        return JSONResponse({"error": "Parcours non trouve"}, status_code=404)
    route.name = name.strip()[:200] or route.name  # capped as save_route caps it
    await _commit(db)  # the list reloads as soon as this answers
    return JSONResponse({"id": route.id, "name": route.name})


@router.get("/api/simulator/routes/{route_id}/gpx")
async def export_route_gpx(
    route_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Export a saved route as a GPX file with checkpoints as waypoints."""
    import gpxpy
    import gpxpy.gpx

    if await over_quota("export", user=user.id):
        return _too_many_exports()
    result = await db.execute(
        select(Route).where(Route.id == route_id, Route.user_id == user.id)
    )
    route = _visible(result.scalar_one_or_none())
    if not route or not route.course_json:
        return JSONResponse({"error": "Parcours non trouvé"}, status_code=404)

    # route_coords entries are [lat, lon, cumulative_km, elevation]
    coords = route.course_json.get("route_coords", []) or []
    if not coords:
        return JSONResponse({"error": "Trace GPS indisponible"}, status_code=400)

    cp_result = await db.execute(
        select(RouteCheckpoint)
        .where(RouteCheckpoint.route_id == route_id)
        .order_by(RouteCheckpoint.distance_km)
    )
    checkpoints = cp_result.scalars().all()

    gpx = gpxpy.gpx.GPX()
    gpx.name = route.name
    gpx.creator = "PaceForge"

    track = gpxpy.gpx.GPXTrack(name=route.name)
    gpx.tracks.append(track)
    seg = gpxpy.gpx.GPXTrackSegment()
    track.segments.append(seg)
    for c in coords:
        lat, lon = c[0], c[1]
        elev = c[3] if len(c) > 3 else None
        seg.points.append(gpxpy.gpx.GPXTrackPoint(lat, lon, elevation=elev))

    def _coord_at_km(km: float):
        best, best_d = coords[0], float("inf")
        for c in coords:
            d = abs((c[2] if len(c) > 2 else 0) - km)
            if d < best_d:
                best_d, best = d, c
        return best

    for i, cp in enumerate(checkpoints, start=1):
        c = _coord_at_km(cp.distance_km)
        gpx.waypoints.append(gpxpy.gpx.GPXWaypoint(
            latitude=c[0],
            longitude=c[1],
            elevation=cp.elevation if cp.elevation is not None else (c[3] if len(c) > 3 else None),
            name=f"CP{i} — {cp.name}" if cp.name else f"CP{i}",
            description=f"km {cp.distance_km}",
        ))

    return Response(content=gpx.to_xml(), media_type="application/gpx+xml", headers=_attachment(route.name, ".gpx"))


@router.post("/api/simulator/routes/{route_id}/live")
async def set_live_passage(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    anchor_km: float | None = Form(default=None),
    anchor_clock: str | None = Form(default=None),
    anchor_name: str = Form(default=""),
):
    """Persist (or clear) the race-day passage anchor so a reload keeps it."""
    route = await _get_owned_route(route_id, user, db)
    if not route:
        return JSONResponse({"ok": False}, status_code=404)
    if anchor_km is None or not anchor_clock or _clock_to_s(anchor_clock) is None:
        route.live_json = None
    else:
        route.live_json = {
            "anchor_km": float(anchor_km),
            "anchor_clock": anchor_clock.strip()[:5],
            "anchor_name": (anchor_name or "")[:100],
        }
    await db.flush()
    return JSONResponse({"ok": True, "live": route.live_json})


# ── Bike plan (road book with wind at time of passage) ──

async def _rider_weight(db: AsyncSession, user: User) -> float:
    """The athlete's weight by the one rule (services.athlete_weight: the most recent dated value among the
    weigh-ins and the typed one), else 75 kg."""
    from app.services.athlete_weight import athlete_weight

    w = await athlete_weight(db, user)
    return float(w.kg) if w else 75.0


def _bike_leg_stats(cycling, a: float, b: float) -> dict:
    """Time-weighted wind and power over a leg of the course, plus its mean speed."""
    from app.services.cycling_simulator import wind_label

    parts = [sg for sg in cycling.segments if sg.end_km > a and sg.start_km < b]
    t = sum(sg.predicted_time_s for sg in parts) or 1.0
    power = sum(sg.predicted_power_watts * sg.predicted_time_s for sg in parts) / t
    hw = sum(sg.headwind_ms * sg.predicted_time_s for sg in parts) / t * 3.6
    wk = sum(sg.wind_kmh * sg.predicted_time_s for sg in parts) / t
    speed = (b - a) / (t / 3600) if parts and t > 0 else 0.0
    return {"power_watts": round(power), "headwind_kmh": round(hw, 1), "wind_kmh": round(wk), "wind_label": wind_label(hw, wk), "speed_kmh": round(speed, 1)}


async def _bike_plan_context(request: Request, route: Route, db: AsyncSession, user: User, start_offset_override: int | None = None) -> dict:
    """Everything the bike plan page needs: prediction at the saved parameters,
    wind taken from the saved forecast at each segment's time of passage, and
    the road-book sections."""
    from app.schemas.simulator import CourseProfile
    from app.services.cycling_simulator import (
        build_bike_sections,
        estimate_cda,
        predict_cycling_course,
    )
    from app.services.power_calculator import ftp_for_user

    course = CourseProfile(**route.course_json)
    ftp = await ftp_for_user(db, user)
    p = route.params_json or {}
    rider_weight = float(p.get("rider_weight_kg") or await _rider_weight(db, user))
    bike_weight = float(p.get("bike_weight_kg") or 9.0)
    crr = float(p.get("crr") or 0.005)
    cda_est = await estimate_cda(db, user.id, rider_weight, bike_weight, crr=crr)
    cda = float(p.get("cda") or (cda_est.estimated_cda if cda_est else 0.32))
    target = float(p.get("target_power_watts") or (round(ftp.estimated_ftp * 0.75) if ftp else 200))
    weather = route.weather_json or {}
    wind_mode = p.get("wind_mode") or ("auto" if weather else "none")
    start_hour = route.start_hour if route.start_hour is not None else 8
    start_minute = route.start_minute or 0
    start_offset = start_hour * 3600 + start_minute * 60
    if start_offset_override is not None:  # e.g. triathlon: bike starts after swim + T1
        start_offset = int(start_offset_override) % 86400
        start_hour, start_minute = start_offset // 3600, (start_offset % 3600) // 60

    hourly_wind = None
    wind_speed, wind_dir, wind_source = 0.0, None, None
    if wind_mode == "auto" and weather:
        hw = weather.get("hourly") or {}
        if hw.get("wind"):
            hourly_wind = {"speed": hw["wind"], "dir": hw.get("wind_dir") or [], "points": hw.get("points") or [],
                           # the air density at each segment's time of passage
                           "temps": hw.get("temps") or [], "elevation": hw.get("elevation")}
        else:
            wind_speed = float(weather.get("wind_speed_kmh") or 0)
            wind_dir = weather.get("wind_direction_deg")
        wind_source = weather.get("source")
    elif wind_mode == "manual":
        wind_speed = float(p.get("wind_speed_kmh") or 0)
        wind_dir = p.get("wind_direction_deg")

    def _predict(watts: float):
        return predict_cycling_course(
            course, target_power_watts=watts, rider_weight_kg=rider_weight, bike_weight_kg=bike_weight,
            cda=cda, crr=crr, wind_speed_kmh=wind_speed, wind_direction_deg=wind_dir, wind_source=wind_source,
            ftp_watts=ftp.estimated_ftp if ftp else None, hourly_wind=hourly_wind, start_offset_s=start_offset,
        )

    cycling = _predict(target)
    sections = build_bike_sections(cycling, start_offset)

    # Objective → the constant power it takes (the bike's "even effort").
    required_power = None
    if route.target_time_s and start_offset_override is None:
        from app.services.cycling_simulator import solve_power_for_time

        stop_total = (route.stop_minutes or 0) * 60 * len(_aid_kms_from_checkpoints(
            [cp.as_dict() for cp in (await db.execute(
                select(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id))).scalars().all()]))
        required_power = solve_power_for_time(_predict, max(1, route.target_time_s - stop_total))

    # Checkpoints (aid stations) with passage times, cutoffs and autonomy — the
    # same table as the trail plan, fed by the power model.
    cps: list[dict] = []
    cp_ids: list[int] = []
    passages: list[dict] = []
    autonomy: list[dict] = []
    if start_offset_override is None:
        from app.services.checkpoints import annotate_cutoffs, autonomy_legs
        from app.services.cycling_simulator import build_bike_passage_sections

        cp_res = await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id).order_by(RouteCheckpoint.distance_km))
        cp_rows = cp_res.scalars().all()
        cps = [cp.as_dict() for cp in cp_rows]
        cp_ids = [cp.id for cp in cp_rows]
        aid = _aid_kms_from_checkpoints(cps)
        passages = build_bike_passage_sections(
            cycling, cps, start_offset, route.target_time_s, stop_s_per_aid=(route.stop_minutes or 0) * 60, aid_kms=aid,
        )
        passages = annotate_cutoffs(passages, cps, start_offset)
        autonomy = autonomy_legs(cps, cycling.total_distance_km, passages)
        for ps in passages:
            ps.update(_bike_leg_stats(cycling, float(ps.get("start_km") or 0), float(ps.get("end_km") or 0)))
    return {
        "request": request, "user": user, "route": route,
        "cycling": cycling, "cycling_json": cycling.model_dump_json(), "sections": sections,
        "checkpoints": cps, "cp_ids": cp_ids, "passages": passages, "autonomy": autonomy, "required_power": required_power,
        "kinds": __import__("app.services.checkpoints", fromlist=["KINDS"]).KINDS,
        "ftp": ftp, "cda_est": cda_est,
        "params": {
            "target_power_watts": int(round(target)), "rider_weight_kg": rider_weight, "bike_weight_kg": bike_weight,
            "cda": cda, "crr": crr, "wind_mode": wind_mode,
            "wind_speed_kmh": float(p.get("wind_speed_kmh") or weather.get("wind_speed_kmh") or 0),
            "wind_direction_deg": p.get("wind_direction_deg") if p.get("wind_direction_deg") is not None else weather.get("wind_direction_deg"),
        },
        "weather": weather, "start_hour": start_hour, "start_minute": start_minute, "start_offset_s": start_offset,
    }


@router.post("/api/simulator/routes/{route_id}/bike", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def save_bike_plan(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    target_power_watts: float = Form(...),
    rider_weight_kg: float = Form(...),
    bike_weight_kg: float = Form(default=9.0),
    cda: float = Form(default=0.32),
    crr: float = Form(default=0.005),
    race_date: str = Form(default=""),
    start_time: str = Form(default="08:00"),
    wind_mode: str = Form(default="auto"),
    wind_speed_kmh: float = Form(default=0.0),
    wind_direction_deg: float | None = Form(default=None),
    refresh_weather: str = Form(default=""),
    target_h: str = Form(default=""),
    target_m: str = Form(default=""),
    stop_minutes: str = Form(default=""),
):
    """Save the bike plan parameters (+ date/start/objective), refresh the
    forecast when needed, and re-render the plan."""
    route = await _get_owned_route(route_id, user, db)
    if not route or route.sport_type != "bike":
        return HTMLResponse("", status_code=404)
    try:
        th, tm = int(target_h or 0), int(target_m or 0)
        route.target_time_s = th * 3600 + tm * 60 if (th or tm) else None
    except ValueError:
        pass
    try:
        route.stop_minutes = int(stop_minutes) if stop_minutes.strip() else None
    except ValueError:
        pass

    route.params_json = {  # over the dict: the activities set aside by the débrief live there too
        **(route.params_json or {}),
        "target_power_watts": max(30.0, target_power_watts), "rider_weight_kg": rider_weight_kg,
        "bike_weight_kg": bike_weight_kg, "cda": cda, "crr": crr,
        "wind_mode": wind_mode if wind_mode in ("auto", "manual", "none") else "auto",
        "wind_speed_kmh": wind_speed_kmh, "wind_direction_deg": wind_direction_deg,
    }
    route.race_date = _iso_date(race_date)
    st = _clock_to_s(start_time)
    if st is not None:
        route.start_hour, route.start_minute = st // 3600, (st % 3600) // 60

    saved = route.weather_json or {}
    if route.race_date and (refresh_weather or not saved or saved.get("date") != route.race_date):
        coords = (route.course_json or {}).get("route_coords") or []
        if coords:
            from app.services.weather import get_weather_forecast

            cp_res = await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id).order_by(RouteCheckpoint.distance_km))
            w = await get_weather_forecast(coords[0][0], coords[0][1], route.race_date, points=_route_sample_points(route, [cp.as_dict() for cp in cp_res.scalars().all()]))
            if w:
                w["date"] = route.race_date
                route.weather_json = w
    await db.flush()

    ctx = await _bike_plan_context(request, route, db, user)
    return templates.TemplateResponse(
        request, "partials/bike_plan.html", context=ctx, headers={"Cache-Control": "no-store"},
    )


# ── Triathlon: swim + T1 + bike + T2 + run, one timeline, one fuel plan ──

async def _create_run_route_from_gpx(content: bytes, filename: str, user: User, db: AsyncSession) -> tuple[Route, str | None]:
    """The route, and the import's notice when the file held several tracks."""
    from app.services.race_simulator import build_athlete_gradient_profile, predict_course

    course, snapped, parsed = await asyncio.to_thread(import_course, content, None, _file_title(filename, "Course"))
    profile = await build_athlete_gradient_profile(db, user.id)
    course = predict_course(course, profile)
    route = Route(
        user_id=user.id, name=course.name, total_distance_km=course.total_distance_km,
        total_elevation_gain=course.total_elevation_gain, total_elevation_loss=course.total_elevation_loss,
        course_json=json.loads(course.model_dump_json()), sport_type="trail",
    )
    db.add(route)
    await db.flush()
    for wpt in snapped:
        db.add(RouteCheckpoint(route_id=route.id, name=wpt.get("name", ""), distance_km=wpt.get("distance_km", 0), elevation=wpt.get("elevation")))
    await db.flush()
    return route, parsed.notice


async def _create_bike_route_from_gpx(content: bytes, filename: str, user: User, db: AsyncSession) -> tuple[Route, str | None]:
    course, _, parsed = await asyncio.to_thread(import_course, content, None, _file_title(filename, "Parcours vélo"))
    route = Route(
        user_id=user.id, name=course.name, total_distance_km=course.total_distance_km,
        total_elevation_gain=course.total_elevation_gain, total_elevation_loss=course.total_elevation_loss,
        course_json=json.loads(course.model_dump_json()), sport_type="bike",
    )
    db.add(route)
    await db.flush()
    return route, parsed.notice


_TRI_IF_BY_FORMAT = {"S": (0.90, 1.00), "M": (0.80, 0.90), "half": (0.75, 0.85), "full": (0.65, 0.75)}
_POWER_ZONES = [("Z1 Récupération", 0.0, 0.55), ("Z2 Endurance", 0.56, 0.75), ("Z3 Tempo", 0.76, 0.90),
                ("Z4 Seuil", 0.91, 1.05), ("Z5 VO2max", 1.06, 1.20), ("Z6 Anaérobie", 1.21, 1.50)]


@router.post("/api/simulator/triathlon", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def create_triathlon(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    name: str = Form(default="Triathlon"),
    tri_format: str = Form(default="half"),
    swim_distance_m: float = Form(default=1500),
    swim_pace: str = Form(default="2:00"),
    t1_min: float = Form(default=3),
    t2_min: float = Form(default=2),
    race_date: str = Form(default=""),
    start_time: str = Form(default="07:00"),
    bike_route_id: str = Form(default=""),
    run_route_id: str = Form(default=""),
    bike_gpx: UploadFile | None = File(default=None),
    run_gpx: UploadFile | None = File(default=None),
):
    """Create a triathlon from two legs (existing routes or fresh GPX uploads)."""
    from app.services.triathlon import DEFAULT_T1_S, DEFAULT_T2_S, parse_pace_100m

    def err(msg: str) -> HTMLResponse:
        return HTMLResponse(f'<div class="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-600">{msg}</div>')

    if (bike_gpx or run_gpx) and await over_quota("gpx", user=user.id):
        return _too_many_imports()
    try:
        bike = run = bike_note = run_note = None
        await _room_for_a_route(db, user)
        if bike_gpx is not None and bike_gpx.filename:
            bike, bike_note = await _create_bike_route_from_gpx(await _read_gpx_upload(bike_gpx), bike_gpx.filename, user, db)
        elif bike_route_id.strip():
            bike = await _get_owned_route(int(bike_route_id), user, db)
        if run_gpx is not None and run_gpx.filename:
            run, run_note = await _create_run_route_from_gpx(await _read_gpx_upload(run_gpx), run_gpx.filename, user, db)
        elif run_route_id.strip():
            run = await _get_owned_route(int(run_route_id), user, db)
        if not bike or bike.sport_type != "bike":
            return err("Il manque le parcours vélo : choisis-en un ou importe son GPX.")
        if not run or run.sport_type == "bike":
            return err("Il manque le parcours à pied : choisis-en un ou importe son GPX.")

        pace_s = parse_pace_100m(swim_pace) or 120.0
        st = _clock_to_s(start_time)
        tri = Route(
            user_id=user.id, name=(name or "Triathlon").strip()[:255],
            total_distance_km=round(swim_distance_m / 1000 + bike.total_distance_km + run.total_distance_km, 2),
            total_elevation_gain=(bike.total_elevation_gain or 0) + (run.total_elevation_gain or 0),
            total_elevation_loss=(bike.total_elevation_loss or 0) + (run.total_elevation_loss or 0),
            course_json=None, sport_type="triathlon",
            race_date=race_date.strip() or None,
            start_hour=(st // 3600) if st is not None else 7,
            start_minute=((st % 3600) // 60) if st is not None else 0,
            params_json={
                "format": tri_format if tri_format in _TRI_IF_BY_FORMAT else "half",
                "swim_distance_m": float(swim_distance_m), "swim_pace_s_100m": float(pace_s),
                "t1_s": int(t1_min * 60) if t1_min is not None else DEFAULT_T1_S,
                "t2_s": int(t2_min * 60) if t2_min is not None else DEFAULT_T2_S,
                "bike_route_id": bike.id, "run_route_id": run.id,
            },
        )
        db.add(tri)
        await db.flush()
        await _commit(db)
        logger.info("Triathlon %d created for user %d (bike %d, run %d)", tri.id, user.id, bike.id, run.id)
        return _imported(tri, " ".join(n for n in (bike_note, run_note) if n), "p-3")
    except ValueError as e:
        return err(str(e))
    except Exception:
        logger.exception("Triathlon creation failed")
        return err("Erreur lors de la création du triathlon. Vérifie les fichiers GPX.")


async def _tri_plan_context(request: Request, route: Route, db: AsyncSession, user: User) -> dict:
    from app.schemas.simulator import CourseProfile
    from app.services.power_calculator import ftp_for_user
    from app.services.race_simulator import build_athlete_gradient_profile, predict_course
    from app.services.triathlon import (
        DEFAULT_T1_S,
        DEFAULT_T2_S,
        FORMATS,
        build_timeline,
        fmt_pace_100m,
    )

    p = route.params_json or {}
    bike = await _get_owned_route(int(p["bike_route_id"]), user, db) if p.get("bike_route_id") else None
    run = await _get_owned_route(int(p["run_route_id"]), user, db) if p.get("run_route_id") else None
    if bike and (bike.sport_type != "bike" or not bike.course_json):
        bike = None
    if run and (run.sport_type == "bike" or not run.course_json):
        run = None

    swim_m = float(p.get("swim_distance_m") or 1500)
    pace_s = float(p.get("swim_pace_s_100m") or 120)
    swim_s = int(round(swim_m / 100.0 * pace_s))
    t1_s = int(p.get("t1_s") if p.get("t1_s") is not None else DEFAULT_T1_S)
    t2_s = int(p.get("t2_s") if p.get("t2_s") is not None else DEFAULT_T2_S)
    start_hour = route.start_hour if route.start_hour is not None else 7
    start_minute = route.start_minute or 0
    start_offset = start_hour * 3600 + start_minute * 60

    bike_s, bike_ctx = 0, None
    if bike:
        bike_ctx = await _bike_plan_context(request, bike, db, user, start_offset_override=start_offset + swim_s + t1_s)
        bike_s = int(bike_ctx["cycling"].predicted_total_time_s)

    run_s, run_pred_s = 0, None
    if run:
        profile = await build_athlete_gradient_profile(db, user.id)
        run_start = start_offset + swim_s + t1_s + bike_s + t2_s
        run_course = CourseProfile(**run.course_json)
        course = predict_course(
            run_course, profile,
            start_hour=int(run_start // 3600) % 24, start_minute=int((run_start % 3600) // 60),
            **await _race_clock(db, user.id, route, run_course),
        )
        run_pred_s = int(course.predicted_total_time_s)
        run_s = int(run.target_time_s or run_pred_s)

    timeline = build_timeline(start_offset, swim_s, t1_s, bike_s, t2_s, run_s)
    total_s = swim_s + t1_s + bike_s + t2_s + run_s

    ftp = await ftp_for_user(db, user)
    fmt = p.get("format") if p.get("format") in _TRI_IF_BY_FORMAT else "half"
    power = None
    if ftp:
        lo, hi = _TRI_IF_BY_FORMAT[fmt]
        power = {
            "ftp": int(round(ftp.estimated_ftp)), "if_lo": lo, "if_hi": hi,
            "lo": int(round(ftp.estimated_ftp * lo)), "hi": int(round(ftp.estimated_ftp * hi)),
            "zones": [{"name": n, "lo": int(round(ftp.estimated_ftp * a)), "hi": int(round(ftp.estimated_ftp * b))} for n, a, b in _POWER_ZONES],
            "bike_target": bike_ctx["params"]["target_power_watts"] if bike_ctx else None,
            "bike_if": round(bike_ctx["params"]["target_power_watts"] / ftp.estimated_ftp, 2) if bike_ctx and ftp.estimated_ftp else None,
        }

    return {
        "request": request, "user": user, "route": route, "params": p, "fmt": fmt, "formats": FORMATS,
        "bike": bike, "run": run, "bike_ctx": bike_ctx, "run_pred_s": run_pred_s,
        "swim_m": swim_m, "swim_pace": fmt_pace_100m(pace_s), "swim_s": swim_s, "t1_s": t1_s, "t2_s": t2_s,
        "bike_s": bike_s, "run_s": run_s, "total_s": total_s, "timeline": timeline,
        "power": power, "ftp": ftp,
        "start_hour": start_hour, "start_minute": start_minute, "start_offset_s": start_offset,
    }


@router.post("/api/simulator/routes/{route_id}/tri", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def save_tri_plan(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    tri_format: str = Form(default="half"),
    swim_distance_m: float = Form(default=1500),
    swim_pace: str = Form(default="2:00"),
    t1_min: float = Form(default=3),
    t2_min: float = Form(default=2),
    race_date: str = Form(default=""),
    start_time: str = Form(default="07:00"),
):
    from app.services.triathlon import parse_pace_100m

    route = await _get_owned_route(route_id, user, db)
    if not route or route.sport_type != "triathlon":
        return HTMLResponse("", status_code=404)
    p = dict(route.params_json or {})
    p.update({
        "format": tri_format if tri_format in _TRI_IF_BY_FORMAT else p.get("format", "half"),
        "swim_distance_m": float(swim_distance_m), "swim_pace_s_100m": float(parse_pace_100m(swim_pace) or p.get("swim_pace_s_100m") or 120),
        "t1_s": int(max(0.0, t1_min) * 60), "t2_s": int(max(0.0, t2_min) * 60),
    })
    route.params_json = p
    route.race_date = _iso_date(race_date)
    st = _clock_to_s(start_time)
    if st is not None:
        route.start_hour, route.start_minute = st // 3600, (st % 3600) // 60
    await db.flush()
    ctx = await _tri_plan_context(request, route, db, user)
    return templates.TemplateResponse(request, "partials/tri_plan.html", context=ctx, headers={"Cache-Control": "no-store"})


@router.get("/simulator/routes/{route_id}/print", response_class=HTMLResponse)
async def print_route_plan(
    route_id: int, request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        raise RouteNotFoundError(route_id)
    return templates.TemplateResponse(request, "simulator_print.html", context=await _print_plan_context(route, db, user))


@router.get("/api/simulator/routes/{route_id}/offline")
async def offline_route_plan(
    route_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    """A bounded, read-only snapshot. No HTML, map tiles, health readings or credentials."""
    from datetime import datetime, timezone

    if await over_quota("export", user=user.id):
        return _too_many_exports()
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json or route.sport_type == "triathlon":
        raise HTTPException(status_code=404)
    ctx = await _print_plan_context(route, db, user)
    points = []
    for section in ctx["sections"]:
        clock = section.get("adjusted_clock_time_s")  # the plan: on the objective, else on the estimate
        if clock is None:
            clock = section.get("clock_time_s")
        points.append({
            "name": section["end_name"], "km": section["end_km"],
            "clock_s": int(clock) if clock is not None else None,
            "kind": section.get("kind") or "none", "crew": bool(section.get("crew")),
            "drop_bag": bool(section.get("drop_bag")), "cutoff_clock": section.get("cutoff_clock"),
            "cutoff_margin_s": section.get("cutoff_margin_s"),
            "pinned": bool(section.get("pinned")), "passed": bool(section.get("passed")),
        })
    payload = {
        "version": 1, "user_id": user.id, "route_id": route.id, "name": route.name,
        "saved_at": datetime.now(timezone.utc).isoformat(), "race_date": route.race_date,
        "distance_km": route.total_distance_km, "elevation_m": route.total_elevation_gain,
        "start_s": ctx["start_offset_s"], "planned": ctx["has_target"], "points": points,
    }
    if len(points) > 1000 or len(json.dumps(payload).encode()) > 256000:
        raise HTTPException(status_code=413, detail="Ce plan est trop volumineux pour une copie hors connexion.")
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


async def _plan_snapshot(route: Route, db: AsyncSession, user: User) -> dict:
    """The saved plan as the page shows it, for print, the phone's offline copy and the API (/api/v1/plans/{id}):
    the bundle (_plan_bundle), its sections replanned from the race-day passage when one is set (``live_applied``:
    then no scenarios), and the Cible / Optimiste / Sécurité columns."""
    from app.services.race_simulator import build_scenarios, replan_from_passage

    b = await _plan_bundle(route, db, user)
    course, sections, cps = b["course"], b["sections"], b["checkpoints"]
    start_offset_s = b["start_offset_s"]
    aid_kms, stop_min = b["aid_kms"], b["stop_min"]
    live = route.live_json or {}
    live_applied = False
    if live.get("anchor_km") is not None and live.get("anchor_clock"):
        clock_s = _clock_to_s(live["anchor_clock"])
        if clock_s is not None:
            sections, rp = replan_from_passage(
                sections, start_offset_s, b["plan_target_s"],
                float(live["anchor_km"]), clock_s, stop_s_per_aid=stop_min * 60, aid_kms=aid_kms, aid_stops=b.get("aid_stops"),
                clock=b["clock"],
            )
            live_applied = rp is not None
            if live_applied:  # margins against the recalculated clocks
                from app.services.checkpoints import annotate_cutoffs

                sections = annotate_cutoffs(sections, cps, start_offset_s, clock=b["clock"])
    pp = route.params_json or {}
    sc_set = _scenario_settings(pp, b["profile"], course, await _known_course(db, user.id, route), sport=b["sport"])
    scenarios = None if live_applied else build_scenarios(
        sections, start_offset_s, b["plan_target_s"],
        fast_pct=sc_set["fast_pct"], safe_pct=sc_set["safe_pct"],
        switch_km=pp.get("switch_km"), total_distance_km=course.total_distance_km,
        clock=b["clock"],
    )
    return {"bundle": b, "sections": sections, "scenarios": scenarios, "live_applied": live_applied}


async def _print_plan_context(route: Route, db: AsyncSession, user: User) -> dict:
    """One saved plan calculation for print and the phone's offline copy."""
    snap = await _plan_snapshot(route, db, user)
    b, sections, scenarios, live_applied = snap["bundle"], snap["sections"], snap["scenarios"], snap["live_applied"]
    course = b["course"]
    start_offset_s = b["start_offset_s"]

    guide = (await _pacing_guide_for(route, db, user, b)) if b["sport"] != "bike" else None
    legs_guide = None
    if guide:
        from app.services.pacing_guide import leg_instructions

        legs_guide = leg_instructions(guide, sections)
    est = int(b["estimate_s"])  # « Estimé »: the page's « Estimation », the finish with its stops
    total_fmt = f"{est // 3600}h{(est % 3600) // 60:02d}"
    # « Consignes »: per leg, the passage row's own words (cardio ceiling + what to do);
    # the pace is the cell's, so no second one here. Consecutive legs with the same
    # instruction print as one row (« → A, B, C »).
    from app.services.pacing_guide import effort_sentence

    walk_grade = int(round(float(((guide or {}).get("caps") or {}).get("walk_grade") or 18)))
    legs_rows: list[dict] = []
    for lg in legs_guide or []:
        bl = lg.get("block") or {}
        # the leg's own ceiling (the one the row and the watch show): legs merge only when it is equal
        key = (bl.get("cls"), lg.get("hr_cap"), bl.get("hr_free"), bool(lg.get("steep")))
        if legs_rows and legs_rows[-1]["key"] == key and not lg.get("steep"):
            legs_rows[-1]["to_names"].append(lg["to_name"])
        else:
            legs_rows.append({"key": key, "to_names": [lg["to_name"]], "block": lg.get("block"), "steep": lg.get("steep"), "hr_cap": lg.get("hr_cap"),
                              "effort": effort_sentence(bl.get("cls"), None, walk_grade) if bl else None})
    return {
        "day_labels": _day_labels(route.race_date),
        "legs_rows": legs_rows,
        "route": route,
        "course": course,
        "predicted_total_formatted": total_fmt,
        "sections": sections,
        # a plan he set (an objective, pinned times) or a race-day replan; the times are the plan's either way
        "has_target": b["has_objective"] or live_applied,
        "objective_s": b["objective_s"],
        "pinned": b["pinned"],
        "plan_total_s": b["plan_total_s"],
        "start_offset_s": start_offset_s,
        "scenarios": scenarios,
    }


@router.delete("/api/simulator/routes/{route_id}")
async def delete_route(
    route_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Route).where(Route.id == route_id, Route.user_id == user.id)
    )
    route = _visible(result.scalar_one_or_none())
    if route:
        await db.delete(route)
        await _commit(db)  # gone for good before the page drops its card
    return JSONResponse({"ok": True})


def _day_labels(race_date: str | None, n: int = 5) -> list[str]:
    """Weekday names for day 0..n-1 of the race (« ven. », « sam. »…), or « jour 2 »… without a date."""
    from datetime import date as _d
    from datetime import timedelta

    names = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
    try:
        d0 = _d.fromisoformat((race_date or "")[:10])
        return [names[(d0 + timedelta(days=i)).weekday()] for i in range(n)]
    except ValueError:
        return [f"jour {i + 1}" for i in range(n)]


def _iso_date(value: str | None) -> str | None:
    """YYYY-MM-DD or None: a date the browser could not parse must not reach the db."""
    from datetime import date as _d

    try:
        return _d.fromisoformat((value or "").strip()[:10]).isoformat() if value and value.strip() else None
    except ValueError:
        return None


MAX_GPX_BYTES = 12 * 1024 * 1024  # an upload past this is refused unread
MAX_ROUTES = 200  # routes stored per account


def _file_title(filename: str | None, fallback: str) -> str:
    """A course name from the file's name without .gpx, for a GPX that carries none of its own."""
    base = (filename or "").rsplit("/", 1)[-1]
    return (re.sub(r"\.gpx$", "", base, flags=re.I).replace("_", " ").replace("-", " ").strip() or fallback)[:120]


async def _read_gpx_upload(gpx_file: UploadFile) -> bytes:
    """The upload's bytes, refused past MAX_GPX_BYTES without reading further."""
    content = await gpx_file.read(MAX_GPX_BYTES + 1)
    if len(content) > MAX_GPX_BYTES:
        raise GpxError(f"Ce fichier GPX est trop lourd ({MAX_GPX_BYTES // 2**20} Mo au plus).")
    return content


async def _room_for_a_route(db: AsyncSession, user: User) -> None:
    """An account stores MAX_ROUTES routes at most."""
    n = (await db.execute(select(func.count(Route.id)).where(Route.user_id == user.id))).scalar() or 0
    if n >= MAX_ROUTES:
        raise GpxError(f"Tu as déjà {MAX_ROUTES} parcours enregistrés : supprime-en un avant d’en importer un autre.")


async def _commit(db: AsyncSession) -> None:
    """Explicit, before a redirect: the browser follows it at once, and the dependency's own commit comes
    only after the response has been sent."""
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise


def _gpx_error(text: str, padding: str = "p-4") -> HTMLResponse:
    """The import's refusal, in the form's message box."""
    return HTMLResponse(f'<div class="rounded-lg border border-red-200 bg-red-50 {padding} text-sm text-red-600">'
                        f"{html.escape(text)}</div>")


def _imported(route: Route, notice: str | None, padding: str = "p-4", reload: bool = False) -> HTMLResponse:
    """HTMX follows the redirect to the route's page — unless the file had other tracks: then the form says
    so, with the link (a redirect would lose the message). On the route's own page (a re-import), the link
    reloads it so the new trace shows."""
    url = f"/simulator/routes/{route.id}"
    if not notice:
        return HTMLResponse(status_code=204, headers={"HX-Redirect": url})
    link = (f'<a href="{url}" class="underline" onclick="window.location.reload(); return false;">Voir la nouvelle trace</a>'
            if reload else f'<a href="{url}" class="underline">Voir le parcours</a>')
    return HTMLResponse(f'<div class="rounded-lg border border-amber-200 bg-amber-50 {padding} text-sm text-amber-700">'
                        f"{html.escape(notice)} {link}</div>")


def _attachment(name: str, suffix: str) -> dict[str, str]:
    """Content-Disposition for « name + suffix »: an ASCII name (the header goes out latin-1) and, RFC 5987,
    the full one for the browsers that read it."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in plain).strip() or "parcours"
    return {"Content-Disposition": f"attachment; filename=\"{safe}{suffix}\"; filename*=UTF-8''{quote(name + suffix, safe='')}"}


# ── Weather ──

def _route_sample_points(route: Route, cps: list[dict]) -> list[list[float]]:
    """[[lat, lon, km]] at every checkpoint and at the finish — where the
    forecast is fetched so each section gets the weather of its own place."""
    coords = (route.course_json or {}).get("route_coords") or []
    if not coords:
        return []

    def at_km(km: float):
        return min(coords, key=lambda c: abs(float(c[2]) - km))

    pts = [[float(at_km(float(cp["distance_km"]))[0]), float(at_km(float(cp["distance_km"]))[1]), float(cp["distance_km"])] for cp in cps]
    last = coords[-1]
    pts.append([float(last[0]), float(last[1]), float(last[2])])
    return pts


@router.post("/api/simulator/weather")
async def get_weather(
    request: Request,
    lat: float = Form(...),
    lon: float = Form(...),
    date: str = Form(...),
    points_json: str = Form(default=""),
    user: User = Depends(get_current_user),
):
    """The race-day forecast (or climate normals) for a signed-in athlete: never an open proxy to Open-Meteo,
    and one upstream call per place, day and points for a while (weather.cached_forecast); a quota per account
    and per address besides (varying places would bypass the cache)."""
    from app.services.weather import cached_forecast

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return JSONResponse({"error": "position invalide"}, status_code=422)
    if await over_quota("weather", user=user.id, ip=client_ip(request)):
        return JSONResponse({"error": "trop de demandes"}, status_code=429, headers={"Retry-After": RETRY_AFTER})
    points = None
    if points_json:
        try:
            points = [p for p in json.loads(points_json) if isinstance(p, list | tuple) and len(p) >= 3][:24]
        except (ValueError, TypeError):
            points = None
    try:
        weather = await cached_forecast(lat, lon, date, points=points)
    except Exception:  # the service already logs; the page shows a retry chip either way
        weather = None
    if not weather:
        # 503, not 500: the upstream is unreachable, nothing is broken here — the client reads the error field
        return JSONResponse({"error": "météo indisponible"}, status_code=503)
    return JSONResponse(weather)


# ── Débrief: the race's activity over the plan ──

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
        route.params_json = {**route.params_json, "result_excluded": sorted(excluded_ids(route) - {activity_id})}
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
    ctx = await _result_compare_context(request, route, db, user)
    return templates.TemplateResponse(request, "partials/result_compare.html", context=ctx)


def _visible(route: Route | None) -> Route | None:
    """The route, or None when its sport is hidden (bike / triathlon while cycling is off)."""
    return None if route is None or sport_hidden(route.sport_type) else route


async def _get_owned_route(route_id: int, user: User, db: AsyncSession) -> Route | None:
    result = await db.execute(
        select(Route).where(Route.id == route_id, Route.user_id == user.id)
    )
    return _visible(result.scalar_one_or_none())


def _aid_kms_from_checkpoints(cps: list[dict]) -> set:
    """Checkpoints typed as an aid station (water / full / base) are stops."""
    return {round(float(cp.get("distance_km") or 0), 1) for cp in cps if (cp.get("kind") or "none") != "none"}


def _stop_progress(cp: dict, total_km: float | None) -> float:
    return float(cp.get("distance_km") or 0) / float(total_km) if total_km else 0.5


def _aid_stops(cps: list[dict], override_min: int | None = None, finish_s: float | None = None,
               total_km: float | None = None) -> dict:
    """{km: stop seconds} for every aid station: its own value when set on the point (wins, even 0), else one value
    everywhere when set (> 0), else the stop model's median stop for its kind, at the runner's finish
    ``finish_s`` and the station's share of the distance (race_simulator.default_stop_s)."""
    from app.services.race_simulator import default_stop_s

    forced = int(override_min) * 60 if override_min else None
    out: dict = {}
    for cp in cps:
        kind = cp.get("kind") or "none"
        own = cp.get("stop_s")
        if own is not None:  # set on the point itself: wins, even 0
            if int(own) > 0:
                out[round(float(cp.get("distance_km") or 0), 1)] = int(own)
            continue
        if kind == "none":
            continue
        stop = forced if forced is not None else default_stop_s(kind, finish_s, _stop_progress(cp, total_km))
        if stop:
            out[round(float(cp.get("distance_km") or 0), 1)] = stop
    return out


ESTIMATE_PASSES = 4  # the estimate's fixed point: stops a few % of the finish, settled to the second in 2-3


def _estimate(course, profile, start_hour: int, start_minute: int, clock: dict, cps: list[dict],
              override_min: int | None, total_km: float | None, own_weather: bool = False, heat_factor: float = 1.0,
              hourly: dict | None = None, aid_kms: set | None = None, fine: list | None = None):
    """Without an objective: (course, estimate, stops). The estimate is a finish time: the moving time at his
    level, each section at its heat, plus the planned stops, which the stop model reads at that very finish (a
    fixed point). The night is read on the clock those stops make; the terrain once (``fine``). The page shows
    it as « Estimation » (to the minute) and every plan without an objective runs on it: the page's, the
    printed one, the phone's copy, the exports and the débrief."""
    from app.services.race_simulator import _fine_terrain, compute_passage_times, predict_course

    fine = fine if fine is not None else _fine_terrain(course, profile)
    course = predict_course(course, profile, start_hour=start_hour, start_minute=start_minute, fine_terrain=fine,
                            own_weather=own_weather, **clock)
    finish, stops = float(course.predicted_total_time_s), {}
    for _ in range(ESTIMATE_PASSES):
        now = _aid_stops(cps, override_min, finish, total_km)
        if now != stops:
            stops = now
            course = predict_course(course, profile, start_hour=start_hour, start_minute=start_minute, fine_terrain=fine,
                                    aid_stops=stops or None, own_weather=own_weather, **clock)
        secs = compute_passage_times(course, cps, None, heat_factor, start_hour, start_minute, hourly,
                                     stop_s_per_aid=(override_min or 0) * 60, aid_kms=aid_kms, aid_stops=stops)
        new = float(secs[-1]["elapsed_s"]) if secs else finish
        settled, finish = abs(new - finish) < 1.0, new
        if settled:
            break
    return course, finish, stops


def _to_minute(seconds: float) -> int:
    """A time as the page shows and plans it: to the minute (fmtHM)."""
    return int((float(seconds) + 30) // 60) * 60


# Until 2026-10-14 the page saved its objective field at every save: his objective, or its own estimate when he
# had not moved it — the moving time at his level from the route's start, his level read with the law of the day.
# Today's page saves only a time he set and marks its saves (TARGET_VERSION, params_json): a marked time is his
# objective, always. An unmarked one is that older page's estimate when within LEGACY_TARGET_SHARE of it — read
# again with that law (race_legacy, frozen for this alone: this release's law moves the owner's estimates 4-10 %)
# or as stored with the course at its import — else his objective.
TARGET_VERSION = 2
LEGACY_TARGET_SHARE = 0.02
LEGACY_TTL_S = 15 * 60
_LEGACY: dict[tuple, tuple[float, float | None]] = {}
_LEGACY_MODELS: dict[int, tuple[float, dict | None]] = {}


def _marked(route: Route) -> bool:
    return (route.params_json or {}).get("target_v") == TARGET_VERSION


def _legacy_cached(route: Route) -> tuple[bool, float | None]:
    """(known, estimate) from the per-worker cache of _legacy_estimate_s, without reading the course."""
    hit = _LEGACY.get((route.id, route.user_id, route.start_hour, route.start_minute))
    return (True, hit[1]) if hit and time.monotonic() - hit[0] < LEGACY_TTL_S else (False, None)


async def _legacy_profile(db: AsyncSession, user_id: int, profile):
    """His profile with his race model as the law before 2026-10-14 read it (race_legacy), no heat in it; the
    model per worker for LEGACY_TTL_S."""
    from app.services import race_legacy

    now = time.monotonic()
    hit = _LEGACY_MODELS.get(user_id)
    if hit and now - hit[0] < LEGACY_TTL_S:
        model = hit[1]
    else:
        model = await race_legacy.legacy_model(db, user_id)
        for k in [k for k, (at, _) in _LEGACY_MODELS.items() if now - at >= LEGACY_TTL_S]:
            del _LEGACY_MODELS[k]
        _LEGACY_MODELS[user_id] = (now, model)
    return profile.model_copy(update={"race_model": model, "race_calibration": None})


def _legacy_estimate_s(route: Route, legacy_profile) -> float | None:
    """What a page before TARGET_VERSION showed, and saved, in the objective field: the moving time at his level
    (``legacy_profile``: _legacy_profile) from the route's own start, by today's prediction (that page's
    predict_course call, without the races' mean heat); per worker for LEGACY_TTL_S. None for a bike or
    triathlon route, or without a course or a profile."""
    from app.schemas.simulator import CourseProfile
    from app.services.race_simulator import predict_course

    known, m = _legacy_cached(route)
    if known:
        return m
    if legacy_profile is None or not route.course_json or (route.sport_type or "trail") in ("bike", "triathlon"):
        return None
    key, now = (route.id, route.user_id, route.start_hour, route.start_minute), time.monotonic()
    try:
        m = float(predict_course(CourseProfile(**route.course_json), legacy_profile.model_copy(),
                                 start_hour=route.start_hour if route.start_hour is not None else 6,
                                 start_minute=route.start_minute or 0).predicted_total_time_s) or None
    except Exception:
        logger.exception("legacy estimate failed for route %s", route.id)
        m = None
    for k in [k for k, (at, _) in _LEGACY.items() if now - at >= LEGACY_TTL_S]:
        del _LEGACY[k]
    _LEGACY[key] = (now, m)
    return m


def _objective_s(route: Route, legacy_s: float | None = None, imported_s: float | None = None) -> int | None:
    """The objective he set. Saved by today's page (TARGET_VERSION): typed by him, his objective whatever the
    estimate says. Saved before: the older page's own estimate when within LEGACY_TARGET_SHARE of it — read again
    (``legacy_s``: _legacy_estimate_s) or stored at the course's import (``imported_s``, else read from the
    course) — else his objective."""
    t = route.target_time_s
    if not t:
        return None
    if _marked(route):
        return int(t)
    if imported_s is None:
        imported_s = (route.course_json or {}).get("predicted_total_time_s")
    for ref in (legacy_s, imported_s):
        try:
            if ref and abs(int(t) - float(ref)) <= LEGACY_TARGET_SHARE * float(ref):
                return None
        except (TypeError, ValueError):
            continue
    return int(t)


async def _route_objective(db: AsyncSession, route: Route, profile) -> int | None:
    """_objective_s, the older page's estimate read again only when the import's does not settle it."""
    t = _objective_s(route)
    if t is None or _marked(route) or (route.sport_type or "trail") in ("bike", "triathlon"):
        return t
    known, m = _legacy_cached(route)
    if not known:
        m = _legacy_estimate_s(route, await _legacy_profile(db, route.user_id, profile))
    return _objective_s(route, legacy_s=m)


# The former fixed Optimiste / Sécurité defaults: saved with the form until 2026-10-14 (it posted both fields),
# they are read as « automatique » (the 20th / 80th percentiles of the finish time) on settings saved before
# then. Today's form sends SCENARIO_VERSION with them (a hidden field): on those, 5 or 10 is his own choice.
LEGACY_SCENARIO_PCTS = (5.0, 10.0)
SCENARIO_VERSION = 2


def _own_pct(value, legacy: float | None) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if legacy is not None and v == legacy else v


def _scenario_settings(params: dict, profile, course, known_course: bool = False, sport: str = "trail") -> dict:
    """Optimiste / Sécurité: the athlete's own percentages when he set them, else the 20th / 80th percentiles of
    his finish time on this course (race_calibration.scenario_pcts: his races' level, how many, how far this
    course is from them). The race model counts only where it set the level (profile.race_calibration). A bike
    plan keeps the former −5 / +10 % (no data on the bike's spread)."""
    from app.services.race_calibration import course_dplus, effort_km, scenario_pcts

    if sport == "bike":
        auto_fast, auto_safe = LEGACY_SCENARIO_PCTS
    else:
        model = getattr(profile, "race_model", None) if getattr(profile, "race_calibration", None) else None
        ekm = effort_km(course.total_distance_km, course_dplus(course)) if course is not None and course.total_distance_km else None
        auto_fast, auto_safe = scenario_pcts(model, ekm, known_course)
    legacy = (None, None) if params.get("scenario_v") == SCENARIO_VERSION else LEGACY_SCENARIO_PCTS
    own_fast = _own_pct(params.get("scenario_fast_pct"), legacy[0])
    own_safe = _own_pct(params.get("scenario_safe_pct"), legacy[1])
    return {
        "fast_pct": own_fast if own_fast is not None else auto_fast,
        "safe_pct": own_safe if own_safe is not None else auto_safe,
        "fast_own": own_fast, "safe_own": own_safe, "fast_auto": auto_fast, "safe_auto": auto_safe,
        "switch_km": params.get("switch_km"),
    }


async def _race_clock(db: AsyncSession, user_id: int, route: Route | None, course, **page) -> dict:
    """race_match.race_clock on the course already parsed (``page``: the page's own date, weather and start)."""
    from app.services.race_match import race_clock

    return await race_clock(db, user_id, route, getattr(course, "route_coords", None) or [], **page)


async def _known_course(db: AsyncSession, user_id: int, route: Route | None) -> bool:
    """He has raced this course before: one of his routes with a linked result is within 3 % of its distance
    and 10 % of its D+ (100 m at least) — this route itself once its result is linked."""
    from sqlalchemy import String, cast

    if route is None or not route.total_distance_km:
        return False
    km, dp = float(route.total_distance_km), float(route.total_elevation_gain or 0)
    rows = (await db.execute(
        select(Route.total_distance_km, Route.total_elevation_gain)
        .where(Route.user_id == user_id, Route.result_json.is_not(None),
               cast(Route.result_json, String) != "null")  # a result set aside is stored as JSON null
    )).all()
    return any(abs(float(k or 0) - km) <= 0.03 * km and abs(float(d or 0) - dp) <= max(100.0, 0.10 * dp) for k, d in rows)


async def _plan_bundle(route: Route, db: AsyncSession, user: User, profile=None) -> dict:
    """Everything derived from a saved trail route, computed ONE way for every
    consumer (pacing guide, exports, debrief): the predicted course,
    the checkpoints with their metadata, the plan sections (target + stops +
    weather), cutoffs, start offset. ``profile``: the athlete's gradient profile when
    the caller already built it (one per request for several routes)."""
    from app.schemas.simulator import CourseProfile
    from app.services.checkpoints import annotate_cutoffs
    from app.services.race_simulator import (
        _fine_terrain,
        build_athlete_gradient_profile,
        compute_passage_times,
        objective_moving_s,
        predict_course,
    )

    cp_result = await db.execute(
        select(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id).order_by(RouteCheckpoint.distance_km)
    )
    cps = [cp.as_dict() for cp in cp_result.scalars().all()]
    aid = _aid_kms_from_checkpoints(cps)
    stop_min = route.stop_minutes or 0

    if route.sport_type == "bike":
        from app.services.cycling_simulator import build_bike_passage_sections

        bctx = await _bike_plan_context(None, route, db, user)
        cycling = bctx["cycling"]
        start_offset_s = bctx["start_offset_s"]
        sections = build_bike_passage_sections(
            cycling, cps, start_offset_s, route.target_time_s, stop_s_per_aid=stop_min * 60, aid_kms=aid,
        )
        sections = annotate_cutoffs(sections, cps, start_offset_s)
        return {
            "course": CourseProfile(**route.course_json), "profile": None, "cycling": cycling, "bike_ctx": bctx,
            "checkpoints": cps, "sections": sections, "predicted_total_s": int(cycling.predicted_total_time_s),
            "start_hour": bctx["start_hour"], "start_minute": bctx["start_minute"], "start_offset_s": start_offset_s,
            "clock": PlanClock(start_offset_s),  # the bike plan reads the start's offset
            "stop_min": stop_min, "aid_kms": aid, "use_target": bool(route.target_time_s),
            "has_objective": bool(route.target_time_s), "objective_s": route.target_time_s,
            "estimate_s": int(cycling.predicted_total_time_s), "plan_target_s": route.target_time_s,
            "pinned": False, "plan_total_s": route.target_time_s,
            "params": route.params_json or {}, "sport": "bike",
        }

    start_hour = route.start_hour if route.start_hour is not None else 6
    start_minute = route.start_minute or 0
    start_offset_s = start_hour * 3600 + start_minute * 60
    course = CourseProfile(**route.course_json)
    if profile is None:
        profile = await build_athlete_gradient_profile(db, user.id)
    total_km = course.total_distance_km
    clock = await _race_clock(db, user.id, route, course)
    plan_clock = PlanClock(start_offset_s, clock.get("race_date"), clock.get("tz"))  # the rows' wall clock, a DST change included
    own_weather = bool(route.weather_json)  # without: the level at the heat his races were run in (predict_course)
    w = route.weather_json if isinstance(route.weather_json, dict) else {}
    heat, hourly = float(w.get("heat_factor") or 1.0), w.get("hourly")
    # the page's two numbers: the estimate (the finish with its heat and stops, to the minute) and the objective
    # (the saved time, when more than a minute from it); the plan runs on the objective, else on the estimate,
    # exactly as the page's table does
    fine = _fine_terrain(course, profile)
    course, est, _ = _estimate(course, profile, start_hour, start_minute, clock, cps, route.stop_minutes, total_km,
                               own_weather, heat, hourly, aid, fine)
    estimate_s = _to_minute(est)
    objective_s = await _route_objective(db, route, profile)
    target = objective_s or estimate_s
    aid_stops = _aid_stops(cps, route.stop_minutes, float(target), total_km)
    course = predict_course(
        course, profile, start_hour=start_hour, start_minute=start_minute,
        plan_moving_s=objective_moving_s(target, course.total_distance_km, cps, stop_min * 60, aid, aid_stops),
        fine_terrain=fine, aid_stops=aid_stops, own_weather=own_weather, **clock,
    )
    sections = compute_passage_times(
        course, cps, target, heat, start_hour, start_minute, hourly,
        stop_s_per_aid=stop_min * 60, aid_kms=aid, aid_stops=aid_stops, objective=objective_s is not None,
        clock=plan_clock,
    )
    sections = annotate_cutoffs(sections, cps, start_offset_s, clock=plan_clock)
    from app.services.race_simulator import is_pinned, plan_total_s

    pinned = is_pinned(sections)
    return {
        "course": course, "profile": profile, "checkpoints": cps, "sections": sections, "aid_stops": aid_stops,
        "predicted_total_s": int(course.predicted_total_time_s),  # the moving time at his level
        "estimate_s": estimate_s, "objective_s": objective_s, "plan_target_s": target,
        "start_hour": start_hour, "start_minute": start_minute, "start_offset_s": start_offset_s,
        "clock": plan_clock,  # the race's clock (plan_clock.PlanClock): the rows' wall clock across a DST change
        "race_clock": clock,  # race_match.race_clock's {race_date, utc_offset_s, tz}: the instants the API dates
        # the sections' plan (adjusted_*) is the one to follow: on the objective, else on the estimate, as the page
        "stop_min": stop_min, "aid_kms": aid, "use_target": True,
        # named a plan (« le plan », « Objectif », the phone's « plan enregistré ») only when he set one: an
        # objective or pinned times
        "has_objective": objective_s is not None or pinned,
        "pinned": pinned,
        # the plan's finish (stops included): the objective, the estimate, or where the pins lead
        "plan_total_s": plan_total_s(sections, start_offset_s, target, clock=plan_clock),
        "params": route.params_json or {}, "sport": "trail",
    }


# ── Pacing guide (terrain-typed instructions) ──

async def _pacing_guide_for(route: Route, db: AsyncSession, user: User, b: dict | None = None) -> dict:
    """The terrain guide with the athlete's ceilings (used by the Pilotage tab,
    the watch export and the printed band)."""
    ctx = await _pacing_context(None, route, db, user, b)
    return ctx["guide"]


async def _pacing_context(request: Request | None, route: Route, db: AsyncSession, user: User,
                          b: dict | None = None) -> dict:
    from app.services.pacing_guide import build_pacing_guide, default_hr_caps, resolve_hr_caps
    from app.services.training_zones import estimate_training_zones

    b = b or await _plan_bundle(route, db, user)  # the caller's own, when it has it: one plan per request
    p = b["params"]
    zones = await estimate_training_zones(db, user.id)
    defaults = default_hr_caps(zones.get("max_hr"))
    rc = resolve_hr_caps(p, zones.get("max_hr"))  # the same ceilings as the passage rows
    caps = {"hr_cap_climb": rc["climb"], "hr_cap_flat": rc["flat"], "hr_release_descent": rc["descent"]}
    walk_grade = rc["walk_grade"]
    guide = build_pacing_guide(b["course"], b["plan_total_s"], walk_grade=walk_grade, plan_sections=b["sections"], **caps)
    return {
        "request": request, "route": route, "route_id": route.id, "guide": guide, "caps": caps,
        "walk_grade": walk_grade, "max_hr": zones.get("max_hr"), "defaults": defaults,
        "hr_reference": zones.get("hr_reference"),
        "has_target": b["has_objective"], "total_km": b["course"].total_distance_km,
        "scenario": _scenario_settings(p, b["profile"], b["course"], await _known_course(db, user.id, route), sport=b["sport"]),
        "checkpoints": b["checkpoints"],
    }


@router.get("/partials/simulator/pacing/{route_id}", response_class=HTMLResponse)
async def pacing_card(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        return HTMLResponse("", status_code=404)
    ctx = await _pacing_context(request, route, db, user)
    return templates.TemplateResponse(
        request, "partials/pacing_guide.html", context=ctx, headers={"Cache-Control": "no-store"},
    )


@router.post("/api/simulator/routes/{route_id}/params", response_class=HTMLResponse)
async def save_route_params(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Heart-rate ceilings (and old scenario fields): only the keys the form
    carries change. « Plafond cardio en montée » alone (Réglages du plan) →
    204, flat and descent derive from it again; the old Pilotage form (it
    posts walk_grade) still gets its card back until it is removed."""
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        return HTMLResponse("", status_code=404)
    form = await request.form()
    p = dict(route.params_json or {})
    if "hr_cap_climb" in form:
        p["hr_cap_climb"] = _form_num(form, "hr_cap_climb", 80, 220, int)
        if p["hr_cap_climb"] is None:
            p.pop("hr_cap_climb", None)  # empty = automatic (75 % of the max HR seen)
        if "hr_cap_flat" not in form and "hr_release_descent" not in form:
            p.pop("hr_cap_flat", None)
            p.pop("hr_release_descent", None)
    for key in ("hr_cap_flat", "hr_release_descent"):
        if key in form:
            p[key] = _form_num(form, key, 80, 220, int)
    if "walk_grade" in form:
        p["walk_grade"] = _form_num(form, "walk_grade", 8, 40) or 18.0
    if "scenario_fast_pct" in form or "scenario_safe_pct" in form or "switch_km" in form:  # older clients
        _apply_scenarios(form, p, route)
    route.params_json = p
    await _commit(db)  # the page recalculates as soon as this answers: with these values
    if "walk_grade" not in form:
        return HTMLResponse(status_code=204)
    ctx = await _pacing_context(request, route, db, user)
    return templates.TemplateResponse(request, "partials/pacing_guide.html", context=ctx, headers={"Cache-Control": "no-store"})


def _form_num(form, key, lo, hi, cast=float):
    raw = form.get(key)
    if raw in (None, ""):
        return None
    try:
        v = cast(float(str(raw).replace(",", ".")))
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, v))


def _apply_scenarios(form, p: dict, route: Route) -> None:
    """The athlete's own Optimiste / Sécurité percentages; an empty field is « automatique » (the 20th / 80th
    percentiles of his finish time, _scenario_settings). Marked SCENARIO_VERSION only when today's form says so
    (its hidden scenario_v): 5 / 10 are then his own; a page opened before (posting its former 5 / 10) is not."""
    if str(form.get("scenario_v") or "") == str(SCENARIO_VERSION):
        p["scenario_v"] = SCENARIO_VERSION
    else:
        p.pop("scenario_v", None)
    for key, hi in (("scenario_fast_pct", 30), ("scenario_safe_pct", 60)):
        v = _form_num(form, key, 0, hi)
        if v is None:
            p.pop(key, None)
        else:
            p[key] = v
    p["switch_km"] = _form_num(form, "switch_km", 0.1, float(route.total_distance_km or 9999))


@router.post("/api/simulator/routes/{route_id}/scenarios")
async def save_route_scenarios(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Optimiste / sécurité margins and the switch point, from the plan page; the page then recalculates."""
    route = await _get_owned_route(route_id, user, db)
    if not route:
        return HTMLResponse("", status_code=404)
    p = dict(route.params_json or {})
    _apply_scenarios(await request.form(), p, route)
    route.params_json = p
    await _commit(db)  # read by the recalculation the page asks for as soon as this answers
    return HTMLResponse(status_code=204)


# ── « Revenir aux estimations » (owner, 4 Dec 2026: « il faudrait pouvoir simplement réinitialiser aux estimations ») ──
# What the athlete can set on the race page in place of a computed value, in the order the page names them. Each one
# is put back by reset_route_to_estimates. Not among them: what only he can answer (the name, the date and the start,
# the points, their kinds, crew, drop bag and cutoffs, the weather fetched for the date, the result, race day's
# recorded passage, his profile).
OWN_LABELS = (
    ("objective", "Objectif"),          # Route.target_time_s (+ params_json.target_v): the estimate's finish instead
    ("pins", "heures fixées"),          # RouteCheckpoint.target_s: each point's estimated passage instead
    ("stops", "arrêts"),                # RouteCheckpoint.stop_s, Route.stop_minutes: the stop model per kind instead
    ("scenarios", "plans de rechange"),  # params_json scenario_* / switch_km: the 20th / 80th percentiles, automatic switch
    ("hr_cap", "plafond cardio"),       # params_json hr_cap_climb: 75 % of the max HR instead
)
_OWN_PLURAL = {"pins", "stops", "scenarios"}
# the plan's settings a reset removes (the older Pilotage form's ceilings and walk grade with « plafond cardio »)
RESET_PARAMS = ("target_v", "scenario_fast_pct", "scenario_safe_pct", "switch_km", "scenario_v",
                "hr_cap_climb", "hr_cap_flat", "hr_release_descent", "walk_grade")


def own_values(route: Route, cps: list[dict], objective_s: int | None, scenario: dict) -> list[str]:
    """The keys of OWN_LABELS he has set on this race, read as the page reads them: the objective it shows
    (_route_objective: an older page's saved estimate is not one), the points' own times and stops, « Même durée
    partout », his own Optimiste / Sécurité / switch point (_scenario_settings), his own cardio ceiling."""
    p = route.params_json or {}
    found = {
        "objective": bool(objective_s),
        "pins": any(c.get("target_s") is not None for c in cps),
        "stops": bool(route.stop_minutes) or any(c.get("stop_s") is not None for c in cps),
        "scenarios": scenario.get("fast_own") is not None or scenario.get("safe_own") is not None
        or scenario.get("switch_km") not in (None, ""),
        "hr_cap": p.get("hr_cap_climb") not in (None, ""),
    }
    return [k for k, _ in OWN_LABELS if found[k]]


def reset_sentence(keys: list[str]) -> str:
    """What « Revenir aux estimations » puts back, naming only what is set: « Objectif, heures fixées et arrêts
    reviennent aux estimations. » (gpx-result.js resetSentence writes the same)."""
    words = [label for k, label in OWN_LABELS if k in keys]
    if not words:
        return ""
    text = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " et " + words[-1]
    plural = len(words) > 1 or keys[0] in _OWN_PLURAL
    return text[0].upper() + text[1:] + (" reviennent aux estimations." if plural else " revient à l'estimation.")


@router.post("/api/simulator/routes/{route_id}/reset")
async def reset_route_to_estimates(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """« Revenir aux estimations »: everything of OWN_LABELS back on the estimates in one request — no objective, no
    point pinned, no stop of his own, the plan's settings automatic. The page's script asks for JSON and redraws;
    a plain form post (no script) comes back to the page."""
    from sqlalchemy import update

    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json or (route.sport_type or "trail") in ("bike", "triathlon"):
        return JSONResponse({"error": "Parcours introuvable"}, status_code=404)
    route.target_time_s = None
    route.stop_minutes = None
    route.params_json = {k: v for k, v in (route.params_json or {}).items() if k not in RESET_PARAMS}
    await db.execute(update(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id)
                     .values(target_s=None, stop_s=None))
    # the row says it changed even when only its points did: Coaching reads the race's times again (coaching.signature)
    from datetime import datetime, timezone

    route.updated_at = datetime.now(timezone.utc)
    await _commit(db)  # the page recalculates, and an export may follow, as soon as this answers
    logger.info("Route %d back on the estimates for user %d", route.id, user.id)
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"id": route.id, "own_values": []})
    from fastapi.responses import RedirectResponse

    return RedirectResponse(f"/simulator/routes/{route.id}", status_code=303)


# ── Pace strategy export (COROS / Garmin) ──

@router.get("/api/simulator/routes/{route_id}/pace-export")
async def export_pace_strategy(
    route_id: int,
    fmt: str = Query("gpx", alias="format"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Target passage times per waypoint, for the watch: timed GPX, TCX course
    (Garmin Virtual Partner) or CSV (COROS pace strategy / spreadsheet)."""
    from app.services.pace_export import build_pace_csv, build_pace_gpx, build_pace_tcx

    if await over_quota("export", user=user.id):
        return _too_many_exports()
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        return JSONResponse({"error": "Parcours non trouvé"}, status_code=404)
    coords = route.course_json.get("route_coords") or []
    if not coords:
        return JSONResponse({"error": "Trace GPS indisponible"}, status_code=400)
    b = await _plan_bundle(route, db, user)
    segs = [g.model_dump() for g in (b["cycling"].segments if b["sport"] == "bike" else b["course"].segments)]
    leg_codes: list[str] = []
    if b["sport"] != "bike":
        from app.services.pacing_guide import leg_instructions

        leg_codes = [li["code"] for li in leg_instructions(await _pacing_guide_for(route, db, user, b), b["sections"])]
    fmt = (fmt or "gpx").lower()
    if fmt == "csv":
        body = build_pace_csv(route.name, b["sections"], b["use_target"], b["start_offset_s"], leg_codes=leg_codes, clock=b["clock"])
        # the BOM: Excel reads a CSV as UTF-8 only with it (« Départ », not « DÃ©part »)
        return Response(content="﻿" + body, media_type="text/csv; charset=utf-8",
                        headers=_attachment(route.name, "-plan.csv"))
    if fmt == "tcx":
        body = build_pace_tcx(route.name, coords, segs, b["sections"], b["use_target"], route.race_date, b["start_offset_s"], leg_codes=leg_codes,
                              clock=b["clock"])
        return Response(content=body, media_type="application/vnd.garmin.tcx+xml",
                        headers=_attachment(route.name, "-plan.tcx"))
    body = build_pace_gpx(route.name, coords, segs, b["sections"], b["use_target"], route.race_date, b["start_offset_s"], leg_codes=leg_codes,
                          clock=b["clock"])
    return Response(content=body, media_type="application/gpx+xml", headers=_attachment(route.name, "-plan.gpx"))


# ── Bike checkpoints (aid stations): server-side editing, plan re-rendered ──

async def _render_bike_plan(request: Request, route: Route, db: AsyncSession, user: User) -> HTMLResponse:
    ctx = await _bike_plan_context(request, route, db, user)
    return templates.TemplateResponse(request, "partials/bike_plan.html", context=ctx, headers={"Cache-Control": "no-store"})


@router.post("/api/simulator/routes/{route_id}/checkpoints", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def add_checkpoint(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    name: str = Form(default=""),
    distance_km: float = Form(...),
):
    from app.services.race_simulator import _elevation_at_km

    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        return HTMLResponse("", status_code=404)
    if name.strip() and 0 < distance_km < (route.total_distance_km or 0):
        from app.schemas.simulator import CourseProfile

        elev = _elevation_at_km(CourseProfile(**route.course_json), float(distance_km))
        db.add(RouteCheckpoint(route_id=route.id, name=name.strip()[:100], distance_km=round(float(distance_km), 1), elevation=elev))
        await db.flush()
    return await _render_bike_plan(request, route, db, user)


@router.post("/api/simulator/routes/{route_id}/checkpoints/{cp_id}", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def update_checkpoint(
    route_id: int,
    cp_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.checkpoints import normalize_checkpoint

    route = await _get_owned_route(route_id, user, db)
    if not route:
        return HTMLResponse("", status_code=404)
    cp = (await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.id == cp_id, RouteCheckpoint.route_id == route.id))).scalar_one_or_none()
    if cp:
        form = await request.form()
        data = cp.as_dict()
        for key in ("name", "distance_km", "kind", "cutoff_clock", "target_s"):
            if key in form:
                data[key] = form.get(key)
        for key in ("crew", "drop_bag"):
            if key in form:
                data[key] = str(form.get(key)).lower() in ("1", "true", "on")
        n = normalize_checkpoint(data)
        if n["name"] and 0 < n["distance_km"] < (route.total_distance_km or 0):
            cp.name, cp.distance_km = n["name"], n["distance_km"]
        cp.kind, cp.crew, cp.drop_bag, cp.cutoff_clock = n["kind"], n["crew"], n["drop_bag"], n["cutoff_clock"]
        cp.target_s = n["target_s"]
        await db.flush()
    return await _render_bike_plan(request, route, db, user)


@router.post("/api/simulator/routes/{route_id}/checkpoints/{cp_id}/delete", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def delete_checkpoint(
    route_id: int,
    cp_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    route = await _get_owned_route(route_id, user, db)
    if not route:
        return HTMLResponse("", status_code=404)
    cp = (await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.id == cp_id, RouteCheckpoint.route_id == route.id))).scalar_one_or_none()
    if cp:
        await db.delete(cp)
        await db.flush()
    return await _render_bike_plan(request, route, db, user)
