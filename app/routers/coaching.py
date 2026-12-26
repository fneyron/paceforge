"""Coaching (beta, docs/coaching.md): the athlete's plan and calendar, the coach's view, the calendar feed.

Open to every signed-in account by default. COACHING_BETA_USERS can restrict it to listed emails or switch it off:
every route then answers 404 for an account that does not have it. A coach's routes (/coaching/athletes/<id>/…) also
check, at every request, that the link athlete → coach exists and that the athlete still has Coaching: 404 otherwise. The calendar feed takes no session: its token is the
key (the one documented exception to « never a token in a URL »: a calendar app cannot send a header).

The same handlers serve the athlete (/coaching/…) and the coach (/coaching/athletes/<id>/…): `Scope` says who looks
at whose plan. A tap swaps the page's part in place (the road, the board, the day: htmx); without JavaScript the same
forms post and come back to the page.
"""
import logging
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app import features
from app.config import settings
from app.dependencies import get_current_user, get_db
from app.models.coaching import CoachingPlan, CoachingSession
from app.models.muscles import MuscleTest
from app.models.user import User
from app.quick_save import saved
from app.services import club
from app.services import coaching as co
from app.services import coaching_accounts as accounts
from app.services import coaching_agenda as ag
from app.services import coaching_ics as ics
from app.services import coaching_method
from app.services import coaching_pace as pace_
from app.services import coaching_plan as cp
from app.services import coaching_runs as cr
from app.services import coaching_screen as cs_
from app.services import coaching_slots as cs
from app.services import coaching_start as cst
from app.services import coaching_view as cv
from app.services import coros_watch
from app.services import health_consent
from app.services import notifications
from app.services import plain_race as pr
from app.services import problems
from app.services import race_prep as rp
from app.services import strength
from app.services import watch_targets
from app.services.viz import d_full, d_short, fr_int, fr_num, hm

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")
templates.env.filters["fr_num"] = fr_num
templates.env.filters["fr_int"] = fr_int
templates.env.filters["d_full"] = d_full

router = APIRouter(tags=["coaching"])

CODE_ERROR = "Code invalide ou expiré."


async def coaching_user(user: User = Depends(get_current_user)) -> User:
    """The signed-in account, when it has Coaching (every account by default); 404 otherwise (the feature does not
    exist for it)."""
    if not features.coaching_for(user):
        raise HTTPException(status_code=404)
    return user


@dataclass
class Scope:
    viewer: User  # who is signed in
    athlete: User  # whose plan
    coach: bool  # the viewer follows the athlete (never their own plan)
    # the athlete showed this follower their heart rate and recovery (services/coaching.health_shared: their switch,
    # their health consent still given), read at every request; never set on the athlete's own scope
    health: bool = False
    # the follower may change the plan (CoachingLink.can_edit: its sessions and its settings), or only look at it;
    # always True on the athlete's own scope
    edit: bool = True

    @property
    def readonly(self) -> bool:
        """A follower the athlete showed the plan to without the right to change it."""
        return self.coach and not self.edit

    @property
    def sees_health(self) -> bool:
        """The athlete's own page, or a follower the athlete chose to show their heart rate and recovery to."""
        return not self.coach or self.health

    @property
    def base(self) -> str:
        return f"/coaching/athletes/{self.athlete.id}" if self.coach else "/coaching"

    @property
    def origin(self) -> str:
        return "coach" if self.coach else "athlete"


async def own_scope(user: User = Depends(coaching_user)) -> Scope:
    return Scope(user, user, False)


async def coach_scope(athlete_id: int, user: User = Depends(coaching_user), db: AsyncSession = Depends(get_db)) -> Scope:
    """Checked at every request: the link exists, the athlete still has Coaching; and whether the athlete shows this
    follower their heart rate and recovery (turned off: the next page load already hides it)."""
    link = await co.link_of(db, athlete_id, user.id)
    athlete = await db.get(User, athlete_id) if link else None
    if link is None or athlete is None or not features.coaching_for(athlete):
        raise HTTPException(status_code=404)
    return Scope(user, athlete, True, co.health_shared(link, athlete), edit=bool(link.can_edit))


def _writable(scope: Scope) -> None:
    """A change to the plan from a follower who may only look at it: 404, as for a plan they do not follow."""
    if scope.readonly:
        raise HTTPException(status_code=404)


async def editor_scope(scope: Scope = Depends(coach_scope)) -> Scope:
    """A follower's route that changes the plan's settings: only for a person the athlete lets change it."""
    _writable(scope)
    return scope


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _int(value) -> int | None:
    text = str(value or "").strip()
    return int(text) if text.isdigit() else None


def _htmx(request: Request) -> bool:
    return bool(request.headers.get("HX-Request"))


async def _hr_reference(db: AsyncSession, athlete: User, c: co.Clock) -> float | None:
    """The athlete's maximum heart rate when one is known (confirmed, else corroborated by the runs: the reference
    Santé's zones read), for the sessions' heart-rate ranges."""
    try:
        from app.services import heart_rate_reference

        return (await heart_rate_reference.for_athlete(db, athlete.id, c.today, zone=c.zone))["reference"]
    except Exception:
        logger.exception("Coaching: the heart-rate reference failed for user %d", athlete.id)
        return athlete.max_heart_rate


async def _critical(db: AsyncSession, athlete: User, c: co.Clock, streams: bool = True):
    """The athlete's critical speed from their own runs (coaching_pace), for the sessions' paces; None when the runs
    do not give one."""
    from app.services import plan_pace

    try:
        return await plan_pace.for_athlete(db, athlete.id, c.today, streams=streams)
    except Exception:
        logger.exception("Coaching: the critical speed failed for user %d", athlete.id)
        return None


async def _ftp(db: AsyncSession, athlete: User) -> float | None:
    """The athlete's FTP (typed in Réglages, else estimated from their rides with power: power_calculator), for a
    ride's watts (docs/coaching.md › « Le vélo »); None without one."""
    from app.services import power_calculator

    try:
        estimate = await power_calculator.ftp_for_user(db, athlete)
    except Exception:
        logger.exception("Coaching: the FTP failed for user %d", athlete.id)
        return getattr(athlete, "ftp_watts", None)
    return float(estimate.estimated_ftp) if estimate is not None and estimate.estimated_ftp else None


async def _targets(db: AsyncSession, scope: Scope, state: co.State) -> dict:
    """What the tickets' « Cible » reads, once per page: the critical speed, and the maximum heart rate for the
    athlete's own page — and a follower's only when the athlete shows them their heart rate (docs/coaching.md)."""
    # the FTP reads the power of up to 20 rides: only for a plan that holds a ride (its watts are said nowhere else)
    rides = any(co.row_sport(r, state.plan) == cp.BIKE for r in state.rows)
    return {"critical": await _critical(db, scope.athlete, state.clock),
            "ftp": await _ftp(db, scope.athlete) if rides else None,
            "hr_reference": await _hr_reference(db, scope.athlete, state.clock) if scope.sees_health else None}


async def _state(db: AsyncSession, scope: Scope) -> co.State:
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    return await co.sync(db, plan, scope.athlete, watch=not scope.coach)


async def _names(db: AsyncSession, scope: Scope) -> dict:
    """The first names the pages sign with: the athlete's, and — for the athlete's own page — the one person who
    follows the plan (several, or none left: no name, a comment's author is not kept)."""
    followers = [] if scope.coach else await co.coaches_of(db, scope.athlete.id)
    return {"athlete": scope.athlete.firstname or None,
            "follower": followers[0].firstname or None if len(followers) == 1 else None}


async def _coros(db: AsyncSession, scope: Scope, state: co.State, page: dict) -> dict | None:
    """The COROS contract on the athlete's own page, and on a follower's the athlete shows their heart rate and
    recovery to (never another follower's: no health word reaches it): whether Santé's nights come from COROS (the
    form's line then says where it was read), which runs of the plan came from it, and whether the week shown draws one."""
    if not scope.sees_health:
        return None
    from sqlalchemy import select

    from app.models.activity import Activity
    from app.services import coros_data

    used = await coros_data.uses_coros(db, scope.athlete.id)
    ids = {r.activity_id for r in state.rows if r.activity_id is not None}
    from_coros = set((await db.execute(select(Activity.id).where(
        Activity.id.in_(sorted(ids)), Activity.coros_activity_id.is_not(None)))).scalars()) if ids else set()
    week = {c["iso"] for c in page["week"]["days"]}
    return {"nights": used["nights"], "runs": from_coros,
            "week": any(run.id in from_coros for run in state.runs if run.day.isoformat() in week)}


def _month(value: str | None) -> date | None:
    """« 2026-12 » (the month shown), or a whole date."""
    text = str(value or "").strip()
    try:
        return date.fromisoformat(text + "-01") if len(text) == 7 else date.fromisoformat(text) if text else None
    except ValueError:
        return None


def _vue(value) -> str | None:
    value = str(value or "").strip()
    return value if value in cs_.VUES else None


async def _laps(db: AsyncSession, ids: list[int]) -> dict[int, list]:
    """The laps of the runs the calendar shows, in one query (their mini-graphs, the day's « Fait »): never a
    stream."""
    if not ids:
        return {}
    from sqlalchemy import select

    from app.models.activity import Activity

    found = await db.execute(select(Activity.id, Activity.laps).where(Activity.id.in_(ids)))
    return {i: laps for i, laps in found.all() if isinstance(laps, list)}


async def _outing_laps(db: AsyncSession, state: co.State, ids: list[int]) -> dict[int, list]:
    """`_laps`, an outing recorded in pieces (coaching.outings) drawn with its pieces' laps one after the other."""
    shown = [run for run in state.runs if run.id in set(ids)]
    return co.joined_laps(await _laps(db, co.piece_ids(shown)), shown)


async def _view(db: AsyncSession, scope: Scope, state: co.State, *, d: date | None, w: date | None,
                m: date | None, vue: str | None, move: int | None = None) -> dict:
    """The calendar (coaching_screen.page) for the day, week and month asked; with the plan adjusted by an AI
    (services/plan_ai), the day's adjustments — on a follower's page only when the athlete shows them their heart
    rate and recovery (the reasons, never the undo), nothing while the feature is off."""
    from app.services import plan_ai

    ai = scope.sees_health and features.plan_ai_for(scope.athlete)
    day = cs_.anchors(state, d, w, m)[0]
    adjustments = await plan_ai.adjustments(db, scope.athlete, day=day, coach=scope.coach,
                                            shared=scope.health) if ai else []
    ids = cs_.run_ids(state, d, w, m)
    # today's session proposes to be sent to the athlete's watch, the switch off: their own page only
    watch = None if scope.coach else await coros_watch.offered(db, scope.athlete, state.rows, state.clock.today)
    page = cs_.page(state, d=d, w=w, m=m, vue=vue, move=move, coach=scope.coach, health=scope.health,
                    **await _targets(db, scope, state),
                    names=await _names(db, scope), laps=await _outing_laps(db, state, ids),
                    base=scope.base, ai=ai, adjustments=adjustments, readonly=scope.readonly, watch=watch,
                    weak=None if scope.coach else await _weak(db, scope.athlete))
    page["garmin"] = await _garmin(db, scope, state, ids, d, w, m)
    # the events the athlete comes to (Coaching › Événements): on their days, around the day shown (a month on
    # either side covers the month drawn and its week rows)
    from app.services import events as ev

    page["events"] = await ev.for_calendar(db, scope.athlete.id, day - timedelta(days=45), day + timedelta(days=45))
    cs_.merge_events(page, state)
    # … and on the whole road: a dot on their week's bar, and the next thing to come, said in one line
    bars = page["strip"]["bars"] if page.get("strip") else []
    today = state.clock.today
    road = await ev.for_calendar(db, scope.athlete.id, date.fromisoformat(bars[0]["monday"]) if bars else today,
                                 today + timedelta(days=ev.MAX_AHEAD_DAYS))  # past the plan's last week too
    cs_.mark_events(page, state, road, link=not scope.coach)
    # the weekly session shown that day: its form, opened from the session itself (« Modifier »)
    for s in page["detail"]["sessions"]:
        if any(a["kind"] == "fixed" for a in s["actions"]):
            row = next(r for r in state.rows if r.id == s["id"])
            s["fixed"] = _fixed_tool(state.plan, co.weekly_day(row), s)
    return page


