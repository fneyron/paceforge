"""What an assistant linked to an athlete's account may change besides one session (docs/mcp.md › « Les outils »): the
races, the plan's settings, whole weeks at once, a pause, the paces, what was done, the profile and the tests.

Owner, 25 Dec 2026: « Donne toute les capacités au mcp ». Each tool goes through the function the app's own button
calls, with its rules and its refusals; none has a rule of its own. They need a link whose page named them
(McpGrant.manage). What cannot be undone (a race, the whole plan) wants `confirmed_by_athlete`, true only once the
athlete said yes. Left to the app: the account, the consents, the links to the watches, the sharing, and the events
(they write to other people).
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import FormData

from app import features
from app.models.coaching import CoachingPlan, CoachingSession
from app.models.lactate import LactateTest
from app.models.muscles import MuscleTest
from app.models.route import Route
from app.services import club, lactate, muscles, plan_pace, strength
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_runs as cr
from app.services import mcp_tools as tools
from app.services import plain_race as pr
from app.services.auth import over_quota
from app.services.mcp_tools import Caller, ToolError, _day, _one_of, _whole
from app.services.race_plan import TARGET_VERSION

ALLOW = ("Not allowed yet: this link was made when an assistant could only change sessions. The athlete opens "
         "PaceForge › Réglages › Connexions › Claude and taps « Autoriser », once; nothing to do in Claude.")
RACE_SPORTS = {"trail": pr.TRAIL, "road": pr.ROAD, "cycling": pr.BIKE, "triathlon": pr.TRI}
GOALS = {"race": cp.COURSE, "progress": cp.PROGRESSER, "maintain": cp.ENTRETIEN}
WEEKDAY_NUMBERS = {name: i for i, name in enumerate(tools.WEEKDAYS)}
BATCH_MAX = 60  # choix pratique: the sessions written in one call, two months of five a week and a few
BATCH_DAYS = 70  # choix pratique: the days one call may rewrite
WEEKS_SHOWN = 20  # choix pratique: the weeks to come said after a setting changed


# ── reading the arguments ───────────────────────────────────────────────────

def _flag(args: dict, name: str, default: bool | None = None) -> bool:
    value = args.get(name, default)
    if not isinstance(value, bool):
        raise ToolError(f"{name}: true or false.")
    return value


def _within(args: dict, name: str, lo: float, hi: float) -> float:
    value = args.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise ToolError(f"{name}: a number from {lo:g} to {hi:g}.")
    return value


def _weekday(args: dict, name: str) -> int:
    return _one_of(args, name, WEEKDAY_NUMBERS)


def _confirmed(args: dict, what: str) -> None:
    if args.get("confirmed_by_athlete") is not True:
        raise ToolError(f"{what} cannot be undone. Ask the athlete, then call again with confirmed_by_athlete true.")


async def _counted(db: AsyncSession, c: Caller) -> None:
    if await over_quota("mcp_write", user=c.user.id):
        raise ToolError("Too many changes this hour. Try again later.")


# ── what is said back ───────────────────────────────────────────────────────

def settings_of(plan: CoachingPlan, today: date) -> dict:
    """The plan's settings as the athlete (or their assistant) chose them; what is left to PaceForge says « auto »."""
    pause, paced = co.pause_at(plan, today), plan_pace.said(plan.fixed, today)
    out: dict[str, Any] = {
        "goal": next((k for k, v in GOALS.items() if v == plan.intent), "race" if plan.route_id else "progress"),
        "race_id": plan.route_id, "sport": tools.SPORT_NAMES[co.plan_sport(plan)],
        "available_weekdays": [tools.WEEKDAYS[d] for d in plan.weekdays],
        "long_session_weekday": tools.WEEKDAYS[plan.long_day],
        "weekday_max_minutes": plan.weekday_minutes or "auto",
        "starting_weekly_minutes": plan.base_minutes, "peak_weekly_minutes": plan.peak_minutes or "auto",
        "weekly_sessions": [{"weekday": tools.WEEKDAYS[f.day], "minutes": f.minutes, "name": f.name,
                             "written_by_the_plan": f.written} for f in co.fixed_of(plan)],
        "strength_sessions": not strength.is_off(plan), "adapted_to_recovery": plan.form_on_at is not None,
        "light_week_every_4_weeks": (co.next_light_week(plan, today) or "auto"),
        "days_off": sorted(d.isoformat() for d in co.off_days(plan) if d >= today)}
    if pause:
        out["pause"] = {"from": pause[0].isoformat(), "resume_on": (pause[1] + timedelta(days=1)).isoformat()}
    if paced:
        out["threshold_pace_set"] = {"s_per_km": paced[0], "until": paced[1].isoformat()}
    return out


def _weeks_ahead(state: co.State) -> list[dict]:
    monday0 = cp.monday_of(state.clock.today)
    minutes: dict[date, int] = {}
    for r in state.rows:
        if r.status != co.CANCELLED and r.kind != cp.RACE:
            minutes[cp.monday_of(r.day)] = minutes.get(cp.monday_of(r.day), 0) + int(r.minutes)
    return [{"monday": w.monday.isoformat(), "phase": cp.PHASES.get(w.phase, w.phase), "light_week": w.light,
             "planned_minutes": minutes.get(w.monday, 0)}
            for w in state.weeks if w.monday >= monday0][:WEEKS_SHOWN]


async def _settled(db: AsyncSession, c: Caller, plan: CoachingPlan, done: str, **more: Any) -> dict:
    """The plan read again after a setting changed, as its page does."""
    await db.flush()
    state = await co.sync(db, plan, c.user)
    out = {"result": done, **more, "settings": settings_of(state.plan, state.clock.today),
           "weeks": _weeks_ahead(state), "watch": await tools._watch(db, c.user)}
    await db.commit()
    tools.logger.info("MCP: %s for user %d", done, c.user.id)
    return out


# ── the races ───────────────────────────────────────────────────────────────

async def _race(db: AsyncSession, c: Caller, args: dict) -> Route:
    from app.routers import api_v1

    race = await db.scalar(api_v1._visible_routes(c.user).where(Route.id == _whole(args, "race_id")))
    if race is None:
        raise ToolError("No such race: read them with list_races.")
    return race


