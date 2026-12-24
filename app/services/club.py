"""Coaching › the club's sessions, dated (docs/coaching.md › « Mes séances club »; owner, 24 Dec 2026: « aujourd'hui j'ai
ma séance club, ou voici le planning des prochaines séances club, adapte le planning en fonction »).

The athlete says them in « Discuter de mon plan »; they are kept on the plan (coaching_plans.fixed, under `club`) and
the plan is written around them by the rules that write it around an event (coaching_around.arrange): the club's is
that day's session, a hard one takes the week's quality session's place, the hard days beside it move away. No rule of
its own, and no model decides what moves. A session every week is not this: « Chaque mercredi » (coaching.fixed_of).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

from app.models.coaching import CoachingPlan, CoachingSession
from app.services import coaching as co
from app.services import coaching_plan as cp

KEY = "club"
NAME = "Séance club"
MINUTES = (20, 300)  # choix pratique: as a session typed by hand
USUAL = 75  # choix pratique: a club session whose length was not said
AHEAD_WEEKS = 8  # choix pratique: how far a club's timetable goes
MOST = 16  # choix pratique: sessions kept to come (two a week)
KEPT_DAYS = 14  # how long one behind is kept: its week is still written around it
TEXT_MAX = 80  # characters of what the club announced
DRAWN_WEEKS = 3  # choix pratique: the weeks drawn before and after; the others follow the same rules


# ── what the athlete said ───────────────────────────────────────────────────

def of(plan) -> list[dict]:
    """The club's sessions kept, by day: {"day", "known", "minutes", "hard", "text"}; one that no longer reads is
    left out."""
    out = {}
    for one in (getattr(plan, "fixed", None) or {}).get(KEY) or []:
        try:
            day, known, minutes = date.fromisoformat(one["day"]), date.fromisoformat(one["known"]), int(one["minutes"])
        except (KeyError, TypeError, ValueError):
            continue
        out[day] = {"day": day, "known": known, "minutes": minutes, "hard": bool(one.get("hard")),
                    "text": str(one.get("text") or "")}
    return [out[d] for d in sorted(out)]


def _write(plan: CoachingPlan, kept: list[dict]) -> None:
    rest = {k: v for k, v in (plan.fixed or {}).items() if k != KEY}
    if kept:
        rest[KEY] = [{**x, "day": x["day"].isoformat(), "known": x["known"].isoformat()}
                     for x in sorted(kept, key=lambda x: x["day"])]
    plan.fixed = rest or None


def _occasion(one: dict) -> cp.Occasion:
    return cp.Occasion(0, cp.OCCASION_CLUB, one["day"], one["known"], one["minutes"], hard=one["hard"], name=NAME,
                       text=one["text"])


def occasions(plan: CoachingPlan) -> tuple[cp.Occasion, ...]:
    return tuple(_occasion(x) for x in of(plan))


def clean(said, rows: list[CoachingSession], inp: cp.Inputs, today: date) -> list[dict]:
    """What of the athlete's timetable the plan can hold: a day from today to AHEAD_WEEKS, one a day, never the race's,
    another event's, a paused day's, nor one whose session is done."""
    closed = {r.day for r in rows if r.status == co.DONE or r.kind == cp.RACE and r.status != co.CANCELLED
              or cp.is_event(r.structure) and not cp.is_club(r.structure) and r.status == co.PLANNED}
    closed |= {inp.goal.race_day} if inp.goal.race_day else set()
    out: dict[date, dict] = {}
    for one in said:
        try:
            day = date.fromisoformat(str(one.date))
        except ValueError:
            continue
        if not today <= day <= today + timedelta(weeks=AHEAD_WEEKS) or day in closed or cp.paused(inp, day):
            continue
        minutes = cp.round5(min(max(int(one.minutes or USUAL), MINUTES[0]), MINUTES[1]))
        out[day] = {"day": day, "known": today, "minutes": minutes, "hard": bool(one.hard),
                    "text": " ".join((one.text or "").split())[:TEXT_MAX]}
    return [out[d] for d in sorted(out)][:MOST]


# ── the plan around them ────────────────────────────────────────────────────

def _yields(row: CoachingSession, days: set[date], today: date) -> bool:
    """The session a club's one takes the place of: still to do, on its day, whatever changed it before; and beside a
    club day, one an AI adjustment had fixed there (the rules write it again)."""
    if row.status != co.PLANNED or row.day < today or row.kind == cp.RACE or cp.is_event(row.structure):
        return False
    near = {d + timedelta(days=k) for d in days for k in (-1, 1)}
    return row.day in days or row.day in near and row.origin == "auto" and bool((row.structure or {}).get("ai"))


def _held(rows: list[CoachingSession], days: set[date], today: date) -> list[CoachingSession]:
    """The rows the plan written again leaves as they are."""
    return [r for r in rows if not co.replaceable(r, today) and not _yields(r, days, today)]


def _weeks(state: co.State, club: list[dict]) -> dict[date, tuple[str, int, dict | None]]:
    """{day: the plan's session} from today on, once written around `club` (what coaching.apply then writes)."""
    c = state.clock
    since = max(c.today, state.plan.start_monday)
    others = tuple(o for o in state.inputs.occasions if o.kind != cp.OCCASION_CLUB)
    inp = replace(state.inputs, occasions=(*others, *(_occasion(x) for x in club)))
    held = _held(co.own_rows(state.plan, state.rows), {x["day"] for x in club}, since)
    taken = {r.auto_day for r in held if r.auto_day is not None}
    out = {s.day: (s.kind, s.minutes, s.structure) for w in cp.build(inp, since) for s in w.sessions
           if s.day >= since and s.day not in taken}
    return out | {r.day: (r.kind, int(r.minutes), r.structure) for r in held if r.status != co.CANCELLED}


def merged(plan: CoachingPlan, new: list[dict]) -> list[dict]:
    days = {x["day"] for x in new}
    return sorted([*(x for x in of(plan) if x["day"] not in days), *new], key=lambda x: x["day"])


def preview(state: co.State, new: list[dict]) -> list[dict]:
    """The weeks these sessions change, before and after, a day a column: what the athlete sees before « Appliquer ».
    [{"monday", "before": [[kind, minutes, club] | None × 7], "after": […]}]."""
    after = _weeks(state, merged(state.plan, new))
    now = {r.day: (r.kind, int(r.minutes), r.structure) for r in co.own_rows(state.plan, state.rows)
           if r.status != co.CANCELLED}

    def cell(x) -> list | None:
        return [x[0], int(x[1]), cp.is_club(x[2])] if x else None

    out = []
    for monday in sorted({cp.monday_of(x["day"]) for x in new})[:DRAWN_WEEKS]:
        days = [monday + timedelta(days=i) for i in range(7)]
        out.append({"monday": monday.isoformat(), "before": [cell(now.get(d)) for d in days],
                    "after": [cell(now.get(d) if d < state.clock.today else after.get(d)) for d in days]})
    return out


async def put(db, state: co.State, new: list[dict]) -> None:
    """The sessions kept, and those whose place they take given back to the plan: the next `coaching.sync` writes it
    around them."""
    today = state.clock.today
    if len([x for x in merged(state.plan, new) if x["day"] >= today]) > MOST:
        raise co.Invalid(f"{MOST} séances club à venir au plus.")
    days = {x["day"] for x in new}
    for row in co.own_rows(state.plan, state.rows):
        if not _yields(row, days, today):
            continue
        if row.auto_day is None:  # added by hand: the club's is that day's session
            await db.delete(row)
            continue
        row.structure = {k: v for k, v in (row.structure or {}).items() if k not in ("ai", "why", "cible")}
        row.pinned, row.origin, row.form = False, "auto", None
        co.touch(row, state.clock.now)
    since = today - timedelta(days=KEPT_DAYS)
    _write(state.plan, [x for x in merged(state.plan, new) if x["day"] >= since])
    await db.flush()


def drop(plan: CoachingPlan, day: date) -> None:
    """« Retirer »: the plan takes its day back."""
    _write(plan, [x for x in of(plan) if x["day"] != day])