async def _weak(db: AsyncSession, user: User) -> list[dict]:
    """The exercises of the athlete's last muscle test (health data: with their consent), for the strength session."""
    from app.services import muscles

    if not health_consent.given(user):
        return []
    test = await db.scalar(select(MuscleTest).where(MuscleTest.user_id == user.id)
                           .order_by(MuscleTest.tested_on.desc(), MuscleTest.id.desc()).limit(1))
    return muscles.exercises(muscles.rows(test)) if test is not None else []


async def _garmin(db: AsyncSession, scope: Scope, state: co.State, ids: list[int], d: date | None, w: date | None,
                  m: date | None) -> dict:
    """The Garmin contract (services/garmin_data) on the calendar: the runs its official connector brought, each
    attributed in its day's « Fait » (« Données fournies par Garmin [modèle] »), the week and the month that draw
    one of them (a cell's graph is its laps) saying it once under their title, a multi-entry view's header; the
    recovery line read from Garmin nights « Calculé à partir de données d’appareils Garmin » (the athlete, and a
    follower the athlete shows their recovery to: the others never read a health word). A follower sees the runs' name, time and distance: data
    shown to a third party, attributed too."""
    from app.services import garmin_data

    runs = await garmin_data.sources_of(db, ids)
    by_day: dict[date, list[dict]] = {}
    for run in state.runs:
        if run.id in runs:
            by_day.setdefault(run.day, []).append(runs[run.id])
    _sel, monday, month = cs_.anchors(state, d, w, m)

    def header(days) -> dict | None:
        found = [src for day in days for src in by_day.get(day, [])]
        return garmin_data.source(header=garmin_data.header_line(s["model"] for s in found)) if found else None

    nights = (await garmin_data.uses_garmin(db, scope.athlete.id))["nights"] if scope.sees_health else False
    return {"runs": runs, "week": header(monday + timedelta(days=i) for i in range(7)),
            "month": header(cs_.month_days(month)), "nights": nights,
            "derived": garmin_data.derived() if nights else None}


async def _main(request: Request, db: AsyncSession, scope: Scope, state: co.State, *, d: date | None = None,
                w: date | None = None, m: date | None = None, vue: str | None = None, move: int | None = None,
                error: str | None = None, note: str | None = None, undo: dict | None = None,
                status_code: int = 200) -> Response:
    """The swapped part (partials/coaching_main.html), for an htmx swap; `note`: a line said in the day (an
    adjustment undone); `undo`: a session just moved, and what « Annuler » sends back."""
    p = await _view(db, scope, state, d=d, w=w, m=m, vue=vue, move=move)
    return templates.TemplateResponse(request, "partials/coaching_main.html", status_code=status_code, context={
        "p": p, "scope": scope, "error": error, "note": note, "undo": undo, "coros": await _coros(db, scope, state, p),
        "swapped": True})


def _query(d: date | None, w: date | None, m: date | None, vue: str | None) -> str:
    parts = [f"jour={d.isoformat()}" if d else "", f"w={w.isoformat()}" if w else "",
             f"m={m.isoformat()[:7]}" if m else "", f"vue={vue}" if vue else ""]
    return "&".join(x for x in parts if x)


async def _after(request: Request, db: AsyncSession, scope: Scope, *, d: date | None, v: str | None = None,
                 error: str | None = None, follow: bool = False, note: str | None = None,
                 moved: tuple[CoachingSession, dict] | None = None) -> Response:
    """After a change: the plan read again (matching, adaptation, regeneration), then the swapped part in place, or
    the page for a browser without JavaScript. Every form says what the calendar was showing (`w`, `m`, `vue`) and
    which day was open (`back`): the calendar stays where it was. `moved`: the session just moved and the plan's
    sessions before it (coaching.before_move): the answer offers « Annuler »."""
    form = await request.form()
    w, back, m = _day(str(form.get("w") or "")), _day(str(form.get("back") or "")), _month(str(form.get("m") or ""))
    vue = _vue(form.get("vue"))
    d = d if follow and not error else back or d  # a session moved: its new day opens
    # asked from the run's own page (its ressenti, its note…: partials/activity_session.html): back to it, read again
    activity = _int(form.get("activite"))
    if activity is not None and not scope.coach:
        await db.commit()
        return RedirectResponse(f"/activity/{activity}{'?refus=1' if error else ''}#seance", status_code=303)
    state = await _state(db, scope)
    if scope.coach and not error:
        await notifications.plan_changed(db, scope.athlete, scope.viewer, state.clock.now, d)
    undo = None
    if moved and not error:
        row, before = moved
        token = co.moved(state.rows, before, row, state.clock.now)
        undo = {"token": token, "id": row.id, "what": cv.short_title(row.kind, row.structure),
                "to": f"{cs_.JOURS_L[row.day.weekday()]} {row.day.day}",
                "w": cp.monday_of(before[row.id]["day"]).isoformat()} if token else None
    await db.commit()
    if not _htmx(request):
        query = _query(d, w, m, vue)
        return RedirectResponse(scope.base + (f"?{query}" if query else "") + "#jour", status_code=303)
    return await _main(request, db, scope, state, d=d, w=w, m=m, vue=vue, error=error, note=note, undo=undo)


async def activity_session(db: AsyncSession, user: User, activity_id: int, started: datetime | None) -> dict | None:
    """What the activity's page says of its session (coaching_screen.activity_card): None without Coaching, without a
    plan, for a run from before the plan. The plan is read again first, as on its own page. Committed here."""
    if not features.coaching_for(user):
        return None
    plan = await co.get_plan(db, user.id)
    if plan is None or started is None or started.date() < plan.start_monday - timedelta(days=1):
        return None
    scope = Scope(user, user, False)
    state = await _state(db, scope)
    card = cs_.activity_card(state, activity_id, names=await _names(db, scope), **await _targets(db, scope, state))
    await db.commit()
    return card


async def _row(db: AsyncSession, scope: Scope, session_id: int) -> tuple[CoachingPlan, CoachingSession]:
    plan = await co.get_plan(db, scope.athlete.id)
    row = await db.get(CoachingSession, session_id) if plan is not None else None
    if plan is None or row is None or row.plan_id != plan.id or row.status == co.CANCELLED:
        raise HTTPException(status_code=404)
    return plan, row


# ── the calendar feed (no session: the token is the key) ────────────────────

# « Dans mon calendrier »: each provider's own « add by URL » web link, the feed's address in it (docs/coaching.md ›
# « Le calendrier synchronisé », where each format comes from). Google reads the webcal:// form in `cid`; Outlook.com's
# « Subscribe from web » page takes it in `url`, with the calendar's `name`.
GOOGLE_SUBSCRIBE = "https://calendar.google.com/calendar/render?cid={webcal}"
OUTLOOK_SUBSCRIBE = "https://outlook.live.com/calendar/0/addfromweb/?url={webcal}&name={name}"


def feed_urls(plan: CoachingPlan) -> dict | None:
    """The feed's addresses: https (to copy), webcal (Apple's Calendar, and what the iPhone app hands to the system),
    and the Google Agenda and Outlook links that add it in one tap."""
    if not plan.feed_token:
        return None
    base = settings.BASE_URL.rstrip("/")
    https = f"{base}/coaching/cal/{plan.feed_token}.ics"
    webcal = "webcal://" + https.split("://", 1)[-1]
    return {"https": https, "webcal": webcal,
            "google": GOOGLE_SUBSCRIBE.format(webcal=quote(webcal, safe="")),
            "outlook": OUTLOOK_SUBSCRIBE.format(webcal=quote(webcal, safe=""), name=quote(ics.NAME, safe=""))}


