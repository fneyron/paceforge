"""Today's planned session in one line, for the screens outside Coaching (owner, 2026-12-20: « Sur Santé, une ligne
« Aujourd'hui : footing 45 min » qui mène à Coaching »; the phone's morning notification and its widget read it too).

Read only: the athlete's plan rows as Coaching last wrote them, never a regeneration. No plan, or a plan without a
session in the next 7 days: None.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.coaching import CoachingPlan, CoachingSession
from app.services import coaching_plan as cp
from app.services import coaching_view as cv
from app.services.viz import hm

AHEAD_DAYS = 7  # a rest day names the next session within a week
WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
SHOWN = ("planned", "done")
TODAY_SHOWN = ("planned", "done", "missed")  # today's session marked « Pas faite » stays named, not a rest day
RANK = {"planned": 0, "done": 1, "missed": 2}


@dataclass(frozen=True)
class Today:
    day: str            # ISO date of the session named
    rest: bool          # nothing planned today: `name` is the next session's
    done: bool          # today's session is marked done
    missed: bool        # today's session is marked « Pas faite »
    name: str           # « Footing 45 min »
    when: str           # « aujourd'hui », « demain », « jeudi »
    text: str           # the whole line: « Aujourd'hui : Footing 45 min »
    href: str           # that session: its run's page once done, else Coaching with the session open

    def as_dict(self) -> dict:
        return asdict(self)


def _name(row: CoachingSession) -> str:
    return f"{cv.session_name(row)} {hm(row.minutes)}"


FIXED_SAID = "fractionné, côtes ou club, à toi de choisir."  # no name typed: the plan does not know its content
FIXED_NAMED_SAID = "une séance intense, son contenu est le tien."


def announce(row: CoachingSession) -> str:
    """The session said so that the lock screen is enough to know what to do (owner, 2026-12-23, on « Séance dure
    1h35 », which also reads « the session lasts 1h35 »: « Ça veut rien dire séance dure »): its name, its duration,
    then its content (« Séance au seuil de 55 min : 3 × 8 min soutenu, récup 2 min. ») or, for a steady one, how it
    feels. Nothing about health, as `_name`."""
    said, text = f"{cv.session_name(row)} de {hm(row.minutes)}", cp.describe(row.kind, row.structure).strip()
    if cp.is_fixed(row.structure):
        structure = row.structure or {}
        unnamed = cp.title(row.kind, structure) in (cp.FIXED_NAME, cp.FREE_NAME)
        note = structure.get("note")
        return f"{said} : {FIXED_SAID if unnamed else FIXED_NAMED_SAID}" + (f" {note}" if note else "")
    if cp.is_event(row.structure):
        return f"{said}. {text}".strip()
    if row.kind == cp.RACE:
        return f"Course : {text}" if text else said
    if text:
        return f"{said} : {text.rstrip('.')}."
    return f"{said}. {cp.FEEL.get(cp.main_level(row.kind, row.structure), cp.FEEL[2])}"


def _when(day: date, today: date) -> str:
    if day == today:
        return "aujourd'hui"
    if day == today + timedelta(days=1):
        return "demain"
    return WEEKDAYS[day.weekday()]


def day_href(day: date) -> str:
    """What « Séance du jour » opens (owner, 25 Dec 2026: its tap left him on the week's list): the day's one session,
    or the day in sight in the week when it holds several, a run and « Renforcement » (coaching-calendar.js reads
    « #seance-du-jour »; no panel that lists them again: owner, 26 Dec 2026, « Pourquoi j’ai encore des diffs »).
    Resolved by the page: the plan may have changed since the notification. The installed apps take this address
    (mobile/src/reminders.ts › HREF: letters only after the #)."""
    return f"/coaching?d={day.isoformat()}#seance-du-jour"


def _href(row: CoachingSession) -> str:
    """The session itself (owner, 23 Dec 2026: « Quand je clique sur la séance du jour 44 min ça me renvoie pas sur la
    séance »): its run's page once done, else Coaching with that session open (coaching-calendar.js reads the anchor)."""
    if row.status == "done" and row.activity_id is not None:
        return f"/activity/{row.activity_id}"
    return f"/coaching?d={row.day.isoformat()}#seance-{row.id}"


async def today_row(db: AsyncSession, user_id: int, today: date) -> tuple[CoachingSession | None, bool]:
    """(the session `today_session` names, whether it is today's): the one of today still to do (else the done one,
    else the missed one), else the next one planned within AHEAD_DAYS; (None, False) without a plan or a session."""
    plan = await db.scalar(select(CoachingPlan.id).where(CoachingPlan.user_id == user_id))
    if plan is None:
        return None, False
    rows = (await db.scalars(
        select(CoachingSession)
        .where(CoachingSession.plan_id == plan, CoachingSession.day >= today,
               CoachingSession.day <= today + timedelta(days=AHEAD_DAYS),
               CoachingSession.status.in_(TODAY_SHOWN))
        .order_by(CoachingSession.day, CoachingSession.id))).all()
    todays = [r for r in rows if r.day == today]
    if todays:
        return min(todays, key=lambda r: RANK[r.status]), True
    return next((r for r in rows if r.day > today and r.status == "planned"), None), False


async def today_session(db: AsyncSession, user_id: int, today: date) -> Today | None:
    row, is_today = await today_row(db, user_id, today)
    if row is None:
        return None
    name = _name(row)
    if is_today:
        done, missed = row.status == "done", row.status == "missed"
        return Today(day=today.isoformat(), rest=False, done=done, missed=missed, name=name, when="aujourd'hui",
                     text=f"Aujourd'hui : {name}" + (" · pas faite" if missed else ""),
                     href=_href(row))
    when = _when(row.day, today)
    return Today(day=row.day.isoformat(), rest=True, done=False, missed=False, name=name, when=when,
                 text=f"Repos aujourd'hui · {when} : {name}", href=_href(row))


REMINDER_DAYS = 7  # the phone schedules a week of reminders at a time (mobile/src/reminders.ts)


async def reminders(db: AsyncSession, user_id: int, today: date) -> list[dict]:
    """The planned sessions from today to today + 6, as the iPhone's local reminders read them (owner, 2026-12-20:
    « la séance du jour le matin, et « c'était comment ? » après une sortie »): {day, name, href, done, felt}. A day
    with two sessions keeps the first one not done. Nothing about health: the session as the plan holds it."""
    plan = await db.scalar(select(CoachingPlan.id).where(CoachingPlan.user_id == user_id))
    if plan is None:
        return []
    rows = (await db.scalars(
        select(CoachingSession)
        .where(CoachingSession.plan_id == plan, CoachingSession.day >= today,
               CoachingSession.day < today + timedelta(days=REMINDER_DAYS), CoachingSession.status.in_(SHOWN))
        .order_by(CoachingSession.day, CoachingSession.id))).all()
    out: dict[date, CoachingSession] = {}
    for r in rows:
        kept = out.get(r.day)
        if kept is None or (kept.status == "done" and r.status == "planned"):
            out[r.day] = r
    return [{"day": d.isoformat(), "name": _name(r), "href": day_href(d),
             "done": r.status == "done", "felt": r.ressenti is not None} for d, r in sorted(out.items())]