def _target(args: dict, now: int | None = None) -> int | None:
    """The time aimed at, in seconds; 0 minutes: none."""
    if args.get("target_minutes") is None:
        return now
    minutes = _whole(args, "target_minutes")
    if minutes == 0:
        return None
    if not pr.TARGET_RANGE[0] <= minutes * 60 <= pr.TARGET_RANGE[1]:
        raise ToolError(f"target_minutes: from {pr.TARGET_RANGE[0] // 60} to {pr.TARGET_RANGE[1] // 60}, 0 for none.")
    return minutes * 60


def _start(args: dict, race: Route) -> None:
    if args.get("start_time") is None:
        return
    try:
        hour, minute = (int(x) for x in str(args["start_time"]).split(":"))
    except ValueError:
        raise ToolError("start_time: HH:MM.") from None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ToolError("start_time: HH:MM.")
    race.start_hour, race.start_minute = hour, minute


def _race_said(race: Route) -> dict:
    sport = next((k for k, v in RACE_SPORTS.items() if v == race.sport_type), race.sport_type)
    out = {"id": race.id, "name": race.name, "date": race.race_date, "sport": sport,
           "distance_km": race.total_distance_km, "elevation_gain_m": race.total_elevation_gain,
           "target_minutes": round(race.target_time_s / 60) if race.target_time_s else None,
           "start_time": f"{race.start_hour:02d}:{race.start_minute or 0:02d}" if race.start_hour is not None else None,
           "has_course": bool(race.course_json)}
    return {k: v for k, v in out.items() if v is not None}


async def _after_race(db: AsyncSession, c: Caller, done: str, said: dict) -> dict:
    """The plan follows its race: read again when there is one."""
    await db.flush()
    plan = await co.get_plan(db, c.user.id) if features.coaching_for(c.user) else None
    if plan is None:
        await db.commit()
        tools.logger.info("MCP: %s for user %d", done, c.user.id)
        return {"result": done, "race": said, "plan": "No training plan yet: update_plan makes one."}
    return await _settled(db, c, plan, done, race=said)


async def create_race(db: AsyncSession, c: Caller, args: dict) -> dict:
    from app.routers.simulator_shared import _room_for_a_route
    from app.services.gpx import GpxError
    from app.services.sante_training import athlete_today

    sport = _one_of(args, "sport", RACE_SPORTS)
    _day(args, "date")
    form = {"sport": sport, "name": args.get("name"), "race_date": args["date"], "km": args.get("distance_km"),
            "climb": args.get("elevation_gain_m"), "tri_format": args.get("triathlon_format")}
    target = _target(args)
    await _counted(db, c)
    try:
        values = pr.clean(form, await athlete_today(db, c.user.id))
        await _room_for_a_route(db, c.user)
    except (pr.Invalid, GpxError) as e:
        raise ToolError(str(e)) from e
    if target:
        values["params_json"] = {**(values.get("params_json") or {}), "target_v": TARGET_VERSION}
    race = Route(user_id=c.user.id, target_time_s=target, **values)
    _start(args, race)
    race_id = await co.keep_race(db, race)  # the one already there when the same is sent twice
    said = _race_said((await db.scalars(select(Route).where(Route.id == race_id))).one())
    plan = await co.get_plan(db, c.user.id) if features.coaching_for(c.user) else None
    if args.get("aim_the_plan_at_it") is not None and _flag(args, "aim_the_plan_at_it"):
        if plan is None:
            raise ToolError("aim_the_plan_at_it: no training plan yet. Create the race without it, then update_plan.")
        await _remake(db, c, plan, {"race_id": race_id})
    return await _after_race(db, c, "race created", said)


async def update_race(db: AsyncSession, c: Caller, args: dict) -> dict:
    from app.services.sante_training import athlete_today

    await _counted(db, c)
    race = await _race(db, c, args)
    today = await athlete_today(db, c.user.id)
    target = _target(args, race.target_time_s)
    course = [k for k in ("sport", "distance_km", "elevation_gain_m", "triathlon_format") if args.get(k) is not None]
    if pr.is_plain(race):
        form: dict[str, Any] = {
            "sport": _one_of(args, "sport", RACE_SPORTS) if args.get("sport") is not None else race.sport_type,
            "name": args.get("name", race.name), "race_date": args.get("date", race.race_date),
            "km": args.get("distance_km", round(race.total_distance_km or 0, 1)),
            "climb": args.get("elevation_gain_m", race.total_elevation_gain)}
        if form["sport"] == pr.TRI:
            if args.get("triathlon_format") is not None:
                form["tri_format"] = args["triathlon_format"]
            else:
                legs = pr.tri_legs(race)
                form |= {"tri_format": pr.OTHER, "leg_swim": legs.swim, "leg_bike": legs.bike, "leg_run": legs.run}
        try:
            pr.change(race, pr.clean(form, today, kept_day=race.race_date), target)
        except pr.Invalid as e:
            raise ToolError(str(e)) from e
    else:
        if course:
            raise ToolError(f"{', '.join(course)}: this race has its GPX course, which says them.")
        if args.get("date") is not None:
            day = _day(args, "date")
            if day.isoformat() != race.race_date and not today <= day <= today + timedelta(days=pr.AHEAD_DAYS):
                raise ToolError("date: from today, within three years.")
            race.race_date = day.isoformat()
        if args.get("name") is not None:
            race.name = " ".join(str(args["name"]).split())[:pr.NAME_MAX] or race.name
        if args.get("target_minutes") is not None:
            race.target_time_s = target
            race.params_json = {**(race.params_json or {}), "target_v": TARGET_VERSION}
    _start(args, race)
    return await _after_race(db, c, "race updated", _race_said(race))


async def delete_race(db: AsyncSession, c: Caller, args: dict) -> dict:
    race = await _race(db, c, args)
    _confirmed(args, f"Deleting « {race.name} » with its course, checkpoints and notes")
    await _counted(db, c)
    said = _race_said(race)
    await db.delete(race)
    return await _after_race(db, c, "race deleted", said)


# ── the plan's settings ─────────────────────────────────────────────────────

AVAILABILITY = {"available_weekdays", "long_session_weekday", "weekday_max_minutes"}


