"""Santé's tiles under the rings: what the day holds, seen at once (owner, 2026-12-25, on a reel of a one-screen
athlete dashboard: « inspire toi de ça pour le Dashboard »). Two, each one a tap to its own page:

- the session of the day (or the next one on a rest day): its name, its duration, its shape drawn as Coaching draws it;
- the next race: the days left (« J-54 »), its name.

Read only, nothing about health, and nothing the page already shows: the week's volume and the load stay in the
Entraînement ring and in Coaching, the outings in Coaching's list (owner, 2026-12-18 and 2026-12-23: « supprime les
doublons »; Santé names no past outing). A tile without its subject is not drawn: no plan, no race to come.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.route import Route
from app.services import coaching_screen as cs
from app.services import coaching_today
from app.services import coaching_view as cv
from app.services import race_prep as rp
from app.services.viz import hm


async def _session(db: AsyncSession, user_id: int, today: date) -> dict | None:
    row, is_today = await coaching_today.today_row(db, user_id, today)
    if row is None:
        return None
    race = cv.is_race(row.kind, row.structure)
    done, missed = is_today and row.status == "done", is_today and row.status == "missed"
    label = "Séance du jour" if is_today else f"Repos · {coaching_today._when(row.day, today)}"
    return {"key": "session", "label": label, "value": cv.session_name(row), "sub": hm(row.minutes),
            "cls": "race" if race else cv.KIND_CLASS.get(row.kind, "easy"), "done": done, "missed": missed,
            "graph": None if missed else cs.planned_graph(row.structure) or cs.block_graph(),
            "href": coaching_today._href(row),
            "aria": f"{label} : {cv.session_name(row)}, {hm(row.minutes)}"
                    + (", faite" if done else ", pas faite" if missed else "")}


async def _race(db: AsyncSession, user_id: int, today: date) -> dict | None:
    ahead: list[tuple[date, Route]] = []
    for r in await rp.load_races(db, user_id, today):
        d = rp.race_day(r)
        if d is not None and d >= today:
            ahead.append((d, r))
    if not ahead:
        return None
    day, route = min(ahead, key=lambda x: (x[0], x[1].id))
    left = (day - today).days
    return {"key": "race", "label": "Course", "value": f"J-{left}" if left else "Jour J", "sub": route.name,
            "cls": "race", "href": f"/simulator/routes/{route.id}",
            "aria": f"Course : {route.name}, "
                    + (f"dans {left} jour{'s' if left > 1 else ''}" if left else "aujourd’hui")}


async def tiles(db: AsyncSession, user, today: date, coaching: bool) -> list[dict]:
    """The tiles in their order: the session (an account with Coaching only), the race."""
    session = await _session(db, user.id, today) if coaching else None
    race = await _race(db, user.id, today)
    return [t for t in (session, race) if t]