@router.get("/coaching/cal/{token}.ics", include_in_schema=False)
async def calendar_feed(token: str, request: Request, db: AsyncSession = Depends(get_db)):
    """The plan's sessions as an iCalendar feed (services/coaching_ics). 404 while Coaching is off, for an unknown
    or regenerated token, or for an owner the switch leaves out. Read-only: nothing is matched or regenerated here."""
    from app.services.auth import client_ip, over_quota

    if not features.coaching_enabled():
        raise HTTPException(status_code=404)
    if await over_quota("coaching_feed", ip=client_ip(request)):
        return Response("Trop de requêtes.", status_code=429, headers={"Retry-After": "600"})
    plan = await co.plan_by_feed_token(db, token)
    owner = await db.get(User, plan.user_id) if plan is not None else None
    if plan is None or owner is None or not features.coaching_for(owner):
        raise HTTPException(status_code=404)
    c = await co.clock(db, owner)
    rows = await co.sessions_of(db, plan)
    # the confirmed maximum only, and the critical speed from the best efforts alone: no heavy read on a public
    # address
    reference = owner.max_heart_rate
    critical = await _critical(db, owner, c, streams=False)
    goal = await co.goal_light(db, plan)
    from app.services import coaching_events

    gym = strength.days_of(plan, rows, co.inputs(plan, goal), c.today,
                           await strength.recorded(db, owner.id, c.today, c.zone), co.off_days(plan) | co.pause_days(plan))
    events = await coaching_events.for_feed(db, owner.id, c.today - timedelta(days=ics.PAST_DAYS))
    body = ics.render(rows, c.today, host=urlsplit(settings.BASE_URL).hostname or "paceforge.fr",
                      guidance=lambda row: cv.guidance(row.kind, row.structure, reference, critical, goal,
                                                       owner.ftp_watts)
                      if row.status in (co.PLANNED, co.MISSED) else cv.feel(row.kind, row.structure), zone=c.zone,
                      events=events, base=settings.BASE_URL,
                      strength=[d for d in gym.values() if d.status == strength.PLANNED])
    return Response(body, media_type="text/calendar; charset=utf-8", headers={
        "Content-Disposition": 'inline; filename="paceforge-coaching.ics"',
        "Cache-Control": "private, max-age=300", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"})


# ── the athlete's page, the onboarding ──────────────────────────────────────

WEEKDAYS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
WEEKDAYS_L = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


NEW_RACE = "new"  # the goal's value beside a Route's id and « none »
RACE_FIELDS = ("race_type", "race_name", "race_date", "race_km", "race_climb", "race_h", "race_min")


def _race_fields(values) -> dict:
    """What « Nouvelle course » typed, as the form sends it (kept to fill the form again)."""
    return {k: str(values.get(k) or "").strip()[:80] for k in RACE_FIELDS}


def _intent(value) -> str | None:
    """The intent as the screen sends it; None when it sends none (a screen opened before the profiles)."""
    value = str(value or "").strip()
    return value if value in cp.INTENTS else None


async def _preview(db: AsyncSession, user: User, c: co.Clock, *, goal: str | None, days, long_day, base,
                   fields: dict | None = None, plan: CoachingPlan | None = None, intent: str | None = None,
                   peak=None, sport: str = cp.RUN, weekday=None) -> dict:
    """The onboarding's week, drawn from the answers as they stand (coaching_view.first_week: the generator's own
    sessions, with the intent's rules). Reads only. Answers that cannot make a plan give {"error"}: the screen says
    what is missing where the week would be, a race still being typed without the error's colour (`waiting`)."""
    unfinished = False
    try:
        clean_days, clean_long, clean_base = co.clean_answers(days, long_day, base)
        own = co.fixed_of(plan) if plan is not None else ()  # the weekly sessions stay when the plan is made again
        co.check_fixed(own, clean_days, clean_long)
        if intent in (cp.ENTRETIEN, cp.PROGRESSER):  # no race aimed at
            target = cp.Goal()
        else:
            if intent == cp.COURSE and goal in (None, "", "none"):
                raise co.Invalid("Choisis ta course, ou ajoute-la.")
            if goal == NEW_RACE:
                typed = fields or {}
                unfinished = not all(typed.get(k) for k in ("race_name", "race_date", "race_km"))
                target = co.goal_of(co.new_race(user.id, typed, sport, c.today))  # read, not stored
            else:
                target = await co.first_goal(db, user, int(goal) if goal and goal.isdigit() else None, c.today,
                                             sport)
    except co.Invalid as e:
        picked = co.clean_days(days)
        # days out of range are said by the line under the days (`silent`: not twice)
        return {"error": str(e), "waiting": unfinished, "silent": not 2 <= len(picked) <= 6, "label": "", "aria": str(e), "empty": None,
                "peaks": [], "peak": None, "peak_line": None, "weekdays": [], "weekday": None,
                "cols": [{"wd": w, "bars": []} for w in WEEKDAYS], "legend": [], "first": None,
                "lines": [], "long_day": _int(long_day), "long_days": [(d, WEEKDAYS_L[d]) for d in picked]}
    level = None
    if intent is not None:  # the level the plan would read, from the same history (never asked)
        rows = await co.sessions_of(db, plan) if plan is not None else []
        rows = co.own_rows(plan, rows) if plan is not None and co.plan_sport(plan) == sport else []
        level = cp.read_level(co.history(await co.runs_of(db, user.id, c, sport), rows), c.today, clean_base)
    return {**cv.first_week(clean_days, clean_long, clean_base, target, c.today, intent=intent, level=level,
                            fixed=own, peak=co.clean_peak(peak, clean_base, sport), sport=sport,
                            weekday=co.clean_weekday(weekday, sport)),
            "error": None,
            "silent": False, "long_day": clean_long, "long_days": [(d, WEEKDAYS_L[d]) for d in clean_days]}


async def _onboarding(request: Request, db: AsyncSession, user: User, *, plan: CoachingPlan | None,
                      error: str | None = None, form: dict | None = None, status_code: int = 200,
                      course: int | None = None, scope: Scope | None = None) -> Response:
    """One screen, a plan already proposed: every answer is filled in before the athlete touches anything (the next
    race, else « Progresser, sans course »; the days they usually run and the day of their usual longest run,
    coaching_start; the computed volume), and the week these answers make is drawn. `course`: a race chosen before
    the screen opens (the race page's « Préparer cette course avec Coaching »). `scope`: a follower who changes the
    athlete's plan (owner, 20 Dec 2026): `user` is the athlete, the screen says whose plan it is and posts to
    /coaching/athletes/<id>/plan."""
    c = await co.clock(db, user)
    races = await co.goal_options(db, user.id, c.today, None)  # both sports: the screen shows the sport's own
    if course is not None and not form and course in {r.id for r in races}:
        form = {"goal": str(course), "sport": co.route_sport(next(r for r in races if r.id == course))}
    acts = await co.activities_of(db, user.id, c)
    # the sport: the plan's own; a new plan, a cycling one only for an athlete who rides and does not run
    sport = (form or {}).get("sport") or (co.plan_sport(plan) if plan is not None else cp.BIKE if (
        acts[cp.BIKE] and not acts[cp.RUN]) else cp.RUN)
    runs = acts[sport]
    computed = cp.starting_minutes(co.weekly_minutes(runs, c.today))
    computed_by = {k: cp.starting_minutes(co.weekly_minutes(v, c.today)) for k, v in acts.items()}
    if plan is not None:  # « Refaire le plan »: its own answers
        days, long_day = plan.weekdays, plan.long_day
    else:
        proposed = cst.proposal(runs, c.today)
        days, long_day = proposed.days, proposed.long_day
    aimed = bool(plan and plan.route_id)
    mine = [r for r in races if co.route_sport(r) == sport]
    chosen: dict[str, Any] = {
        "sport": sport,
        "goal": str(plan.route_id) if plan and plan.route_id else "none" if plan or not mine else None,
        # the intent: the plan's own (a plan made before the profiles: « Préparer une course » when it aims at one,
        # else « Progresser »); a new plan: « Préparer une course » when a race is to come, else « Progresser »
        "intent": (plan.intent if plan.intent in cp.INTENTS and (plan.intent != cp.COURSE or aimed) else
                   cp.COURSE if aimed else cp.PROGRESSER) if plan else (cp.COURSE if mine else cp.PROGRESSER),
        "days": list(days), "long_day": long_day,
        # the starting volume is computed again when the plan is made again (the plan's own without a history)
        "base": computed or (plan.base_minutes if plan else None), "race": _race_fields({}),
        "peak": plan.peak_minutes if plan else None, "weekday": plan.weekday_minutes if plan else None}
    if form:
        chosen.update(form)
    if chosen["goal"] in (None, "none") and mine:
        chosen["goal"] = str(mine[0].id)
    if chosen["goal"] in (None, "none") and chosen["intent"] == cp.COURSE:
        chosen["goal"] = NEW_RACE  # « Préparer une course » without one: its fields, open
    if not chosen["base"]:
        chosen["base"] = cp.START_CHOICES[1]  # no history: 2 h a week, until the athlete says otherwise
    base = chosen["base"]
    volumes = sorted({*range(60, 901, 15), base, *(v for v in computed_by.values() if v)})
    pv = await _preview(db, user, c, goal=chosen["goal"], days=chosen["days"], long_day=chosen["long_day"], base=base,
                        fields=chosen["race"], plan=plan, intent=chosen["intent"],
                        peak=chosen["peak"], sport=chosen["sport"], weekday=chosen["weekday"])
    options = [{"id": str(r.id), "name": r.name, "when": d_short(day), "j": rp.j_label(-(day - c.today).days),
                "sport": co.route_sport(r), "kind": r.sport_type, "km": fr_num(r.total_distance_km or 0, 1).removesuffix(",0")}
               for r, day in ((r, rp.race_day(r)) for r in races) if day is not None]
    follower = scope if scope is not None and scope.coach else None
    if follower:  # « Modifier le plan de <Prénom> »: the lines about the athlete, never to them
        name = user.firstname or "Athlète"
        pv, error = cv.first_week_about(pv, name), cv.about_athlete(error, name)
    return templates.TemplateResponse(request, "coaching_onboarding.html", status_code=status_code, context={
        "user": follower.viewer if follower else user, "base": follower.base if follower else "/coaching",
        "athlete_name": (user.firstname or "Athlète") if follower else None, "redo": plan is not None,
        "kept": plan is not None and not follower,
        "error": error, "chosen": chosen, "computed": computed, "pv": pv,
        "computed_word": hm(computed) if computed else None,
        "sports": [(k, cp.SPORT_WORD[k]) for k in cp.SPORTS],
        "computed_by": {k: v for k, v in computed_by.items() if v},
        "races": options, "race_types": {k: pr.SPORTS[k] for k in (pr.TRAIL, pr.ROAD)}, "road_km": pr.ROAD_KM,
        "race_type": pr.TRAIL if await pr.usual_sport(db, user.id) == pr.TRAIL else pr.ROAD,
        "today": c.today.isoformat(), "intents": cv.INTENT_CARDS,
        "race_max": (c.today + timedelta(days=pr.AHEAD_DAYS)).isoformat(),
        "weekdays": list(enumerate(zip(WEEKDAYS, WEEKDAYS_L, strict=True))),
        "volumes": [(m, hm(m)) for m in volumes],
        "choices": [(m, f"{m // 60}\u00a0h" + (" et +" if m == cp.START_CHOICES[-1] else ""))
                    for m in cp.START_CHOICES]})


def _fixed_tool(plan: CoachingPlan, day: int, weekly: dict) -> dict:
    """« Modifier » on a weekly session: its weekday, its duration and its name as the plan keeps them (`day`: the
    weekday it comes back on; the session shown when it was just removed), and the hard days it sits next to."""
    kept = next((f for f in co.fixed_of(plan) if f.day == day), None)
    minutes = kept.minutes if kept is not None else weekly["minutes"]
    name = kept.name if kept is not None else cp.FIXED_NAME
    return {"day": day, "minutes": minutes, "name": "" if name in (cp.FIXED_NAME, cp.FREE_NAME) else name,
            "written": name == cp.FIXED_NAME, "placeholder": cp.FREE_NAME, "name_max": cp.FIXED_NAME_MAX,
            "durations": [(m, hm(m)) for m in range(cp.FIXED_RANGE[0], cp.FIXED_RANGE[1] + 1, cp.STEP)],
            "weekdays": list(enumerate(zip(WEEKDAYS, WEEKDAYS_L, strict=True))),
            "warnings": co.fixed_warnings(co.fixed_of(plan), plan.long_day) if kept is not None else []}


def _paces_set(plan: CoachingPlan, today: date) -> dict | None:
    """The threshold pace corrected for a while (services/plan_pace), as its row says it; None without one."""
    from app.services import plan_pace
    from app.services.viz import d_long

    now = plan_pace.said(plan.fixed, today)
    return {"pace": f"{now[0] // 60}:{now[0] % 60:02d}", "until": d_long(now[1]).split(" ", 1)[1]} if now else None


def _light_set(plan: CoachingPlan, today: date) -> str | None:
    """The Monday of the next lighter week, when its rhythm was chosen."""
    from app.services.viz import d_long

    day = co.next_light_week(plan, today)
    return d_long(day).split(" ", 1)[1] if day else None


async def _tools(db: AsyncSession, scope: Scope, plan: CoachingPlan, code: str | None = None,
                 runs: list | None = None, state: co.State | None = None) -> dict:
    # the form option: offered only with the health consent and an index in Santé (a switch, nothing else)
    c = await co.clock(db, scope.athlete)
    offer = await co.form_offer(db, plan, scope.athlete, c)
    from app.services import plan_ai

    # the plan adjusted by an AI (services/plan_ai): its line in the options, only while the feature exists for this athlete
    ai = await plan_ai.offer(db, scope.athlete)
    # « Partager mon plan »: each person who follows it, with the athlete's switch « Montrer aussi mon cardio et ma
    # récupération à <Prénom> » (offered only while the athlete's health consent holds)
    consent = health_consent.given(scope.athlete)
    coaches = [{"id": u.id, "name": u.firstname or "Quelqu’un", "first": u.firstname or None,
                "health": co.health_shared(link, scope.athlete), "edit": bool(link.can_edit)}
               for u, link in await co.followers_of(db, scope.athlete.id)]
    return {"feed": feed_urls(plan), "coaches": coaches, "health_consent": consent, "code": code,
            "form": offer, "agenda": await _agenda(db, plan, c),
            "paces": _paces_set(plan, c.today), "ai": ai,
            "light": _light_set(plan, c.today),
            "availability": coaching_method.availability(state) if state else None,
            # « Mes séances sur ma montre » (services/watch_targets): its state and the way to its switch in Réglages,
            # only while it exists for this athlete (a Garmin link, the feature on); never a follower's
            "watch": None if scope.coach else await watch_targets.block(db, scope.athlete)}


# ?outil=…: the row of « Modifier mon plan » a form comes back to (or the app's agenda sign-in, or a notification),
# open; where each row is
TOOL_ROWS = {"agenda": "agenda", "calendrier": "feed", "partage": "share"}
TOOL_ANCHORS = {"dispos": "dispos", "agenda": "agenda", "forme": "coach-form", "fixe": "entrainement",
                "calendrier": "calendrier", "partage": "partage", "montre": "coros-seances", "ia": "plan-ia",
                "options": "entrainement"}


def tool_url(outil: str, **query: str) -> str:
    """« Modifier mon plan » on one of its rows: where its forms come back. The path stays /coaching: an installed
    iPhone app hands its calendar to that page only (mobile/src/phone-calendar.ts)."""
    return f"/coaching?{urlencode({'refaire': 1, 'outil': outil, **query})}#{TOOL_ANCHORS[outil]}"


async def _plan_page(request: Request, db: AsyncSession, user: User, **flags) -> Response:
    """« Modifier mon plan »: every setting of the athlete's own plan, one row each, and how it is written. `flags`: the
    row to open, a message on one of them. A form refused is answered 200: the app's shell replaces a 4xx document."""
    from app.services import plan_ai

    plan = await co.get_plan(db, user.id)
    if plan is None:
        raise HTTPException(status_code=404)
    state = await co.sync(db, plan, user, watch=False)  # reading the page sends nothing to a watch
    await db.commit()
    ai, head = await plan_ai.offer(db, user), cv.header(state)
    shared = any(co.health_shared(link, user) for _, link in await co.followers_of(db, user.id))
    return templates.TemplateResponse(request, "coaching_plan.html", context={
        "user": user, "goal": " · ".join(w for w in (head["lead"], head["race"]) if w), "plan_ai": ai,
        "tools": await _tools(db, Scope(user, user, False), state.plan, runs=state.runs, state=state),
        "coros_watch": await coros_watch.offer(db, user),
        "how": coaching_method.method(state, ai=ai is not None, shared=shared), **flags})


def _read_word(row, c: co.Clock) -> str:
    """How a calendar's last reading went, in a few words (never anything the calendar's server said)."""
    if row.status is None:
        return ag.PENDING
    if row.status != ag.OK:
        return ag.STATUS.get(row.status, ag.STATUS["network"])
    at = (row.fetched_at if row.fetched_at.tzinfo else row.fetched_at.replace(tzinfo=timezone.utc)).astimezone(c.zone)
    day = "aujourd’hui" if at.date() == c.today else d_short(at.date())
    return f"Lu {day} à {cv.clock_time(at.hour * 60 + at.minute)}"


async def _agenda(db: AsyncSession, plan: CoachingPlan, c: co.Clock) -> dict:
    """« Mon agenda »: the connected sources, then the addresses pasted before (masked), with how their last reading
    went; the buttons of the services configured and not connected yet; the iPhone's calendar (its button shown by
    an app that reads it); the moments chosen."""
    calendars = sorted(await ag.calendars_of(db, plan.user_id), key=lambda row: row.provider == ag.ICAL)
    chosen = ag.moments_of(plan)
    connected = {row.provider for row in calendars}
    iphone = next((row for row in calendars if row.provider == ag.IPHONE), None)
    phone = {"id": iphone.id if iphone else None, "refused": bool(iphone and iphone.status == "phone"),
             "stale": bool(iphone and ag.phone_stale(iphone, c.now))}
    return {"calendars": [{"id": row.id, "masked": ag.label(row), "word": _read_word(row, c),
                           "ok": row.status in (None, ag.OK), "account": row.provider != ag.ICAL,
                           "phone": row.provider == ag.IPHONE, "settings": row.status == "phone",
                           "reconnect": row.provider if row.status == "reauth" and accounts.ready(row.provider)
                           else None} for row in calendars],
            "connect": [{"key": p, "name": accounts.NAMES[p]} for p in accounts.active() if p not in connected],
            "accounts": bool(accounts.active()),
            # the iPhone's calendar, read by the app (EventKit): its button in an app that says it can, its state for
            # the app's silent reading as the page loads (coaching-agenda.js)
            "phone": phone,
            "moments": [(m, cs.MOMENT_WORDS[m], m in chosen) for m in cs.MOMENTS]}


def _queue_agenda(user_id: int) -> None:
    """The athlete's calendars read by a worker — never in this request (a user-typed address is fetched there,
    under services/safe_fetch's rules). A broker that is down: the 3-hourly round reads them."""
    from app.tasks.coaching import coaching_agenda

    try:
        coaching_agenda.apply_async(args=[user_id], retry=False)
    except Exception:
        logger.exception("Coaching: calendars not queued for user %d", user_id)


async def _page(request: Request, db: AsyncSession, scope: Scope, d: str | None, w: str | None, v: str | None,
                m: str | None = None, vue: str | None = None):
    """The calendar; the plan's settings are on « Modifier mon plan » (_plan_page)."""
    state = await _state(db, scope)
    await db.commit()
    p = await _view(db, scope, state, d=_day(d), w=_day(w), m=_month(m), vue=_vue(vue))
    p["add_open"] = request.query_params.get("ajout") == "1"  # Coaching's « + » › « Une séance »
    # the plans this person follows, one touch away at the top of Coaching (owner, 8 Dec 2026: « Pourquoi je vois pas
    # son plan ? » — the list was only behind Options › « Suivre un plan »); nothing for who follows nobody
    followed = [{"id": u.id, "name": u.firstname or "Athlète"} for u in await co.athletes_of(db, scope.viewer.id)]
    return templates.TemplateResponse(request, "coaching.html", context={
        "user": scope.viewer, "scope": scope, "p": p, "followed": followed,
        "own_plan": not scope.coach or await co.get_plan(db, scope.viewer.id) is not None,
        "athlete_name": scope.athlete.firstname or "Athlète", "error": None,
        "coros": await _coros(db, scope, state, p),
        "events": None if scope.coach else await _events(db, scope.viewer, state.clock.today)})


async def _events(db: AsyncSession, user: User, today: date) -> dict:
    """The card above the calendar (Coaching › Événements): the invitations not answered yet."""
    from app.services import events as ev

    return {"pending": await ev.pending(db, user.id, today)}


class PushIn(BaseModel):
    token: str
    platform: str
    morning: bool = False  # the app takes « Séance du jour » by push (services/push_matin); an older build: False
    ring: bool = False  # the app holds the coach's ringtone (services/coach_call); an older build: False


@router.post("/coaching/push", include_in_schema=False)
async def coaching_push(body: PushIn, user: User = Depends(coaching_user), db: AsyncSession = Depends(get_db)):
    """The app's push token for this account (services/push_ressenti): « C'était comment ? » as soon as a run is
    detected. Sent by the app's page script (static/js/app.js), which keeps it in the `pf_push` cookie so that a
    sign-out on that phone forgets it."""
    from app.services import push_ressenti

    if not push_ressenti.valid(body.token) or body.platform not in push_ressenti.PLATFORMS:
        raise HTTPException(422)
    await push_ressenti.register(db, user.id, body.token, body.platform, morning=body.morning, ring=body.ring)
    await db.commit()
    return {"ok": True}


@router.get("/coaching/rappels", include_in_schema=False)
async def coaching_reminders(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> Response:
    """The week's sessions for the iPhone's local reminders (services/coaching_today.reminders): read by the app's
    page script (static/js/app.js) and handed to the native app, which schedules them on the phone. No plan: []."""
    from fastapi.responses import JSONResponse

    from app.services import coaching_today

    today = (await co.clock(db, user)).today
    items = await coaching_today.reminders(db, user.id, today) if features.coaching_for(user) else []
    # the Home and Lock Screen widget (mobile/targets/widget): Santé's three rings, as the page draws them, and the
    # day's session line; the rings only with the consent to health data (they stay on the phone, in the app's group)
    line = await coaching_today.today_session(db, user.id, today) if features.coaching_for(user) else None
    dials = []
    if health_consent.given(user):
        try:
            from app.routers.sante import cached_health_page

            page = await cached_health_page(db, user)
            dials = [{"key": d["key"], "label": d["label"] or "", "value": d["value"], "unit": d.get("unit") or "",
                      "sub": d.get("sub") or "", "tone": d.get("tone") or "accent",
                      "fill": round(d["dash"] / d["c"], 3) if d.get("c") else 0,
                      "over": round(d["over"] / d["c"], 3) if d.get("c") else 0}
                     for d in (page or {}).get("dials") or []][:3]
        except Exception:
            logger.exception("The widget's rings failed for user %d", user.id)
    widget = {"day": today.isoformat(), "dials": dials,
              "today": line.text if line else "", "done": bool(line and line.done)}
    # Réglages › Notifications, for a phone that schedules them itself (no push): a kind turned off reads as already
    # done or already felt, which every installed app understands; the hour, the apps that know it
    at = notifications.morning_at(user)
    items = [{**s, "done": s["done"] or at is None,
              "felt": s["felt"] or not notifications.wants(user, notifications.FEEL)} for s in items]
    return JSONResponse({"v": 1, "sessions": items, "at": at.strftime("%H:%M") if at else None, "widget": widget}, headers={"Cache-Control": "no-store"})


@router.get("/coaching/appel", response_class=HTMLResponse, include_in_schema=False)
async def coaching_call(request: Request, user: User = Depends(coaching_user), db: AsyncSession = Depends(get_db)):
    """The coach's call, as Coaching's page lays it over itself (static/js/coach-call.js; services/coach_call): the
    session of the day still to do, the coach's first words and the answers. No plan: nothing to say (204)."""
    from app.services import coach_call, plan_chat

    call = await coach_call.of(db, user)
    if call is None:
        return Response(status_code=204)
    return templates.TemplateResponse(request, "partials/coach_call.html", context={
        "call": call, "chat": plan_chat.floats(user)}, headers={"Cache-Control": "no-store"})


@router.post("/coaching/appel/voix", include_in_schema=False)
async def coaching_call_voice(user: User = Depends(coaching_user), db: AsyncSession = Depends(get_db)):
    """The spoken call begins (services/coach_call.voice_start): the agent and what it is told of the day. 404 for an
    account the coach does not talk with, 429 once the day's calls are spent: the page then plays the recorded call."""
    from datetime import UTC, datetime

    from app.services import coach_call

    if not coach_call.voice_for(user):
        raise HTTPException(404)
    call = await coach_call.of(db, user)
    start = coach_call.voice_start(user, call, datetime.now(UTC)) if call is not None else None
    if start is None:
        raise HTTPException(429)
    return JSONResponse(start, headers={"Cache-Control": "no-store"})


# former options: how the plan is written (on « Modifier mon plan »), following someone else's
MOVED_TOOLS = {"methode": "/coaching?refaire=1#methode", "suivre": "/coaching/athletes"}


@router.get("/coaching", response_class=HTMLResponse)
async def coaching_page(request: Request, d: str | None = None, w: str | None = None, v: str | None = None,
                        jour: str | None = None, m: str | None = None, vue: str | None = None,
                        refaire: str | None = None, objectif: str | None = None, course: str | None = None, outil: str | None = None,
                        connexion: str | None = None, resultat: str | None = None, ouvrir: str | None = None,
                        scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """The athlete's calendar. `jour=YYYY-MM-DD` opens that day (its week and its month; `#ressenti` lands on its
    ressenti: the address a notification after a run opens — `d` is the same, kept for the addresses of before);
    `w` a week, `m=YYYY-MM` a month, `vue=semaine|mois` the view (else the screen's own, or the one the athlete
    `w` a week, `m=YYYY-MM` a month, `vue=semaine|mois` the view (else the screen's own, or the one the athlete
    chose on this device). `ouvrir`: the page a tapped notification is about (services/push_ressenti.link)."""
    if ouvrir is not None:
        from app.services import push_ressenti

        return RedirectResponse(push_ressenti.opened(ouvrir) or "/coaching", status_code=303)
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None and refaire != "1":  # no plan of their own: straight to the first plan they follow
        first = await _first_followed(db, scope.viewer.id)
        if first is not None:
            return RedirectResponse(f"/coaching/athletes/{first}", status_code=303)
    if plan is None or (refaire == "1" and (objectif == "1" or course is not None)):
        return await _onboarding(request, db, scope.viewer, plan=plan, course=_int(course))
    if refaire == "1":  # « Modifier mon plan »; back from a Google Agenda or Outlook sign-in, its outcome in one line
        said = accounts.result_line(connexion, resultat) if outil == "agenda" else None
        return await _plan_page(
            request, db, scope.viewer, open_row=TOOL_ROWS.get(outil or ""),
            agenda_error=said[0] if said and not said[1] else None,
            agenda_note=said[0] if said and said[1] else None,
            dispos_ok=request.session.pop("dispos_ok", None), plan_ai_ok=request.session.pop("plan_ai_ok", None))
    # an address of the former « Options du plan »
    if outil in MOVED_TOOLS:
        return RedirectResponse(MOVED_TOOLS[outil], status_code=303)
    if outil in TOOL_ANCHORS:
        query = {"connexion": connexion, "resultat": resultat} if outil == "agenda" and connexion and resultat else {}
        return RedirectResponse(tool_url(outil, **query), status_code=303)
    return await _page(request, db, scope, jour or d, w, v, m=m, vue=vue)


@router.get("/coaching/apercu", response_class=HTMLResponse)
async def coaching_preview(request: Request, scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """The onboarding's week, drawn again as a chip changes (htmx): the sessions the generator would make from the
    answers as they stand. Reads only — no plan, no session, nothing is written; always answered 200 (answers that
    cannot make a plan say so in the drawing's place)."""
    return await _preview_part(request, db, scope)


def _kept(answers, plan: CoachingPlan | None, scope: Scope) -> tuple | None:
    """« Objectif et volume » does not ask the availability (« Mes disponibilités » does, its one place): the
    plan's own days, long-run day and weekday limit; None when the screen asks them (a new plan, a follower's)."""
    if plan is None or scope.coach or answers.get("kept") != "1":
        return None
    return list(plan.weekdays), plan.long_day, plan.weekday_minutes


async def _preview_part(request: Request, db: AsyncSession, scope: Scope) -> Response:
    if not _htmx(request):  # an address someone opened by itself: the screen
        return RedirectResponse(scope.base, status_code=303)
    q = request.query_params
    user = scope.athlete
    plan = await co.get_plan(db, user.id)
    kept = _kept(q, plan, scope)
    days, long_day, weekday = kept or (q.getlist("days"), q.get("long_day"), q.get("weekday"))
    pv = await _preview(db, user, await co.clock(db, user), goal=q.get("goal"), days=days, long_day=long_day,
                        base=q.get("base"), fields=_race_fields(q), plan=plan, intent=_intent(q.get("intent")),
                        peak=q.get("peak"), sport=co.clean_sport(q.get("sport")), weekday=weekday)
    if scope.coach:  # « Modifier le plan de <Prénom> »: the week drawn again, said about the athlete
        pv = cv.first_week_about(pv, user.firstname or "Athlète")
    return templates.TemplateResponse(request, "partials/coaching_preview.html", context={"pv": pv, "part": "swap",
                                                                                       "kept": kept is not None})


@router.post("/coaching/plan")
async def coaching_save_plan(request: Request, scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """The onboarding's answers: the plan is made (or made again), its sessions generated."""
    return await _save_plan(request, db, scope)


async def _save_plan(request: Request, db: AsyncSession, scope: Scope) -> Response:
    """The athlete's answers, or those of a follower the athlete lets change the plan (editor_scope): the plan is
    the athlete's, made again from today; their sessions done stay."""
    form = await request.form()
    goal, days = str(form.get("goal") or "none"), form.getlist("days")
    user = scope.athlete
    follower = scope if scope.coach else None
    from app.routers.simulator_shared import _room_for_a_route
    from app.services.gpx import GpxError

    c = await co.clock(db, user)
    fields = _race_fields(form)
    intent = _intent(form.get("intent"))
    kept = _kept(form, await co.get_plan(db, user.id), scope)
    long_day, weekday = form.get("long_day"), form.get("weekday")
    if kept:
        days, long_day, weekday = kept
    # « Course à pied » / « Vélo » (docs/coaching.md › « Le vélo »); a screen opened before it sends none: as it was
    sport = co.clean_sport(form.get("sport")) if "sport" in form else co.KEEP
    try:
        if "intent" in form and intent is None:
            raise co.Invalid("Choisis ce que tu veux : garder la forme, progresser ou préparer une course.")
        aims = intent in (None, cp.COURSE)  # « Garder la forme » and « Progresser » aim at no race
        race = None
        if aims and goal == NEW_RACE:
            plan = await co.get_plan(db, user.id)
            aimed = str(sport) if sport is not co.KEEP else co.plan_sport(plan) if plan is not None else cp.RUN
            race = co.new_race(user.id, fields, aimed, c.today)
            try:
                await _room_for_a_route(db, user)
            except GpxError as e:
                raise co.Invalid(str(e)) from e
        route_id = int(goal) if aims and goal.isdigit() else None
        co.clean_intent(intent, race is not None or route_id is not None)
        plan = await co.save_plan(db, user, c, route_id=route_id, days=days, intent=intent,
                                  long_day=long_day, base=form.get("base"), race=race,
                                  # no longer asked here (« Mon agenda » asks it); a screen opened before still sends it
                                  moments=form.getlist("moments") if "moments_asked" in form else None,
                                  # « Semaines de pic »: a screen opened before it does not send it (left as it was)
                                  peak=form.get("peak") if "peak" in form else co.KEEP, sport=sport,
                                  weekday=weekday if "weekday" in form else co.KEEP)
    except co.Invalid as e:  # nothing was written: the answers are checked first. Answered 200: the app's shell
        # replaces any document answered 4xx by « Écran indisponible », hiding the message the form shows
        return await _onboarding(request, db, user, plan=await co.get_plan(db, user.id), error=str(e), status_code=200,
                                 form={"goal": goal, "days": list(co.clean_days(days)), "race": fields,
                                       "intent": intent or (cp.PROGRESSER if goal in ("", "none") else cp.COURSE),
                                       "long_day": _int(long_day), "base": _int(form.get("base")),
                                       "peak": _int(form.get("peak")), "weekday": _int(weekday),
                                       "sport": co.clean_sport(form.get("sport"))}, scope=follower)
    await co.sync(db, plan, user)
    if follower:
        await notifications.plan_changed(db, user, scope.viewer, c.now)
    await db.commit()
    if follower:
        logger.info("Coaching: plan of user %d saved by follower %d", user.id, scope.viewer.id)
    else:
        logger.info("Coaching: plan saved for user %d", user.id)
    return RedirectResponse(scope.base, status_code=303)


@router.post("/coaching/dispos")
async def coaching_availability(request: Request, scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """« Mes disponibilités »: the days, the long run's day, the time a weekday leaves; the sessions to come
    follow at once, the goal and the volume stay."""
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    form = await request.form()
    try:
        await co.set_availability(db, plan, await co.clock(db, scope.athlete), form.getlist("days"),
                                  form.get("long_day"), form.get("weekday") if "weekday" in form else co.KEEP)
    except co.Invalid as e:  # nothing written
        return await _plan_page(request, db, scope.athlete, dispos_error=str(e))
    await co.sync(db, plan, scope.athlete)
    await db.commit()
    request.session["dispos_ok"] = "Enregistré. Tes séances à venir suivent."
    logger.info("Coaching: availability saved for user %d", scope.athlete.id)
    return RedirectResponse(tool_url("dispos"), status_code=303)


@router.post("/coaching/allures/auto")
async def coaching_paces_auto(scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """« Annuler » on the corrected threshold pace: the sessions' paces are PaceForge's own again."""
    from app.services import plan_pace

    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    plan_pace.put(plan, None)
    await db.commit()
    watch_targets.queue(scope.athlete.id)  # the same sessions, other targets
    return RedirectResponse(tool_url("options"), status_code=303)


@router.post("/coaching/semaines-legeres/auto")
async def coaching_light_auto(scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """« Annuler » on the lighter weeks chosen: every fourth week from the plan's start again."""
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    co.set_light_week(plan, None)
    await co.sync(db, plan, scope.athlete)
    await db.commit()
    return RedirectResponse(tool_url("options"), status_code=303)


@router.post("/coaching/stop")
async def coaching_stop(scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """« Arrêter le coaching » (the page confirms first): the plan, its sessions and its sharing are deleted."""
    await co.delete_plan(db, scope.athlete.id)
    await db.commit()
    from app.services import watch_targets

    watch_targets.queue(scope.athlete.id)  # the sessions sent to a watch go too
    logger.info("Coaching: plan deleted for user %d", scope.athlete.id)
    return RedirectResponse("/coaching", status_code=303)


@router.post("/coaching/form")
async def coaching_form(request: Request, value: str = Form(default=""), scope: Scope = Depends(own_scope),
                        db: AsyncSession = Depends(get_db)):
    """« Adapter mes séances à ma forme »: the athlete's explicit switch, off by default. On: recorded with its
    moment; off: what the form had kept is cleared and the plan is its own again. The page is read again (today's
    session may change at once)."""
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    try:
        await co.set_form(db, plan, scope.athlete, value == "on", await co.clock(db, scope.athlete))
    except co.Invalid:
        pass  # no longer offered (the consent withdrawn meanwhile): the page says so by not showing it
    await co.sync(db, plan, scope.athlete)
    await db.commit()
    logger.info("Coaching: form option %s for user %d", "on" if plan.form_on_at else "off", scope.athlete.id)
    if (value == "on") != (plan.form_on_at is not None):  # not offered any more: the page says so
        return RedirectResponse(tool_url("forme"), status_code=303)
    return saved(request, tool_url("forme"))


# ── the plan adjusted by an AI (services/plan_ai, docs/coaching.md › « L’ajustement par une IA ») ──────────
# The athlete's own: never a follower's route (they never see a reason nor the undo). 404 while the feature is off or
# not offered to the account.

@router.post("/coaching/ajustements/{adjustment_id}/annuler", response_class=HTMLResponse)
async def coaching_adjustment_undo(adjustment_id: int, request: Request, scope: Scope = Depends(own_scope),
                                   db: AsyncSession = Depends(get_db)):
    """« Annuler cet ajustement »: the session as it was before the AI changed it (the rules write it again from
    then on). With htmx, the adjustments' card swapped in place (partials/coaching_adjustments.html, of the day it
    was showing, `jour`, else of the plan); without, back to the page."""
    from app.services import plan_ai

    if not features.plan_ai_for(scope.athlete):
        raise HTTPException(status_code=404)
    form = await request.form()
    day = _day(str(form.get("jour") or ""))
    note = error = None
    try:
        await plan_ai.undo(db, scope.athlete, adjustment_id)
        note = plan_ai.UNDONE
        plan = await co.get_plan(db, scope.athlete.id)
        if plan is not None:
            await co.sync(db, plan, scope.athlete)
    except co.Invalid as e:
        error = str(e)
    await db.commit()
    if error is None:
        logger.info("Plan AI: adjustment %d undone by user %d", adjustment_id, scope.athlete.id)
    if form.get("calendrier") and _htmx(request):
        # from the calendar's day: the whole part again, so that « Prévu » shows the session as it is back
        return await _after(request, db, scope, d=day, note=note, error=error)
    if not _htmx(request):
        return RedirectResponse(scope.base + (f"?jour={day.isoformat()}#jour" if day else ""), status_code=303)
    items = await plan_ai.adjustments(db, scope.athlete, day=day)
    return templates.TemplateResponse(request, "partials/coaching_adjustments.html", context={
        "adjustments": items, "adjust_day": day.isoformat() if day else None, "adjust_note": note,
        "adjust_error": error})


# ── a run the plan read by itself (docs/coaching.md › « Une sortie qui n’est pas la séance prévue ») ──
# The athlete's own: never a follower's route. Nothing here is required: the plan was updated on reading; these are
# the notice's quiet taps (services/coaching_runs), then the plan is read again and the part swapped in place.

RUN_ACTIONS = ("corriger", "pas-chaque-semaine", "pas-celle", "seance", "fermer")


@router.post("/coaching/runs/{run_id}/{action}", response_class=HTMLResponse)
async def coaching_run(run_id: int, action: str, request: Request, scope: Scope = Depends(own_scope),
                       db: AsyncSession = Depends(get_db)):
    """« C’était une sortie tranquille » / « C’était une séance intense » (`corriger`), « Pas tous les mercredis »
    (`pas-chaque-semaine`: the weekly session the plan set by itself taken back for good), « Ce n’est pas cette
    séance » (`pas-celle`), « C’est ma séance de … » (`seance`: the session's id), « Fermer ». `corriger` and
    `pas-celle` have no button since 23 Dec 2026 (owner); a page still open from before gets its answer."""
    if action not in RUN_ACTIONS:
        raise HTTPException(status_code=404)
    value = str((await request.form()).get("value") or "")
    state = await _state(db, scope)
    error = None
    try:
        if action == "corriger":
            await cr.correct(db, state, scope.athlete, run_id)
        elif action == "pas-chaque-semaine":
            await cr.not_weekly(db, state, scope.athlete, run_id)
        elif action == "pas-celle":
            await cr.not_this(db, state, run_id)
        elif action == "seance":
            session_id = _int(value)
            if session_id is None:
                raise co.Invalid("Cette séance ne se déplace pas.")
            await cr.attach(db, state, run_id, session_id)
        else:
            cr.close(state, run_id)
    except co.Invalid as e:
        error = str(e)
    if not error:
        logger.info("Coaching: run %s %s for user %d", action, value or "-", scope.athlete.id)
    return await _after(request, db, scope, d=None, v=None, error=error)


# ── « Mon agenda »: the athlete's sources (an address pasted before is never fetched in a request: app.tasks.coaching);
# since 24 Nov 2026 no address can be added (owner: « on ne va pas rentrer d'URL à la main ») ──

AGENDA = tool_url("agenda")


async def _agenda_plan(db: AsyncSession, scope: Scope) -> CoachingPlan:
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    return plan


PHONE_BODY_MAX = 128 * 1024  # bytes: PHONE_MAX intervals of two epoch seconds fit in about half


@router.post("/coaching/agenda/iphone")
async def coaching_agenda_iphone(request: Request, scope: Scope = Depends(own_scope),
                                 db: AsyncSession = Depends(get_db)):
    """The iPhone's calendar, read by the app on the phone (EventKit) and sent from the page it shows, in the
    WebView's own session (same origin: middleware.security): {"intervals": [{"start": s, "end": s}…]} in UTC epoch
    seconds — busy intervals and nothing else —, or {"refused": true} when the phone refuses access. Checked
    (ag.phone_intervals: numbers only, bounded, within the horizon), kept as the « iphone » source, the times found
    again at once. JSON in, JSON out; a refusal is a code, never a message."""
    import json

    from fastapi.responses import JSONResponse

    from app.services.auth import over_quota

    def answer(body: dict, status: int = 200) -> JSONResponse:
        return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})

    plan = await _agenda_plan(db, scope)
    raw = await request.body()
    if len(raw) > PHONE_BODY_MAX:
        return answer({"error": "too_big"}, 413)
    try:
        body = json.loads(raw or b"null")
    except ValueError:
        return answer({"error": "shape"}, 422)
    if not isinstance(body, dict) or not (set(body) == {"intervals"} or body == {"refused": True}):
        return answer({"error": "shape"}, 422)
    if await over_quota("coaching_agenda_phone", user=scope.athlete.id):
        return answer({"error": "rate"}, 429)
    c = await co.clock(db, scope.athlete)
    if body.get("refused") is True:
        await ag.phone_refused(db, scope.athlete.id, c.now)
        await co.sync(db, plan, scope.athlete)
        await db.commit()
        logger.info("Coaching: iPhone calendar refused for user %d", scope.athlete.id)
        return answer({"ok": True, "state": "refused"})
    try:
        busy = ag.phone_intervals(body["intervals"], c.zone, c.now,
                                  own=ag.own_slots(await co.sessions_of(db, plan), c.zone))
    except ag.Invalid as e:
        return answer({"error": str(e)}, 422)
    await ag.receive_phone(db, scope.athlete.id, busy, c.now)
    await co.sync(db, plan, scope.athlete)
    await db.commit()
    logger.info("Coaching: iPhone calendar read for user %d (%d intervals)", scope.athlete.id, len(busy))
    return answer({"ok": True, "state": "read"})


@router.post("/coaching/agenda/moments")
async def coaching_agenda_moments(request: Request, scope: Scope = Depends(own_scope),
                                  db: AsyncSession = Depends(get_db)):
    """When the athlete can run (Matin, Midi, Soir; none ticked: all three): the times follow at once."""
    plan = await _agenda_plan(db, scope)
    ag.set_moments(plan, (await request.form()).getlist("moments"))
    await co.sync(db, plan, scope.athlete)
    await db.commit()
    return saved(request, AGENDA)


@router.post("/coaching/agenda/{calendar_id}/remove")
async def coaching_agenda_remove(calendar_id: int, scope: Scope = Depends(own_scope),
                                 db: AsyncSession = Depends(get_db)):
    """A source removed (an address, a connected account, the iPhone's calendar), with the busy time read from it, at
    once; the times are found again without it."""
    plan = await _agenda_plan(db, scope)
    if not await ag.remove_calendar(db, scope.athlete.id, calendar_id):
        raise HTTPException(status_code=404)
    await co.sync(db, plan, scope.athlete)
    await db.commit()
    logger.info("Coaching: calendar address removed for user %d", scope.athlete.id)
    return RedirectResponse(AGENDA, status_code=303)


# ── « Mon agenda »: Google Agenda and Outlook connected by OAuth (services/coaching_accounts) ──
# Every route answers 404 while its connector is not configured. The state and the PKCE verifier ride, sealed, in the
# signed session cookie for 10 minutes; the callback is refused in another browser or with another state.

AGENDA_PENDING = "coaching_agenda_oauth"


def _account(provider: str) -> None:
    if provider not in accounts.PROVIDERS or not accounts.ready(provider):
        raise HTTPException(status_code=404)


@router.get("/coaching/agenda/{provider}/connect")
async def coaching_agenda_connect(provider: str, request: Request, app: str | None = None,
                                  scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """« Connecter Google Agenda », « Connecter Outlook »: to the provider's consent page (the narrow scope, PKCE,
    a state). `app=1`: started in the app's sign-in sheet, which the callback closes."""
    from app.connectors import base

    _account(provider)
    await _agenda_plan(db, scope)
    verifier, challenge = base.pkce_pair()
    state = base.new_state()
    await problems.began(db, scope.athlete.id, provider, problems.PROVIDER, request.headers.get("user-agent"))
    request.session[AGENDA_PENDING] = {"provider": provider, "state": base.seal(state),
                                       "verifier": base.seal(verifier), "app": app == "1"}
    return RedirectResponse(accounts.authorize_url(provider, state, challenge), status_code=302)


# what the owner reads of an agenda's connection that failed (services/problems)
AGENDA_SAID = {"expire": "Retour sans demande en cours : expirée, ou ouverte dans un autre navigateur",
               "refus": "Le service a refusé la connexion", "organisation": "Compte d’une organisation qui l’interdit",
               "panne": "Le service ne répond pas, ou pas comme prévu"}


@router.get("/coaching/agenda/{provider}/callback")
async def coaching_agenda_callback(provider: str, request: Request, code: str | None = None,
                                   state: str | None = None, error: str | None = None,
                                   error_description: str | None = None, scope: Scope = Depends(own_scope),
                                   db: AsyncSession = Depends(get_db)):
    """The provider's answer: the state checked, the code exchanged with the PKCE verifier, the tokens kept
    encrypted, the busy time read by a worker; back on « Mon agenda » (or the app) with the outcome in one line.
    Nothing of the code, the tokens or the provider's own words is logged."""
    import httpx

    from app.connectors import base

    _account(provider)
    pending = request.session.pop(AGENDA_PENDING, None)
    pending = pending if isinstance(pending, dict) else {}
    app = pending.get("app") is True
    name = accounts.NAMES[provider]

    async def back(result: str) -> RedirectResponse:
        if result in ("ok", "annule"):
            await problems.finished(db, scope.athlete.id, provider, connected=result == "ok")
        else:
            await problems.failed(db, scope.athlete.id, provider, AGENDA_SAID.get(result, "Connexion ratée"),
                                  request.headers.get("user-agent"))
        return RedirectResponse(accounts.back_to(provider, result, app), status_code=303)

    if pending.get("provider") != provider or not base.state_matches(state, base.unseal(pending.get("state"))):
        return await back("expire")
    verifier = base.unseal(pending.get("verifier"))
    if not verifier:
        return await back("expire")
    if error:
        logger.info("Coaching: %s refused the agenda connection of user %d (%s)", name, scope.athlete.id,
                    str(error)[:40])
        return await back(accounts.refusal(str(error), error_description))
    if not code:
        return await back("refus")
    await _agenda_plan(db, scope)
    try:
        async with base.http_client(timeout=accounts.TIMEOUT_S) as client:
            tokens = await accounts.exchange(client, provider, code, verifier)
    except base.TokenError as e:
        logger.warning("Coaching: %s code exchange failed for user %d (%s)", name, scope.athlete.id, e.code)
        return await back("refus")
    except (httpx.HTTPError, ValueError, KeyError) as e:
        logger.warning("Coaching: %s code exchange failed for user %d (%s)", name, scope.athlete.id,
                       type(e).__name__)
        return await back("panne")
    await ag.connect_account(db, scope.athlete.id, provider, tokens)
    await db.commit()  # the worker reads the tokens from its own session
    _queue_agenda(scope.athlete.id)
    logger.info("Coaching: %s connected to the agenda of user %d", name, scope.athlete.id)
    return await back("ok")


@router.post("/coaching/agenda/{provider}/app")
async def coaching_agenda_app(provider: str, scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """The app's button: the link of its sign-in sheet (Google refuses a WebView), signed in by a one-time ticket in
    the link's fragment (app.routers.mobile). The app opens it in the system's sheet."""
    from fastapi.responses import JSONResponse

    from app.routers import mobile

    _account(provider)
    await _agenda_plan(db, scope)
    link = f"{settings.BASE_URL.rstrip('/')}/mobile/oauth/agenda/{provider}#{mobile.agenda_ticket(scope.athlete, provider)}"
    return JSONResponse({"link": link}, headers={"Cache-Control": "no-store"})


SHARE = tool_url("partage")


@router.post("/coaching/share", response_class=HTMLResponse)
async def coaching_share(request: Request, scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """« Partager mon plan »: a code shown once, good for 7 days and one person."""
    state = await _state(db, scope)
    form = await request.form()
    # « Modifier le plan » (a coach) or « Voir seulement » (a relative): what the person who types the code may do
    edit = form.get("droits") != "voir"
    code = await co.new_invite(db, scope.athlete.id, state.clock.now, can_edit=edit)
    await db.commit()
    # shown once, on « Partager mon plan »: this answer only, never kept anywhere
    return await _plan_page(request, db, scope.athlete, open_row="share",
                                 share_code={"code": code, "edit": edit})


@router.post("/coaching/coaches/{coach_id}/revoke", response_class=HTMLResponse)
async def coaching_revoke(coach_id: int, request: Request, scope: Scope = Depends(own_scope),
                          db: AsyncSession = Depends(get_db)):
    """The athlete ends a coach's access: at once."""
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    await co.unlink(db, scope.athlete.id, coach_id)
    await db.commit()
    return RedirectResponse(SHARE, status_code=303)


@router.post("/coaching/coaches/{coach_id}/sante", response_class=HTMLResponse)
async def coaching_share_health(coach_id: int, request: Request, value: str = Form(default=""),
                                scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """« Montrer aussi mon cardio et ma récupération à <Prénom> » (owner, 8 Dec 2026): the athlete's explicit choice
    for one person who follows their plan — `on` records its date, anything else turns it off (at once: the
    follower's next page load no longer shows it). The athlete's own route: a follower has no link of their own to
    this person's plan as an athlete, so their request finds none (404)."""
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None or await co.link_of(db, scope.athlete.id, coach_id) is None:
        raise HTTPException(status_code=404)
    error = None
    try:
        await co.set_health_shared(db, scope.athlete, coach_id, value == "on", datetime.now(timezone.utc))
    except co.Invalid as e:
        error = str(e)
    await db.commit()
    if error is None:
        logger.info("Coaching: user %d %s their health data to follower %d", scope.athlete.id,
                    "shows" if value == "on" else "no longer shows", coach_id)
    if error is not None:  # said on its row (answered 200: the app's shell replaces a 4xx document)
        return await _plan_page(request, db, scope.athlete, open_row="share", share_error=error)
    return saved(request, SHARE)


@router.post("/coaching/coaches/{coach_id}/droits", response_class=HTMLResponse)
async def coaching_follower_rights(coach_id: int, request: Request, value: str = Form(default=""),
                                   scope: Scope = Depends(own_scope), db: AsyncSession = Depends(get_db)):
    """« Peut modifier mon plan » for one person who follows it (owner, 20 Dec 2026): `on`, they may change its
    sessions and its settings; anything else, they only look at it. At once: their next request reads it."""
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None or await co.link_of(db, scope.athlete.id, coach_id) is None:
        raise HTTPException(status_code=404)
    await co.set_can_edit(db, scope.athlete.id, coach_id, value == "on")
    await db.commit()
    logger.info("Coaching: user %d lets follower %d %s", scope.athlete.id, coach_id,
                "change their plan" if value == "on" else "only look at their plan")
    return saved(request, SHARE)


@router.post("/coaching/feed/regenerate", response_class=HTMLResponse)
async def coaching_feed_regenerate(request: Request, scope: Scope = Depends(own_scope),
                                   db: AsyncSession = Depends(get_db)):
    """« Régénérer le lien »: a new feed address, the old one stops working."""
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    co.new_feed_token(plan)
    await db.commit()
    return RedirectResponse(tool_url("calendrier"), status_code=303)


# ── the coach's pages ───────────────────────────────────────────────────────

async def _first_followed(db: AsyncSession, viewer_id: int) -> int | None:
    """The first athlete this person follows whose plan exists, or None."""
    for athlete in await co.athletes_of(db, viewer_id):
        if await co.get_plan(db, athlete.id) is not None:
            return athlete.id
    return None


async def _athletes(request: Request, db: AsyncSession, user: User, error: str | None = None,
                    status_code: int = 200) -> Response:
    """« Suivre un plan »: the field for a code. The plans followed are the row at the top of Coaching, not a list."""
    has_plan = await co.get_plan(db, user.id) is not None
    return templates.TemplateResponse(request, "coaching_athletes.html", status_code=status_code, context={
        "user": user, "error": error, "has_plan": has_plan,
        "back": has_plan or await _first_followed(db, user.id) is not None})


@router.get("/coaching/athletes", response_class=HTMLResponse)
async def coaching_athletes(request: Request, user: User = Depends(coaching_user), db: AsyncSession = Depends(get_db)):
    return await _athletes(request, db, user)


@router.post("/coaching/athletes/join")
async def coaching_join(request: Request, code: str = Form(default=""), user: User = Depends(coaching_user),
                        db: AsyncSession = Depends(get_db)):
    """The coach types the athlete's code: the link is made, the code is spent."""
    from app.services.auth import over_quota

    if await over_quota("coaching_code", user=user.id):
        return await _athletes(request, db, user, error="Trop d’essais. Réessaie dans une heure.", status_code=200)
    c = await co.clock(db, user)
    athlete = await co.accept_invite(db, user, code, c.now)
    if athlete is None:
        return await _athletes(request, db, user, error=CODE_ERROR, status_code=200)  # 200: as the onboarding
    made = await co.link_of(db, athlete.id, user.id)
    await notifications.plan_followed(db, athlete, user, made is not None and made.can_edit, c.now)
    await db.commit()
    logger.info("Coaching: user %d now follows user %d", user.id, athlete.id)
    return RedirectResponse(f"/coaching/athletes/{athlete.id}", status_code=303)


@router.post("/coaching/athletes/{athlete_id}/leave")
async def coaching_leave(scope: Scope = Depends(coach_scope), db: AsyncSession = Depends(get_db)):
    """The coach stops following an athlete: at once."""
    await co.unlink(db, scope.athlete.id, scope.viewer.id)
    await db.commit()
    return RedirectResponse("/coaching", status_code=303)  # their own plan, the next plan followed, or the start


@router.get("/coaching/athletes/{athlete_id}", response_class=HTMLResponse)
async def coaching_athlete_page(request: Request, d: str | None = None, w: str | None = None, v: str | None = None,
                                jour: str | None = None, m: str | None = None, vue: str | None = None,
                                scope: Scope = Depends(coach_scope), db: AsyncSession = Depends(get_db)):
    return await _page(request, db, scope, jour or d, w, v, m=m, vue=vue)


@router.get("/coaching/athletes/{athlete_id}/reglages", response_class=HTMLResponse)
async def coaching_athlete_settings(request: Request, scope: Scope = Depends(editor_scope),
                                    db: AsyncSession = Depends(get_db)):
    """« Modifier son plan »: the athlete's answers (goal, days, volume, peak weeks) on the same screen as
    « Refaire le plan », for a follower the athlete lets change it."""
    plan = await co.get_plan(db, scope.athlete.id)
    if plan is None:
        raise HTTPException(status_code=404)
    return await _onboarding(request, db, scope.athlete, plan=plan, scope=scope)


@router.get("/coaching/athletes/{athlete_id}/apercu", response_class=HTMLResponse)
async def coaching_athlete_preview(request: Request, scope: Scope = Depends(editor_scope),
                                   db: AsyncSession = Depends(get_db)):
    return await _preview_part(request, db, scope)


@router.post("/coaching/athletes/{athlete_id}/plan")
async def coaching_athlete_save_plan(request: Request, scope: Scope = Depends(editor_scope),
                                     db: AsyncSession = Depends(get_db)):
    if await co.get_plan(db, scope.athlete.id) is None:  # a follower never makes a plan: only changes one
        raise HTTPException(status_code=404)
    return await _save_plan(request, db, scope)


@router.get("/coaching/athletes/{athlete_id}/sante", response_class=HTMLResponse)
async def coaching_athlete_health(request: Request, scope: Scope = Depends(coach_scope),
                                  db: AsyncSession = Depends(get_db)):
    """« Santé de <Prénom> » (owner, 8 Dec 2026): the athlete's Santé as they see it — the three dials, the curves,
    the sleep, the recovery, the load, the heart-rate zones —, read-only, for a person the athlete chose to show it
    to (their switch on, their health consent still given: checked at every request, 404 otherwise, as for anyone
    who does not follow the plan). Never the weight nor the body composition (Santé's « Tendances »), never a link
    to an activity (its map, its start), to Réglages or to a source; nothing to export. The providers' attributions
    and « pas un avis médical » as on the athlete's own page (services/coros_data, services/garmin_data)."""
    from app.routers.sante import cached_health_page
    from app.routers.sante import templates as sante_templates
    from app.services import sante_explain

    if not scope.health:
        raise HTTPException(status_code=404)
    try:
        page = await cached_health_page(db, scope.athlete)  # a copy: the keys set below stay this view's
    except Exception:  # shown as an error, never as « nothing shared »
        logger.exception("Coaching: the follower's Santé failed for user %d", scope.athlete.id)
        page = None
    if page is not None and page.get("has_data"):
        page["trends"] = []  # the weight and the body composition: never shown to a follower
        page["explanations"] = sante_explain.build(page)
        page["guide"] = {k: g for k, g in (page.get("guide") or {}).items()  # nor the skin temperature
                         if k != "temperature" and not k.startswith("tendance-")}
    return sante_templates.TemplateResponse(request, "sante_follower.html", context={
        "user": scope.viewer, "scope": scope, "page": page, "follower": True,
        "athlete_name": scope.athlete.firstname or "la personne"})


# ── the calendar's taps: the athlete's (/coaching/…) and the coach's (/coaching/athletes/<id>/…) ──

def _weekly_note(plan: CoachingPlan, day: int) -> str:
    """What is said once a weekly session is saved: when it comes back, and the hard days it sits next to."""
    return " ".join((f"Chaque {WEEKDAYS_L[day]}, le plan s’écrit autour.",
                     *(w for w in co.fixed_warnings(co.fixed_of(plan), plan.long_day) if WEEKDAYS_L[day] in w)))


def _session_routes(prefix: str, scope_of) -> APIRouter:
    r = APIRouter()

    @r.get(prefix + "/calendar", response_class=HTMLResponse)
    async def calendar_part(request: Request, d: str | None = None, w: str | None = None, v: str | None = None,
                            jour: str | None = None, m: str | None = None, vue: str | None = None,
                            move: int | None = None, scope: Scope = Depends(scope_of),
                            db: AsyncSession = Depends(get_db)):
        """A day, a week or a month chosen; `move`: the session being moved (the days become its targets)."""
        if not _htmx(request):  # an address someone opened by itself: the page
            query = str(request.url.query)
            return RedirectResponse(scope.base + (f"?{query}" if query else ""), status_code=303)
        state = await _state(db, scope)
        await db.commit()
        return await _main(request, db, scope, state, d=_day(jour or d), w=_day(w), m=_month(m), vue=_vue(vue),
                           move=move)

    @r.post(prefix + "/days/{day}/indispo", response_class=HTMLResponse)
    async def day_off(day: str, request: Request, value: str = Form(default="on"), scope: Scope = Depends(scope_of),
                      db: AsyncSession = Depends(get_db)):
        """« Je ne suis pas disponible ce jour » (`on`) and back (`off`): kept with the plan (coaching.set_off),
        then the plan read again — that day's session moves as a full agenda day's does. The athlete's own."""
        if scope.coach:
            raise HTTPException(status_code=404)
        plan = await co.get_plan(db, scope.athlete.id)
        target = _day(day)
        if plan is None or target is None:
            raise HTTPException(status_code=404)
        c = await co.clock(db, scope.athlete)
        error = None
        try:
            co.set_off(plan, target, value != "off", c.today)
        except co.Invalid as e:
            error = str(e)
        if not error:
            logger.info("Coaching: day %s %s for user %d", "off" if value != "off" else "on", day, scope.athlete.id)
        return await _after(request, db, scope, d=target, error=error)

    @r.post(prefix + "/pause", response_class=HTMLResponse)
    async def pause(request: Request, day: str = Form(default=""), days: str = Form(default=""),
                    until: str = Form(default=""), scope: Scope = Depends(scope_of),
                    db: AsyncSession = Depends(get_db)):
        """« Faire une pause » from `day`, for `days` days or `until` the day the athlete runs again
        (coaching.set_pause); sent while one runs, its end changes. The athlete's own."""
        if scope.coach:
            raise HTTPException(status_code=404)
        plan = await co.get_plan(db, scope.athlete.id)
        if plan is None:
            raise HTTPException(status_code=404)
        c = await co.clock(db, scope.athlete)
        now_set = co.pause_at(plan, c.today)
        first = _day(day) or (max(now_set[0], c.today) if now_set else c.today)
        back, n = _day(until), _int(days)
        error = None
        try:
            if back is not None:
                last = back - timedelta(days=1)
            elif n:
                last = first + timedelta(days=min(n, cp.PAUSE_MAX) - 1)
            else:
                raise co.Invalid("Choisis le jour où tu reprends.")
            co.set_pause(plan, await co.sessions_of(db, plan), first, last, c.today, c.now,
                         [run for sport in (await co.activities_of(db, scope.athlete.id, c)).values() for run in sport])
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=None, error=error)

    @r.post(prefix + "/renfo", response_class=HTMLResponse)
    async def renfo(request: Request, value: str = Form(...), day: str = Form(default=""),
                    scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """The strength session of `day` done, taken back or put off (strength.tick), or none in the plan any more
        and back (`off`, `on`). The athlete's own."""
        plan = await co.get_plan(db, scope.athlete.id)
        if scope.coach or plan is None:
            raise HTTPException(status_code=404)
        c = await co.clock(db, scope.athlete)
        target = _day(day)
        if value in ("on", "off"):
            strength.turn(plan, value == "on")
        elif value in ("home", "gym"):  # where it is done: at home, or in a gym with a bar
            strength.place(plan, value == "gym")
        elif value not in ("done", "undo", "skip") or target is None or not plan.start_monday <= target:
            raise HTTPException(status_code=404)
        elif value == "done" and target > c.today:
            return await _after(request, db, scope, d=target, error="Tu pourras la cocher le jour même.")
        else:
            strength.tick(plan, target, value, c.today)
        return await _after(request, db, scope, d=target)

    @r.post(prefix + "/pause/stop", response_class=HTMLResponse)
    async def pause_stop(request: Request, scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Je reprends », or a pause to come cancelled (coaching.end_pause). The athlete's own."""
        if scope.coach:
            raise HTTPException(status_code=404)
        plan = await co.get_plan(db, scope.athlete.id)
        if plan is None:
            raise HTTPException(status_code=404)
        c = await co.clock(db, scope.athlete)
        co.end_pause(plan, await co.sessions_of(db, plan), c.today, c.now)
        return await _after(request, db, scope, d=None)

    @r.post(prefix + "/sessions/{session_id}/quick", response_class=HTMLResponse)
    async def session_quick(session_id: int, request: Request, value: str = Form(...),
                            scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Plus court », « Plus facile », « Séance d’origine » (coaching.quick)."""
        _writable(scope)
        _plan, row = await _row(db, scope, session_id)
        c = await co.clock(db, scope.athlete)
        error = None
        try:
            co.quick(row, c.now, value, origin=scope.origin)
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, error=error)

    @r.post(prefix + "/sessions/{session_id}/status", response_class=HTMLResponse)
    async def session_status(session_id: int, request: Request, value: str = Form(...), minutes: str = Form(default=""),
                             v: str = Form(default=""), scope: Scope = Depends(scope_of),
                             db: AsyncSession = Depends(get_db)):
        """« Fait » (optional minutes), « Pas faite », or the tick undone. The athlete's own."""
        if scope.coach:
            raise HTTPException(status_code=404)
        _plan, row = await _row(db, scope, session_id)
        c = await co.clock(db, scope.athlete)
        error = None
        try:
            if value == "done":
                co.set_done(row, c.today, minutes)
            elif value == "missed":
                co.set_missed(row, c.today)
            elif value == "reset":
                co.reset_status(row)
            else:
                raise co.Invalid("Action inconnue.")
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, v=v, error=error)

    @r.post(prefix + "/sessions/{session_id}/ressenti", response_class=HTMLResponse)
    async def session_ressenti(session_id: int, request: Request, value: str = Form(...), v: str = Form(default=""),
                               scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« C'était comment ? »: saved on the tap, changeable; the adaptation is read again, and a run read as a
        hard session but felt easy counts as an easy outing (coaching_runs.felt)."""
        if scope.coach:
            raise HTTPException(status_code=404)
        _plan, row = await _row(db, scope, session_id)
        error = None
        try:
            co.set_ressenti(row, value)
            if cr.answer_of(row) is not None:
                await cr.felt(db, await _state(db, scope), scope.athlete, session_id)
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, v=v, error=error)

    @r.post(prefix + "/sessions/{session_id}/note", response_class=HTMLResponse)
    async def session_note(session_id: int, request: Request, note: str = Form(default=""), v: str = Form(default=""),
                           scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """The athlete's note (280 characters), or the coach's comment: each writes their own."""
        _writable(scope)
        _plan, row = await _row(db, scope, session_id)
        if scope.coach:
            row.coach_comment = co.clean_text(note)
        else:
            row.note = co.clean_text(note)
        return await _after(request, db, scope, d=row.day, v=v)

    @r.post(prefix + "/sessions/{session_id}/move", response_class=HTMLResponse)
    async def session_move(session_id: int, request: Request, to: str = Form(...), v: str = Form(default=""),
                           scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Déplacer »: to any day from today on (services/coaching.move); an earlier day of this week when it
        holds a run no session took. Never refused for two hard days side by side."""
        _writable(scope)
        plan, row = await _row(db, scope, session_id)
        c = await co.clock(db, scope.athlete)
        target, error = _day(to), None
        rows = await co.sessions_of(db, plan)
        before = co.before_move(rows)
        try:
            if target is None:
                raise co.Invalid("Jour inconnu.")
            free = {run.day for run in co.hors_plan(await co.runs_of(db, scope.athlete.id, c), rows)}
            co.move(rows, row, target, c.today, c.now, scope.origin, free)
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, v=v, error=error, follow=True, moved=(row, before))

    @r.post(prefix + "/moved-back", response_class=HTMLResponse)
    async def session_moved_back(request: Request, token: str = Form(...), scope: Scope = Depends(scope_of),
                                 db: AsyncSession = Depends(get_db)):
        """« Annuler » after a move (services/coaching.moved_back)."""
        _writable(scope)
        plan = await co.get_plan(db, scope.athlete.id)
        if plan is None:
            raise HTTPException(status_code=404)
        c = await co.clock(db, scope.athlete)
        day, error = None, None
        try:
            day = co.moved_back(await co.sessions_of(db, plan), plan.id, token, c.now).day
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=day, error=error, follow=True)

    @r.post(prefix + "/sessions/{session_id}/edit", response_class=HTMLResponse)
    async def session_edit(session_id: int, request: Request, kind: str = Form(...), minutes: str = Form(...),
                           level: str | None = Form(default=None), v: str = Form(default=""),
                           scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Modifier » › « Simple ». `pace` is read from the form itself: sent empty it means « Automatique », which
        FastAPI would read as not sent."""
        _writable(scope)
        _plan, row = await _row(db, scope, session_id)
        c = await co.clock(db, scope.athlete)
        error = None
        try:
            if row.status != co.PLANNED:
                raise co.Invalid("Cette séance ne se modifie plus.")
            pace = (await request.form()).get("pace")
            co.edit(row, c.now, kind=kind, minutes=minutes, origin=scope.origin, level=level,
                    pace=None if pace is None else str(pace).strip())
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, v=v, error=error)

    @r.post(prefix + "/sessions/{session_id}/build", response_class=HTMLResponse)
    async def session_build(session_id: int, request: Request, v: str = Form(default=""),
                            scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Construire la séance » on a session still to do: its blocks become the builder's (services/coaching
        .read_built). The athlete's, or a follower's who may change the plan."""
        _writable(scope)
        _plan, row = await _row(db, scope, session_id)
        c = await co.clock(db, scope.athlete)
        error = None
        try:
            if row.status != co.PLANNED:
                raise co.Invalid("Cette séance ne se modifie plus.")
            paces = pace_.by_level(await _critical(db, scope.athlete, c))
            co.edit_built(row, c.now, co.read_built(await request.form(), paces), origin=scope.origin)
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, v=v, error=error)

    @r.post(prefix + "/sessions/build", response_class=HTMLResponse)
    async def session_add_built(request: Request, day: str = Form(...), v: str = Form(default=""),
                                scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Ajouter une séance » built block by block, on a day from today on: the athlete's, or a follower's who
        may change the plan."""
        _writable(scope)
        plan = await co.get_plan(db, scope.athlete.id)
        target = _day(day)
        if plan is None or target is None:
            raise HTTPException(status_code=404)
        c = await co.clock(db, scope.athlete)
        error = None
        try:
            paces = pace_.by_level(await _critical(db, scope.athlete, c))
            co.add(db, plan, target, c.today, c.now, kind="", minutes=0, origin=scope.origin,
                   built=co.read_built(await request.form(), paces))
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=target, v=v, error=error)

    @r.post(prefix + "/sessions/{session_id}/slot", response_class=HTMLResponse)
    async def session_slot(session_id: int, request: Request, v: str = Form(default=""),
                           scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Autre créneau »: the next free time of the session's day, then the athlete's. Never a coach's route:
        a coach reads the times, nothing of the calendar behind them."""
        if scope.coach:
            raise HTTPException(status_code=404)
        _plan, row = await _row(db, scope, session_id)
        state = await _state(db, scope)
        error = None
        try:
            co.choose_slot(state, row)
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, v=v, error=error)

    @r.post(prefix + "/sessions/{session_id}/lighten", response_class=HTMLResponse)
    async def session_lighten(session_id: int, request: Request, v: str = Form(default=""),
                              scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Alléger aujourd'hui »: the athlete's own tap, on a low morning, for a session the plan leaves alone (one
        they pinned, or their coach's). Never a coach's route: nothing of the form exists on their side."""
        if scope.coach:
            raise HTTPException(status_code=404)
        _plan, row = await _row(db, scope, session_id)
        state = await _state(db, scope)
        error = None
        try:
            co.lighten_by_hand(state.plan, scope.athlete, row, state.inputs, state.clock)
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, v=v, error=error)

    @r.post(prefix + "/sessions/{session_id}/club", response_class=HTMLResponse)
    async def session_club_off(session_id: int, request: Request, v: str = Form(default=""),
                               scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Retirer » on a club's session said in the discussion (services/club): the plan takes its day back."""
        _plan, row = await _row(db, scope, session_id)
        if scope.coach or not cp.is_club(row.structure) or row.status != co.PLANNED:
            raise HTTPException(status_code=404)
        day = row.day
        club.drop(_plan, day)
        await db.flush()
        return await _after(request, db, scope, d=day, v=v)

    @r.post(prefix + "/sessions/{session_id}/delete", response_class=HTMLResponse)
    async def session_delete(session_id: int, request: Request, v: str = Form(default=""),
                             scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """A follower removes a session; the athlete, a weekly one's day (« Pas cette semaine »: the club is off)."""
        _writable(scope)
        _plan, row = await _row(db, scope, session_id)
        if not scope.coach and not (cp.is_weekly(row.structure) and row.status == co.PLANNED):
            raise HTTPException(status_code=404)
        c = await co.clock(db, scope.athlete)
        day = row.day
        await co.remove(db, row, c.today, c.now)
        return await _after(request, db, scope, d=day, v=v)

    @r.post(prefix + "/sessions", response_class=HTMLResponse)
    async def session_add(request: Request, day: str = Form(...), kind: str = Form(default=""),
                          minutes: str = Form(...), sport: str = Form(default=""), weekly: str = Form(default=""),
                          name: str = Form(default=""), v: str = Form(default=""), scope: Scope = Depends(scope_of),
                          db: AsyncSession = Depends(get_db)):
        """« Ajouter une séance », a kind and a duration; `weekly` (« Chaque semaine »): a hard session of the
        athlete's own every week on that weekday, the plan written around it from today (coaching.add_fixed)."""
        _writable(scope)
        plan = await co.get_plan(db, scope.athlete.id)
        target = _day(day)
        if plan is None or target is None:
            raise HTTPException(status_code=404)
        c = await co.clock(db, scope.athlete)
        error = note = None
        try:
            if weekly:
                co.add_fixed(plan, co.clean_fixed(target.weekday(), minutes, name))
                note = _weekly_note(plan, target.weekday())
                logger.info("Coaching: weekly session set for user %d", scope.athlete.id)
            else:
                co.add(db, plan, target, c.today, c.now, kind=kind, minutes=minutes, origin=scope.origin,
                       sport=sport if sport in cp.SPORTS else None)
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=target, v=v, error=error, note=note)

    @r.post(prefix + "/sessions/{session_id}/weekly", response_class=HTMLResponse)
    async def session_weekly(session_id: int, request: Request, fixed_day: str = Form(default=""),
                             fixed_minutes: str = Form(default=""), fixed_name: str = Form(default=""),
                             v: str = Form(default=""), scope: Scope = Depends(scope_of),
                             db: AsyncSession = Depends(get_db)):
        """A weekly session changed from any of its days, for every week to come (coaching.change_fixed)."""
        _writable(scope)
        plan, row = await _row(db, scope, session_id)
        error = note = None
        day, follow = row.day, False
        try:
            if not cp.is_weekly(row.structure):
                raise co.Invalid("Cette séance ne revient pas chaque semaine.")
            old, new = co.weekly_day(row), co.clean_fixed(fixed_day, fixed_minutes, fixed_name)
            if cp.is_fixed(row.structure) and new.written:  # its name emptied: its content stays the athlete's
                new = replace(new, name=cp.FREE_NAME)
            co.change_fixed(plan, old, new)
            note = _weekly_note(plan, new.day)
            if new.day != old:  # moved to another weekday: that day opens
                c = await co.clock(db, scope.athlete)
                day, follow = cp.monday_of(row.day) + timedelta(days=new.day), True
                day = day if day >= c.today else day + timedelta(weeks=1)
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=day, v=v, error=error, note=note, follow=follow)

    @r.post(prefix + "/sessions/{session_id}/weekly/content", response_class=HTMLResponse)
    async def session_weekly_content(session_id: int, request: Request, value: str = Form(default=""),
                                     v: str = Form(default=""), scope: Scope = Depends(scope_of),
                                     db: AsyncSession = Depends(get_db)):
        """Who writes a weekly session, for every week to come: « Contenu libre (club) » (`free`), or the plan."""
        _writable(scope)
        plan, row = await _row(db, scope, session_id)
        error = None
        try:
            kept = next((f for f in co.fixed_of(plan) if f.day == co.weekly_day(row)), None)
            if kept is None or not cp.is_weekly(row.structure):
                raise co.Invalid("Cette séance ne revient pas chaque semaine.")
            if kept.written == (value == "free"):
                co.change_fixed(plan, kept.day, replace(kept, name=cp.FREE_NAME if value == "free" else cp.FIXED_NAME))
        except co.Invalid as e:
            error = str(e)
        return await _after(request, db, scope, d=row.day, v=v, error=error)

    @r.post(prefix + "/sessions/{session_id}/weekly/stop", response_class=HTMLResponse)
    async def session_weekly_stop(session_id: int, request: Request, v: str = Form(default=""),
                                  scope: Scope = Depends(scope_of), db: AsyncSession = Depends(get_db)):
        """« Ne plus répéter »: the plan places its own quality sessions again from today, and never
        sets a weekly one on that weekday by itself again (coaching_runs.drop_fixed)."""
        _writable(scope)
        _plan, row = await _row(db, scope, session_id)
        day, error = row.day, None
        if cp.is_weekly(row.structure):
            try:
                await cr.drop_fixed(db, await _state(db, scope), scope.athlete, co.weekly_day(row))
                logger.info("Coaching: weekly session removed for user %d", scope.athlete.id)
            except co.Invalid as e:
                error = str(e)
        return await _after(request, db, scope, d=day, v=v, error=error)

    return r


router.include_router(_session_routes("/coaching", own_scope))
router.include_router(_session_routes("/coaching/athletes/{athlete_id}", coach_scope))