def _available(args: dict, plan: CoachingPlan | None) -> tuple[list[int], int | None, Any]:
    """(weekdays, long day, weekday limit) asked, else the plan's; a long day off the days is said, never moved."""
    days = list(plan.weekdays) if plan else []
    if args.get("available_weekdays") is not None:
        asked = args["available_weekdays"]
        if not isinstance(asked, list) or not all(isinstance(d, str) and d in WEEKDAY_NUMBERS for d in asked):
            raise ToolError(f"available_weekdays: a list among {', '.join(tools.WEEKDAYS)}.")
        days = sorted({WEEKDAY_NUMBERS[d] for d in asked})
    if not 2 <= len(days) <= 6:
        raise ToolError("available_weekdays: 2 to 6 days (one rest day stays).")
    long_day = plan.long_day if plan else None
    if args.get("long_session_weekday") is not None:
        long_day = _weekday(args, "long_session_weekday")
        if long_day not in days:
            raise ToolError("long_session_weekday: one of the available weekdays.")
    limit: Any = co.KEEP
    if args.get("weekday_max_minutes") is not None:
        limit = _whole(args, "weekday_max_minutes") or ""  # 0: PaceForge's own
    return days, long_day, limit


async def _remake(db: AsyncSession, c: Caller, plan: CoachingPlan | None, args: dict) -> CoachingPlan:
    """« Objectif et volume » saved: the plan made again from this week; what was done and written by hand stays."""
    clock = await co.clock(db, c.user)
    days, long_day, limit = _available(args, plan)
    intent = _one_of(args, "goal", GOALS) if args.get("goal") is not None else plan.intent if plan else None
    route_id = plan.route_id if plan else None
    if args.get("race_id") is not None:
        if args.get("goal") is not None and intent != cp.COURSE:
            raise ToolError("race_id: with goal « race » only.")
        route_id, intent = _whole(args, "race_id"), cp.COURSE
    if intent is None and plan is None:
        raise ToolError("goal: needed to make a plan.")
    if intent == cp.COURSE and route_id is None:
        raise ToolError("race_id: the race to prepare, from list_races or create_race.")
    if args.get("starting_weekly_minutes") is not None:
        base = _within(args, "starting_weekly_minutes", *cp.BASE_RANGE)
    elif plan is not None:
        base = plan.base_minutes
    else:
        raise ToolError("starting_weekly_minutes: needed to make a plan (what the athlete really does now).")
    sport = _one_of(args, "sport", tools.SPORTS) if args.get("sport") is not None else co.KEEP
    peak: Any = co.KEEP
    if args.get("peak_weekly_minutes") is not None:
        peak = _whole(args, "peak_weekly_minutes")
        lo, hi = cp.peak_range(str(sport) if sport is not co.KEEP else co.plan_sport(plan) if plan else cp.RUN)
        if peak and not lo <= peak <= hi:
            raise ToolError(f"peak_weekly_minutes: from {lo} to {hi}, or 0 for PaceForge's own.")
        peak = peak or ""
    if plan is None and sport is co.KEEP:
        sport = cp.RUN
    return await co.save_plan(db, c.user, clock, route_id=route_id, days=days, long_day=long_day, base=base,
                              intent=intent, peak=peak, sport=sport, weekday=limit)


async def update_plan(db: AsyncSession, c: Caller, args: dict) -> dict:
    if not features.coaching_for(c.user):
        raise ToolError("Coaching is not open on this account.")
    if not args:
        raise ToolError("Say what to change.")
    await _counted(db, c)
    plan = await co.get_plan(db, c.user.id)
    made = plan is None
    args = dict(args)
    light = args.pop("light_week", None)
    chosen = None if light in (None, "auto") else _day({"light_week": light}, "light_week")
    if plan is not None and not args:  # the rhythm alone: nothing starts again
        pass
    elif plan is not None and set(args) <= AVAILABILITY:  # the days alone: the progress of the plan stays
        days, long_day, limit = _available(args, plan)
        await co.set_availability(db, plan, await co.clock(db, c.user), days, long_day, limit)
    else:
        plan = await _remake(db, c, plan, args)
    if light is not None:
        co.set_light_week(plan, chosen)
    return await _settled(db, c, plan, "plan created" if made else "plan updated")


async def delete_plan(db: AsyncSession, c: Caller, args: dict) -> dict:
    from app.services import watch_targets

    _confirmed(args, "Stopping the coaching (the plan, its sessions, past ones included, and its sharing)")
    await tools._writing(db, c)
    await co.delete_plan(db, c.user.id)
    await db.commit()
    watch_targets.queue(c.user.id)  # the sessions sent to a watch go too
    tools.logger.info("MCP: plan deleted for user %d", c.user.id)
    return {"result": "plan deleted"}


async def set_days_off(db: AsyncSession, c: Caller, args: dict) -> dict:
    asked = args.get("dates")
    if not isinstance(asked, list) or not 1 <= len(asked) <= 60:
        raise ToolError("dates: 1 to 60 dates.")
    days = [_day({"dates": d}, "dates") for d in asked]
    off = not _flag(args, "available", False)
    state = await tools._writing(db, c)
    for day in days:
        co.set_off(state.plan, day, off, state.clock.today)
    return await _settled(db, c, state.plan, "days off" if off else "days available again")


async def pause_plan(db: AsyncSession, c: Caller, args: dict) -> dict:
    state = await tools._writing(db, c)
    clock = state.clock
    now_set = co.pause_at(state.plan, clock.today)
    first = _day(args, "from", max(now_set[0], clock.today) if now_set else clock.today)
    last = _day(args, "resume_on") - timedelta(days=1)
    runs = [run for sport in (await co.activities_of(db, c.user.id, clock)).values() for run in sport]
    co.set_pause(state.plan, state.rows, first, last, clock.today, clock.now, runs)
    return await _settled(db, c, state.plan, "plan paused")


async def resume_plan(db: AsyncSession, c: Caller, args: dict) -> dict:
    state = await tools._writing(db, c)
    if co.pause_at(state.plan, state.clock.today) is None:
        raise ToolError("No pause running nor to come.")
    co.end_pause(state.plan, state.rows, state.clock.today, state.clock.now)
    return await _settled(db, c, state.plan, "pause ended")


async def set_weekly_session(db: AsyncSession, c: Caller, args: dict) -> dict:
    weekday = _weekday(args, "weekday")
    remove = _flag(args, "remove", False)
    state = await tools._writing(db, c)
    plan = state.plan
    kept = next((f for f in co.fixed_of(plan) if f.day == weekday), None)
    if remove:
        if kept is None:
            raise ToolError("No weekly session on that weekday.")
        await cr.drop_fixed(db, state, c.user, weekday)
        return await _settled(db, c, plan, "weekly session removed")
    minutes = _whole(args, "minutes") if args.get("minutes") is not None else kept.minutes if kept else None
    if minutes is None or not cp.FIXED_RANGE[0] <= minutes <= cp.FIXED_RANGE[1]:
        raise ToolError(f"minutes: from {cp.FIXED_RANGE[0]} to {cp.FIXED_RANGE[1]}.")
    name = args.get("name")
    if name is None:
        by_plan = _flag(args, "written_by_the_plan", kept.written if kept else True)
        name = cp.FIXED_NAME if by_plan else kept.name if kept and not kept.written else cp.FREE_NAME
    one = co.clean_fixed(weekday, minutes, name)
    if kept is None:
        co.add_fixed(plan, one)
    else:
        co.change_fixed(plan, weekday, one)
    return await _settled(db, c, plan, "weekly session set",
                          warnings=co.fixed_warnings(co.fixed_of(plan), plan.long_day))


async def add_club_session(db: AsyncSession, c: Caller, args: dict) -> dict:
    day = _day(args, "date")
    minutes = _whole(args, "minutes") if args.get("minutes") is not None else club.USUAL
    if not club.MINUTES[0] <= minutes <= club.MINUTES[1]:
        raise ToolError(f"minutes: from {club.MINUTES[0]} to {club.MINUTES[1]}.")
    one = SimpleNamespace(date=day.isoformat(), minutes=minutes, hard=_flag(args, "hard", True),
                          text=str(args.get("description") or ""))
    state = await tools._writing(db, c)
    new = club.clean([one], state.rows, state.inputs, state.clock.today)
    if not new:
        raise ToolError(f"date: a day from today, within {club.AHEAD_WEEKS} weeks, that is not the race's, an event's, "
                        "a paused one or already done.")
    await club.put(db, state, new)
    return await _settled(db, c, state.plan, "club session added")


async def set_strength(db: AsyncSession, c: Caller, args: dict) -> dict:
    state = await tools._writing(db, c)
    today = state.clock.today
    if args.get("enabled") is not None:
        strength.turn(state.plan, _flag(args, "enabled"))
    if args.get("date") is not None:
        day = _day(args, "date")
        value = _one_of(args, "status", {"done": "done", "not_done": "undo", "not_that_day": "skip"})
        if day < state.plan.start_monday or value == "done" and day > today:
            raise ToolError("date: a day of the plan; done, today at the latest.")
        strength.tick(state.plan, day, value, today)
    elif args.get("enabled") is None:
        raise ToolError("Say enabled, or date and status.")
    return await _settled(db, c, state.plan, "strength sessions updated")


async def set_recovery_adaptation(db: AsyncSession, c: Caller, args: dict) -> dict:
    on = _flag(args, "enabled")
    state = await tools._writing(db, c)
    await co.set_form(db, state.plan, c.user, on, state.clock)
    return await _settled(db, c, state.plan, "recovery adaptation " + ("on" if on else "off"))


async def set_training_paces(db: AsyncSession, c: Caller, args: dict) -> dict:
    from app.services import watch_targets

    at = _whole(args, "threshold_pace_s_per_km")
    if at and not plan_pace.RANGE[0] <= at <= plan_pace.RANGE[1]:
        raise ToolError(f"threshold_pace_s_per_km: from {plan_pace.RANGE[0]} to {plan_pace.RANGE[1]}, or 0 for "
                        "PaceForge's own.")
    state = await tools._writing(db, c)
    if co.plan_sport(state.plan) == cp.BIKE:
        raise ToolError("Running paces only: a cycling plan reads the FTP (update_profile).")
    today = state.clock.today
    until = _day(args, "until", plan_pace.last_day(today, plan_pace.DEFAULT_DAYS))
    if at and not today <= until <= plan_pace.last_day(today, plan_pace.MAX_DAYS):
        raise ToolError(f"until: from today, within {plan_pace.MAX_DAYS} days.")
    plan_pace.put(state.plan, at or None, until)
    out = await _settled(db, c, state.plan, "paces set" if at else "paces back to PaceForge's own",
                         paces=paces_of(state.plan.fixed, today))
    watch_targets.queue(c.user.id)  # the same sessions, other targets
    return out


def paces_of(fixed: dict | None, today: date, found=None) -> dict | None:
    """The paces of the plan while its threshold is set by hand: from that value, and `found` (the athlete's own
    estimate, for the fast band) when it may be read."""
    from app.services import coaching_pace as pace

    now, critical = plan_pace.said(fixed, today), plan_pace.corrected(found, fixed, today)
    if now is None or critical is None:
        return None
    out: dict[str, Any] = {"easy_not_faster_than": round(pace.easy_cap(critical)),
                           "threshold": [round(x) for x in pace.threshold(critical)]}
    if found is not None:
        out["fast"] = [round(x) for x in pace.vo2max(critical)]
    return {"s_per_km": out, "from": f"the threshold pace set by hand ({now[0]} s/km) until {now[1].isoformat()}"}


# ── the sessions ────────────────────────────────────────────────────────────

def _clearable(row: CoachingSession, today: date) -> bool:
    """A session still to do that a rewriting takes: never a race, an event nor a session of the club's or the
    athlete's own weekly one."""
    return (row.status == co.PLANNED and row.day >= today and row.kind != cp.RACE and not cp.is_held(row.structure))


def _asked_session(args: Any, i: int) -> dict:
    """One session of the batch, read whole before anything is written."""
    if not isinstance(args, dict):
        raise ToolError(f"sessions[{i}]: an object is expected.")
    try:
        if unknown := sorted(set(args) - set(SESSION["properties"])):
            raise ToolError(f"unknown argument: {', '.join(unknown)[:200]}.")
        day, kind = _day(args, "date"), _one_of(args, "kind", tools.KINDS)
        tools._no_aim_with_blocks(args)
        sport = _one_of(args, "sport", tools.SPORTS) if args.get("sport") is not None else None
        built = tools._built(args, kind, sport) if args.get("blocks") else None
        minutes = 0 if built else _whole(args, "minutes")
        if not built and not co.MINUTES_RANGE[0] <= minutes <= co.MINUTES_RANGE[1]:
            raise ToolError(f"minutes: from {co.MINUTES_RANGE[0]} to {co.MINUTES_RANGE[1]}.")
    except (ToolError, co.Invalid) as e:
        raise ToolError(f"sessions[{i}]: {e}") from None
    return {"args": args, "day": day, "kind": kind, "sport": sport, "built": built, "minutes": minutes}


async def write_sessions(db: AsyncSession, c: Caller, args: dict) -> dict:
    """Weeks written in one go. With a span, what the plan still had there is replaced: the first session of a day
    takes the place of the one it held (the app can put « Séance d'origine » back), the others leave."""
    asked = args.get("sessions")
    if not isinstance(asked, list) or not len(asked) <= BATCH_MAX:
        raise ToolError(f"sessions: {BATCH_MAX} at most per call.")
    new = [_asked_session(one, i) for i, one in enumerate(asked)]
    span = None
    if args.get("replace_from") is not None or args.get("replace_to") is not None:
        span = _day(args, "replace_from"), _day(args, "replace_to")
        if not 0 <= (span[1] - span[0]).days < BATCH_DAYS:
            raise ToolError(f"replace_from, replace_to: in order, {BATCH_DAYS} days at most.")
        if any(not span[0] <= s["day"] <= span[1] for s in new):
            raise ToolError("sessions: every date within replace_from and replace_to.")
    elif not new:
        raise ToolError("sessions: at least one, or a span to clear.")
    state = await tools._writing(db, c)
    today, now, plan = state.clock.today, state.clock.now, state.plan
    mine = co.plan_sport(plan)
    if any(not today <= s["day"] <= today + timedelta(days=366) for s in new):
        raise ToolError("sessions: every date from today, within a year.")
    there = [r for r in state.rows if span and span[0] <= r.day <= span[1] and r.status != co.CANCELLED]
    old = [r for r in there if _clearable(r, today)]
    kept = [r for r in there if r not in old and r.status == co.PLANNED and r.day >= today]
    replaced = len(old)
    for i, s in enumerate(new):
        sport = s["sport"] or mine
        try:
            level, pace = tools._aim(s["args"], s["kind"], sport == cp.BIKE)
            row = next((r for r in old if r.day == s["day"] and co.row_sport(r, plan) == sport), None)
            if row is not None:
                old.remove(row)
                if s["built"]:
                    co.edit_built(row, now, s["built"], origin="athlete")
                else:  # the former target, if any, was the former session's
                    co.edit(row, now, kind=s["kind"], minutes=s["minutes"], origin="athlete", level=level,
                            pace=pace or "")
                continue
            row = co.add(db, plan, s["day"], today, now, kind=s["kind"], minutes=s["minutes"], origin="athlete",
                         built=s["built"], sport=s["sport"])
            if level is not None or pace:
                co.edit(row, now, kind=s["kind"], minutes=s["minutes"], origin="athlete", level=level, pace=pace)
        except (ToolError, co.Invalid) as e:
            raise ToolError(f"sessions[{i}]: {e} Nothing was written.") from None
    for row in old:
        await co.remove(db, row, today, now)
    await db.flush()
    state = await co.sync(db, plan, c.user)
    shared = await tools._shared(db, c, state)
    days = {s["day"] for s in new} | {r.day for r in there}
    out = {"result": "sessions written", "written": len(new), "replaced": replaced,
           "left_as_they_are": [tools._session(r, plan, shared) for r in state.rows if r in kept],
           "sessions": [tools._session(r, plan, shared) for r in state.rows
                        if r.status != co.CANCELLED and r.day >= today and r.day in days],
           "weeks": [w for w in _weeks_ahead(state)
                     if any(cp.monday_of(d).isoformat() == w["monday"] for d in days)],
           "watch": await tools._watch(db, c.user)}
    await db.commit()
    tools.logger.info("MCP: %d sessions written, %d replaced for user %d", len(new), replaced, c.user.id)
    return out


async def change_sessions(db: AsyncSession, c: Caller, args: dict) -> dict:
    """The same change on every session of a span that the filters keep: all or none."""
    first, last = _day(args, "from"), _day(args, "to")
    if not 0 <= (last - first).days <= 366:
        raise ToolError("from, to: in order, a year at most.")
    drop = _flag(args, "delete", False)
    change = {k: args[k] for k in ("sport", "kind", "minutes", "intensity") if args.get(k) is not None}
    if drop == bool(change):
        raise ToolError("Say what changes (sport, kind, minutes, intensity), or delete true, not both.")
    weekday = _weekday(args, "only_weekday") if args.get("only_weekday") is not None else None
    kind = _one_of(args, "only_kind", tools.KINDS) if args.get("only_kind") is not None else None
    sport = _one_of(args, "only_sport", tools.SPORTS) if args.get("only_sport") is not None else None
    state = await tools._writing(db, c)
    plan, today = state.plan, state.clock.today
    rows = [r for r in state.rows if first <= r.day <= last and _clearable(r, today)
            and (weekday is None or r.day.weekday() == weekday) and (kind is None or r.kind == kind)
            and (sport is None or co.row_sport(r, plan) == sport)]
    if not rows:
        raise ToolError("No session still to do matches: read the plan with get_training_plan.")
    days = sorted({r.day for r in rows})
    for row in rows:
        if drop:
            await co.remove(db, row, today, state.clock.now)
            continue
        try:
            tools._changed(state, row, change)
        except (ToolError, co.Invalid) as e:
            raise ToolError(f"{row.day.isoformat()}: {e} Nothing was changed.") from None
    return await _settled(db, c, plan, "sessions deleted" if drop else "sessions changed", changed=len(rows),
                          dates=[d.isoformat() for d in days])


async def restore_plan_sessions(db: AsyncSession, c: Caller, args: dict) -> dict:
    """« Séance d'origine » on a whole span: what a person wrote or removed there goes, the plan writes it again."""
    first, last = _day(args, "from"), _day(args, "to")
    if not 0 <= (last - first).days < BATCH_DAYS:
        raise ToolError(f"from, to: in order, {BATCH_DAYS} days at most.")
    state = await tools._writing(db, c)
    today, now = state.clock.today, state.clock.now
    count = 0
    for row in list(state.rows):
        day = row.auto_day or row.day
        if not max(first, today) <= day <= last or row.kind == cp.RACE or cp.is_event(row.structure):
            continue
        if row.auto_day is None:
            if row.status == co.PLANNED and row.origin == "athlete":
                await db.delete(row)
                count += 1
        elif (row.status == co.CANCELLED or row.status == co.PLANNED) and not co.replaceable(row, today) \
                and not (row.structure or {}).get(co.PAUSED):
            row.status, row.origin, row.pinned, row.form, row.day = co.PLANNED, "auto", False, None, day
            row.structure = {k: v for k, v in (row.structure or {}).items() if k not in ("ai", "why", "cible")}
            row.slot_min, row.slot_chosen, row.slot_flag = None, False, None
            co.touch(row, now)
            count += 1
    return await _settled(db, c, state.plan, "plan's own sessions back", changed=count)


async def record_session(db: AsyncSession, c: Caller, args: dict) -> dict:
    """« Fait », « Pas faite », the effort felt and the note, as on the session."""
    state = await tools._writing(db, c)
    row = tools._find(state, args)
    today = state.clock.today
    if all(args.get(k) is None for k in ("status", "effort_felt_1_to_5", "note")):
        raise ToolError("Say status, effort_felt_1_to_5 or note.")
    if args.get("status") is not None:
        status = _one_of(args, "status", {"done": co.DONE, "missed": co.MISSED, "planned": co.PLANNED})
        if status == co.DONE:
            minutes = None
            if args.get("minutes") is not None:
                minutes = int(_within(args, "minutes", *co.MINUTES_RANGE))
            co.set_done(row, today, minutes)
        elif status == co.MISSED:
            co.set_missed(row, today)
        else:
            co.reset_status(row)
    if args.get("effort_felt_1_to_5") is not None:
        co.set_ressenti(row, _whole(args, "effort_felt_1_to_5"))
        if cr.answer_of(row) is not None:
            await db.flush()
            await cr.felt(db, state, c.user, row.id)
    if args.get("note") is not None:
        row.note = co.clean_text(str(args["note"]))
    return await tools._written(db, c, state, row, "recorded")


# ── the profile, the tests, the watch ───────────────────────────────────────

async def update_profile(db: AsyncSession, c: Caller, args: dict) -> dict:
    from datetime import datetime, timezone

    from app.services.heart_rate_zones import valid_max_hr

    if not args:
        raise ToolError("Say what to change.")
    if args.get("weight_kg") is not None:
        tools._health_open(c)
    await _counted(db, c)
    said: dict[str, Any] = {}
    if args.get("max_heart_rate_bpm") is not None:
        value = _whole(args, "max_heart_rate_bpm")
        if value and not valid_max_hr(value):
            raise ToolError("max_heart_rate_bpm: not a maximum heart rate; 0 for the one seen on the runs.")
        c.user.max_heart_rate = said["max_heart_rate_bpm"] = value or None
    if args.get("ftp_watts") is not None:
        value = _whole(args, "ftp_watts")
        if value and not 50 <= value <= 600:
            raise ToolError("ftp_watts: from 50 to 600, or 0 for the one estimated from the rides.")
        c.user.ftp_watts = said["ftp_watts"] = value or None
    if args.get("weight_kg") is not None:
        weight = float(_within(args, "weight_kg", 30, 200))
        c.user.weight_kg, c.user.weight_set_at = weight, datetime.now(timezone.utc)
        said["weight_kg"] = weight
    await db.commit()
    tools.logger.info("MCP: profile updated for user %d", c.user.id)
    return {"result": "profile updated", "profile": said}


async def record_lactate_test(db: AsyncSession, c: Caller, args: dict) -> dict:
    tools._health_open(c)
    stages = args.get("stages")
    if not isinstance(stages, list) or not 1 <= len(stages) <= 30 or not all(isinstance(s, dict) for s in stages):
        raise ToolError("stages: 1 to 30 stages.")
    form: list[Any] = [(k, str(args.get(a) or "")) for k, a in (
        ("tested_on", "date"), ("mode", "unit"), ("device", "device"), ("protocol", "protocol"), ("notes", "notes"))]
    for s in stages:
        form += [(k, "" if s.get(a) is None else str(s[a])) for k, a in (
            ("intensity", "intensity"), ("lactate", "lactate_mmol_l"), ("hr", "heart_rate_bpm"),
            ("minutes", "minutes"))]
    try:
        values = lactate.parse(FormData(form), (await co.clock(db, c.user)).today)
    except ValueError as e:
        raise ToolError(str(e)) from None
    return await _kept_test(db, c, LactateTest(user_id=c.user.id, **values), "/sante/lactate")


async def record_muscle_test(db: AsyncSession, c: Caller, args: dict) -> dict:
    tools._health_open(c)
    form = {"tested_on": str(args.get("date") or ""), "notes": str(args.get("notes") or "")}
    form |= {k: str(v) for k, v in args.items() if k in MUSCLE_FIELDS and v is not None}
    try:
        values = muscles.parse(form, (await co.clock(db, c.user)).today)
    except ValueError as e:
        raise ToolError(str(e)) from None
    return await _kept_test(db, c, MuscleTest(user_id=c.user.id, **values), "/sante/muscles")


async def _kept_test(db: AsyncSession, c: Caller, row: Any, page: str) -> dict:
    from app.config import settings

    await _counted(db, c)
    db.add(row)
    await db.flush()
    out = {"result": "test saved", "page": f"{settings.BASE_URL.rstrip('/')}{page}/{row.id}"}
    await db.commit()
    tools.logger.info("MCP: test saved for user %d", c.user.id)
    return out


async def sync_watch(db: AsyncSession, c: Caller, args: dict) -> dict:
    from app.services import coros as coros_service

    await _counted(db, c)
    conn = await coros_service.connection_for(db, c.user.id)
    if conn is None:
        raise ToolError("No watch account to read: the athlete's watch sends its activities by itself.")
    if conn.needs_reauth or not coros_service.tokens_readable(conn):
        raise ToolError("The watch must be linked again, in PaceForge › Réglages › Connexions.")
    queued = await coros_service.queue_sync(db, conn, pressed=True)
    await db.commit()
    return {"result": "sync started: read the activities again in a minute" if queued else
            "a sync is already running, or could not start: try again in a minute"}


# ── the list ────────────────────────────────────────────────────────────────

_schema, _DATE = tools._schema, tools._DATE
_WEEKDAY = {"type": "string", "enum": list(tools.WEEKDAYS)}
_YES = {"confirmed_by_athlete": {"type": "boolean", "description": "true only once the athlete said yes to this very "
                                 "deletion"}}
_RACE_ID = {"race_id": {"type": "integer", "description": "From list_races"}}
SESSION = _schema({"date": _DATE, "kind": tools._KIND, "sport": {"type": "string", "enum": list(tools.SPORTS)},
                   **tools._CONTENT}, ("date", "kind"))
_RACE = {
    "name": {"type": "string", "maxLength": pr.NAME_MAX}, "date": _DATE,
    "sport": {"type": "string", "enum": list(RACE_SPORTS)},
    "distance_km": {"type": "number", "description": "Not for a triathlon (its format says it)"},
    "elevation_gain_m": {"type": "number", "description": "Trail and cycling"},
    "triathlon_format": {"type": "string", "enum": list(pr.TRI_FORMATS)},
    "target_minutes": {"type": "integer", "description": "The time they aim at, only if they said one; 0: none"},
    "start_time": {"type": "string", "description": "HH:MM"}}
MUSCLE_FIELDS = {name: {"type": "number", "description": f"{t['how']} ({t['unit']})"} for t in muscles.TESTS
                 for name in ([f"{t['key']}_left", f"{t['key']}_right"] if t["sides"] else [t["key"]])}


async def _allowed(run, db: AsyncSession, c: Caller, args: dict) -> dict:
    if not c.grant.manage:
        raise ToolError(ALLOW)
    return await run(db, c, args)


def _needs_yes(run):
    async def checked(db: AsyncSession, c: Caller, args: dict) -> dict:
        return await _allowed(run, db, c, args)
    return checked


_write = tools._write
ACTIONS: dict[str, tuple] = {
    "write_sessions": (
        write_sessions, "Écrire plusieurs séances",
        "Write up to 60 sessions in one call, all or none. With replace_from and replace_to, everything still to do "
        "between those days is replaced by them, days without a session becoming rest days: the way to write a "
        "typical week, light weeks or a whole block (races, events, club sessions and the athlete's own weekly "
        "sessions stay). Without a span, the sessions are added beside what is there. Say the weeks to the athlete "
        "first. restore_plan_sessions undoes it.",
        _schema({"sessions": {"type": "array", "maxItems": BATCH_MAX, "items": SESSION},
                 "replace_from": _DATE, "replace_to": _DATE}, ("sessions",)), _write(True, False)),
    "change_sessions": (
        change_sessions, "Changer plusieurs séances d’un coup",
        "The same change to every session still to do between two days, filtered by weekday, kind or sport: delete "
        "them, or set their sport, kind, duration or intensity. One call makes every Sunday a ride, or takes the "
        "recovery runs off. Races, events, club and weekly sessions stay.",
        _schema({"from": _DATE, "to": _DATE, "only_weekday": _WEEKDAY, "only_kind": tools._KIND,
                 "only_sport": {"type": "string", "enum": list(tools.SPORTS)},
                 "delete": {"type": "boolean"}, "sport": {"type": "string", "enum": list(tools.SPORTS)},
                 "kind": tools._KIND, "minutes": tools._CONTENT["minutes"],
                 "intensity": tools._CONTENT["intensity"]}, ("from", "to")), _write(True, True)),
    "restore_plan_sessions": (
        restore_plan_sessions, "Remettre les séances du plan",
        "Give days back to the plan: what the athlete or an assistant wrote, changed or removed there goes, and "
        "PaceForge writes its own sessions again.",
        _schema({"from": _DATE, "to": _DATE}, ("from", "to")), _write(True, True)),
    "record_session": (
        record_session, "Noter une séance",
        "What happened with a session: done (when no watch recorded it), missed, or planned again; how hard it felt; "
        "a note. Only what the athlete said.",
        _schema({**tools._ID, "status": {"type": "string", "enum": ["done", "missed", "planned"]},
                 "minutes": {"type": "integer", "description": "With done, if not the planned duration"},
                 "effort_felt_1_to_5": {"type": "integer", "minimum": 1, "maximum": 5,
                                        "description": "1 very easy, 5 very hard; for a session done"},
                 "note": {"type": "string", "maxLength": co.NOTE_MAX}}, ("session_id",)), _write(True, True)),
    "update_plan": (
        update_plan, "Régler le plan",
        "Make the training plan, or change its settings: the goal and its race, the weekdays available, the long "
        "session's day, the most a weekday session may last, the starting and peak weekly volumes, which weeks are "
        "lighter. Set the plan first (this, create_race, set_weekly_session), then touch up its sessions. Those to "
        "come are written again; those done, or written by the athlete or an assistant, stay. Changing anything but "
        "the availability or the light weeks starts the progression again from this week. Give only what changes; a new plan needs goal, "
        "available_weekdays and starting_weekly_minutes. The answer gives the weeks as planned: when their minutes stay "
        "under the volume asked (each session grows gently from what was run lately), write them with write_sessions.",
        _schema({"goal": {"type": "string", "enum": list(GOALS)}, **_RACE_ID,
                 "sport": {"type": "string", "enum": list(tools.SPORTS)},
                 "available_weekdays": {"type": "array", "items": _WEEKDAY, "minItems": 2, "maxItems": 6},
                 "long_session_weekday": _WEEKDAY,
                 "weekday_max_minutes": {"type": "integer", "description":
                                         f"Monday to Friday: {', '.join(map(str, cp.WEEKDAY_CHOICES))} (the nearest "
                                         "below is kept), 0 for PaceForge's own"},
                 "starting_weekly_minutes": {"type": "integer", "minimum": cp.BASE_RANGE[0],
                                             "maximum": cp.BASE_RANGE[1],
                                             "description": "What the athlete really does now, not what they aim at"},
                 "peak_weekly_minutes": {"type": "integer", "description":
                                         "The biggest weeks; 0 for PaceForge's own, scaled to the race"},
                 "light_week": {"type": "string", "description":
                                "YYYY-MM-DD, a day of a lighter week: every 4th week from it is lighter. « auto »: "
                                "PaceForge's own rhythm"}}),
        _write(True, True)),
    "delete_plan": (
        delete_plan, "Arrêter le coaching",
        "Delete the whole plan, its past sessions and its sharing. For a break, use pause_plan.",
        _schema(_YES, ("confirmed_by_athlete",)), _write(True, True)),
    "pause_plan": (
        pause_plan, "Mettre le plan en pause",
        f"Illness, injury or holidays: no session until resume_on ({cp.PAUSE_MAX} days at most), then a gentle "
        "return. Sent during a pause, it changes its end.",
        _schema({"from": {**_DATE, "description": "Today by default"},
                 "resume_on": {**_DATE, "description": "The first day of training again"}}, ("resume_on",)),
        _write(True, True)),
    "resume_plan": (
        resume_plan, "Reprendre le plan", "End the pause running, or cancel the one to come.", _schema({}),
        _write(False, True)),
    "set_days_off": (
        set_days_off, "Marquer des jours indisponibles",
        "Days to come when the athlete cannot train: their sessions move to other days. available true: undone.",
        _schema({"dates": {"type": "array", "items": _DATE, "minItems": 1, "maxItems": 60},
                 "available": {"type": "boolean"}}, ("dates",)), _write(True, True)),
    "set_weekly_session": (
        set_weekly_session, "Régler une séance de chaque semaine",
        f"A hard session that comes back every week on one weekday, the plan written around it ({cp.FIXED_MAX} at "
        "most): set, changed or removed.",
        _schema({"weekday": _WEEKDAY, "minutes": {"type": "integer", "minimum": cp.FIXED_RANGE[0],
                                                  "maximum": cp.FIXED_RANGE[1]},
                 "name": {"type": "string", "maxLength": cp.FIXED_NAME_MAX},
                 "written_by_the_plan": {"type": "boolean", "description":
                                         "true: PaceForge writes its content; false: its content is the athlete's or "
                                         "the club's"},
                 "remove": {"type": "boolean"}}, ("weekday",)), _write(True, True)),
    "add_club_session": (
        add_club_session, "Ajouter une séance club",
        "A session the athlete's club or coach gives on one day: it takes the day, and the plan is written around "
        "it. delete_session removes it.",
        _schema({"date": _DATE, "minutes": {"type": "integer", "minimum": club.MINUTES[0],
                                            "maximum": club.MINUTES[1]},
                 "hard": {"type": "boolean"}, "description": {"type": "string", "maxLength": club.TEXT_MAX}},
                ("date",)), _write(True, True)),
    "set_strength": (
        set_strength, "Régler le renforcement",
        "The plan's strength sessions: on or off (enabled), or one day's done, not done, or put off (date, status).",
        _schema({"enabled": {"type": "boolean"}, "date": _DATE,
                 "status": {"type": "string", "enum": ["done", "not_done", "not_that_day"]}}), _write(True, True)),
    "set_recovery_adaptation": (
        set_recovery_adaptation, "Adapter le plan à la forme",
        "Let PaceForge lighten the day's session after a low recovery, or stop it. Needs the athlete's health data "
        "in PaceForge.", _schema({"enabled": {"type": "boolean"}}, ("enabled",)), _write(True, True)),
    "set_training_paces": (
        set_training_paces, "Corriger les allures",
        "Correct every pace of the plan, in the app and on the watch, from one threshold pace, for a while: when the "
        "estimate is ahead of the athlete's real form, as after a break. Easy, threshold and fast paces follow. It "
        "ends by itself; 0 ends it now.",
        _schema({"threshold_pace_s_per_km": {"type": "integer", "description":
                                             f"{plan_pace.RANGE[0]} to {plan_pace.RANGE[1]} seconds per km, or 0"},
                 "until": {**_DATE, "description": f"Last day it holds; {plan_pace.DEFAULT_DAYS} days by default, "
                           f"{plan_pace.MAX_DAYS} at most"}}, ("threshold_pace_s_per_km",)), _write(True, True)),
    "create_race": (
        create_race, "Créer une course",
        "Add a race to the athlete's races. Look for its official date, distance and climb, and say where they come "
        "from. With aim_the_plan_at_it the plan prepares it; else it is only on the calendar and the plan eases "
        "around it. The GPX course is added in the app.",
        _schema({**_RACE, "aim_the_plan_at_it": {"type": "boolean"}}, ("name", "date", "sport")),
        _write(False, True)),
    "update_race": (
        update_race, "Modifier une course",
        "Change a race: only what is given. A race with its GPX keeps its sport, distance and climb.",
        _schema({**_RACE_ID, **_RACE}, ("race_id",)), _write(True, True)),
    "delete_race": (
        delete_race, "Supprimer une course", "Delete a race with its course, checkpoints and objective.",
        _schema({**_RACE_ID, **_YES}, ("race_id", "confirmed_by_athlete")), _write(True, True)),
    "update_profile": (
        update_profile, "Modifier le profil",
        "The athlete's maximum heart rate, FTP or weight, as they or a test gave it: never an estimate.",
        _schema({"max_heart_rate_bpm": {"type": "integer", "description": "0: the one seen on the runs"},
                 "ftp_watts": {"type": "integer", "description": "0: estimated from the rides"},
                 "weight_kg": {"type": "number"}}), _write(True, True)),
    "record_lactate_test": (
        record_lactate_test, "Enregistrer un test au lactate",
        "Save a lactate test the athlete did, stage by stage, with the measured values only.",
        _schema({"date": _DATE, "unit": {"type": "string", "enum": ["pace", "speed", "power"], "description":
                                         "Of the intensities: min:s per km, km/h or watts"},
                 "device": {"type": "string", "maxLength": 80}, "protocol": {"type": "string", "maxLength": 160},
                 "notes": {"type": "string", "maxLength": 1000},
                 "stages": {"type": "array", "minItems": 1, "maxItems": 30, "items": _schema({
                     "intensity": {"type": "string"}, "lactate_mmol_l": {"type": "number"},
                     "heart_rate_bpm": {"type": "integer"}, "minutes": {"type": "number"}},
                     ("intensity", "lactate_mmol_l"))}},
                ("date", "unit", "device", "protocol", "stages")), _write(False, False)),
    "record_muscle_test": (
        record_muscle_test, "Enregistrer des tests musculaires",
        "Save the strength tests the athlete did, both sides of each.",
        _schema({"date": _DATE, "notes": {"type": "string", "maxLength": 1000}, **MUSCLE_FIELDS}, ("date",)),
        _write(False, False)),
    "sync_watch": (
        sync_watch, "Synchroniser la montre",
        "Read the athlete's watch account now, when an outing just finished is missing.", _schema({}),
        {**_write(False, True), "openWorldHint": True}),
}
# registered here, whichever of the two modules is imported first
tools.TOOLS.update({name: (_needs_yes(run), *rest) for name, (run, *rest) in ACTIONS.items()})
