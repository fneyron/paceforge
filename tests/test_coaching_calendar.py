"""Coaching, the calendar at the centre (docs/coaching.md › « Les écrans », « Déplacer », « Le débrief »): the page is
a calendar — this week and the next, each day its sessions as blocks and the runs done outside the plan — whose day
opens in place; a session moves to any day (two hard days side by side are a warning, never a refusal; one missed
earlier this week can be planned again, or be the run done another day); a session done that waits for its ressenti
is asked about first, in one tap, and counted for a later notification."""
import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models.coaching import CoachingSession
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_view as cv
from tests.test_coaching import HTMX, _as, _plan, _rows, _run, beta, people  # noqa: F401
from tests.test_coaching_start import MONDAY, _main, clock  # noqa: F401

NOW = datetime(2026, 11, 16, 8, tzinfo=timezone.utc)
TUE, WED, THU, FRI, SAT, SUN = (MONDAY + timedelta(days=i) for i in range(1, 7))


def _row(day: date, kind: str = cp.FOOTING, status: str = co.PLANNED, **more) -> CoachingSession:
    return CoachingSession(**{"plan_id": 1, "user_id": 1, "day": day, "auto_day": day, "kind": kind, "minutes": 45,
                              "status": status, "pinned": False, "origin": "auto", "manual": False, "seq": 0, **more})


# ── « Déplacer »: any day, a warning rather than a refusal (pure) ───────────

def test_a_session_still_to_do_moves_to_any_day():
    today = WED
    quality = _row(THU, cp.QUALITY)
    rows = [quality, _row(SUN, cp.LONG)]
    # Saturday was never one of the plan's days, and sits next to the long run: accepted all the same
    co.move(rows, quality, SAT, today, NOW, "athlete")
    assert (quality.day, quality.pinned, quality.origin, quality.auto_day) == (SAT, True, "athlete", THU)
    assert cv.hard_neighbours(rows, today) == [(SAT, SUN)], "said by the calendar, never refused"
    co.move(rows, quality, MONDAY + timedelta(days=9), today, NOW, "coach")  # next week
    assert quality.day == MONDAY + timedelta(days=9) and quality.origin == "coach"
    assert cv.hard_neighbours(rows, today) == []
    # a planned session already on the day chosen takes the day left
    easy = _row(FRI)
    rows.append(easy)
    co.move(rows, quality, FRI, today, NOW, "athlete")
    assert (quality.day, easy.day, easy.pinned) == (FRI, MONDAY + timedelta(days=9), True)
    # never into the past, never the race, never a session already done
    with pytest.raises(co.Invalid, match="à partir d’aujourd’hui"):
        co.move(rows, quality, TUE, today, NOW, "athlete")
    for fixed in (_row(SUN + timedelta(days=7), cp.RACE), _row(TUE, status=co.DONE)):
        assert not co.movable(fixed, today)
        with pytest.raises(co.Invalid, match="ne se déplace pas"):
            co.move(rows, fixed, FRI, today, NOW, "athlete")


def test_a_session_missed_this_week_is_planned_again_or_is_the_run_done_another_day():
    today = THU
    missed = _row(TUE, status=co.MISSED, manual=True)
    planned = _row(FRI)
    rows = [missed, planned]
    assert co.movable(missed, today) and not co.movable(_row(MONDAY - timedelta(days=2), status=co.MISSED), today), \
        "this week's only: the week is the plan's unit"
    # to a day to come: planned again; the session already there stays (a day behind cannot be taken in exchange)
    co.move(rows, missed, FRI, today, NOW, "athlete")
    assert (missed.day, missed.status, missed.manual, missed.pinned) == (FRI, co.PLANNED, False, True)
    assert planned.day == FRI and not planned.pinned
    # back to a day behind: only one that holds a run no session took (the next reading links them)
    again = _row(TUE, status=co.MISSED)
    with pytest.raises(co.Invalid, match="à partir d’aujourd’hui"):
        co.move([again], again, WED, today, NOW, "athlete")
    co.move([again], again, WED, today, NOW, "athlete", free={WED})
    assert (again.day, again.status) == (WED, co.PLANNED)
    # … of this week: a run of last week is not a session of this one
    late = _row(FRI)
    with pytest.raises(co.Invalid):
        co.move([late], late, MONDAY - timedelta(days=3), today, NOW, "athlete", free={MONDAY - timedelta(days=3)})


# ── the debrief (pure) ──────────────────────────────────────────────────────

def test_the_sessions_done_wait_a_week_for_their_ressenti():
    today = SUN
    rows = [_row(SUN, status=co.DONE), _row(FRI, status=co.DONE, ressenti=3), _row(WED, status=co.DONE),
            _row(SUN - timedelta(days=7), status=co.DONE), _row(SUN - timedelta(days=8), status=co.DONE),
            _row(SAT, status=co.MISSED), _row(SUN + timedelta(days=1))]
    for i, r in enumerate(rows):
        r.id = i + 1
    assert [r.day for r in co.awaiting_debrief(rows, today)] == [SUN, WED, SUN - timedelta(days=7)], \
        "the most recent first; said, missed, to come and older than a week left out"
    assert co.DEBRIEF_DAYS == 7 and co.awaiting_debrief([], today) == []
    assert [cv.run_when(d, today) for d in (SUN, SAT, WED, SUN - timedelta(days=7))] == [
        "Aujourd’hui", "Hier", "Mercredi", "Dimanche dernier"]
    # the day's heading: the date once
    assert [cv.day_name(d, today) for d in (SUN, SAT, WED, SUN + timedelta(days=30))] == [
        "Aujourd’hui", "Samedi 21", "Mercredi 18", "Mardi 22 décembre"]


# ── the page: the road, the board and its next week, the day as a ticket ────

def _cells(main: str) -> list[str]:
    return re.findall(r'<(?:a|button)[^>]*id="coach-day-[^>]*>.*?</(?:a|button)>', main, re.S)


def _tiles(cell: str) -> list[tuple[str, str, int | None]]:
    """A day's tiles: (kind, status, height in % of the slot — None in the next week's small row)."""
    return [(k, st, int(h) if h else None) for k, st, h in
            re.findall(r'<i class="pf-coach-tile is-(\w+) is-(\w+)"(?: style="--h: (\d+)")?', cell)]


def test_a_tile_is_as_tall_as_its_session_on_one_scale_for_every_week():
    assert [cv.tile_height(m, 210) for m in (20, 30, 75, 120, 210, 300)] == [28, 28, 45, 62, 95, 95]
    # the scale is the plan's: its longest session fills the slot (the race aside), 1 h 30 at least
    assert [cv.tile_height(m) for m in (30, 45, 60, 90, 120)] == [28, 45, 62, 95, 95]
    short = [SimpleNamespace(kind=cp.EASY, minutes=40), SimpleNamespace(kind=cp.RACE, minutes=600)]
    assert cv.tile_top(short) == cv.TILE_TOP == 90 and cv.tile_top([]) == 90
    assert cv.tile_top(short + [SimpleNamespace(kind=cp.LONG, minutes=240)]) == 240
    assert [cv.tile_label(m) for m in (40, 60, 115, 120)] == ["40′", "1h", "1h55", "2h"]
    assert cv.big_duration(40) == {"h": None, "m": "40"} and cv.big_duration(65) == {"h": "1", "m": "05"}
    assert cv.big_duration(120) == {"h": "2", "m": ""}


# ── a run that does not look like the session: « Fait autrement », and the way out ──
def test_a_run_far_from_the_planned_duration_is_a_misfit_never_the_race():
    from types import SimpleNamespace as Run
    row = _row(TUE)  # 45 min planned: within 20 % is the session
    assert [co.misfit(row, Run(minutes=m)) for m in (36, 45, 54, 35, 55, 197)] == [False] * 3 + [True] * 3
    assert not co.misfit(row, None) and not co.misfit(_row(TUE, cp.RACE), Run(minutes=197))


def test_a_long_plan_keeps_thirty_bars_the_current_week_among_them():
    from types import SimpleNamespace as NS

    start = MONDAY - timedelta(weeks=20)
    rows = [_row(start + timedelta(weeks=i, days=1)) for i in range(45)]
    for r in rows:
        r.minutes = 60
    inputs = cp.Inputs((1,), 1, 180, start, cp.Goal(None, None, None), {}, intent=cp.PROGRESSER)
    state = NS(rows=rows, plan=NS(start_monday=start, adaptations={}), weeks=[], goal=cp.Goal(None, None, None),
               inputs=inputs, clock=NS(today=TUE))
    road = cv.road(state, MONDAY)
    assert len(road["bars"]) == cv.ROAD_WEEKS and any(b["current"] for b in road["bars"])
    last = start + timedelta(weeks=44)
    assert road["bars"][-1]["monday"] == last.isoformat(), "the plan's end stays on the road"
    assert road["bars"][0]["monday"] == (last - timedelta(weeks=29)).isoformat(), "its first weeks give way first"
    late = cv.road(NS(**{**vars(state), "clock": NS(today=last - timedelta(weeks=2))}), MONDAY)
    assert late["bars"][-1]["monday"] == last.isoformat() and any(b["current"] for b in late["bars"])
    assert not road["race"] and {b["h"] for b in road["bars"]} == {100}


# ── « ⋯ »: one main action, the rest one tap further (owner, 26 Nov 2026: « supprime le max de texte et bouton ») ──

def _menu(page: str, session_id: int) -> list[str]:
    """What « ⋯ » holds for a session, in order: its actions' visible words (a fold: its summary)."""
    start = page.index(f'id="coach-menu-{session_id}"')
    end = page.index("</article>", start)
    menu = page[start:end]
    return [re.sub(r"<[^>]+>", "", m).strip() for m in
            re.findall(r'class="pf-coach-menuitem"[^>]*>(.*?)</(?:button|a|summary)>', menu, re.S)]


def test_the_week_says_at_most_one_automatic_change():
    """The most recent: a run's answer before the agenda, the agenda before the week's adaptation; the others are on
    the sessions' own tickets."""
    from types import SimpleNamespace as NS

    start = MONDAY
    a = _row(TUE, structure={"why": {"what": "recup", "decl": MONDAY.isoformat()}})
    b = _row(WED, structure={"why": {"what": "eased", "decl": TUE.isoformat()}})
    moved = _row(FRI, origin="auto", auto_day=THU, pinned=False, form=None)
    inputs = cp.Inputs((1, 2, 4), 4, 180, start, cp.Goal(None, None, None), {}, intent=cp.PROGRESSER)
    state = NS(rows=[a, b, moved], plan=NS(start_monday=start, adaptations={MONDAY.isoformat(): {"reason": "ressenti"}}),
               weeks=[], goal=cp.Goal(None, None, None), inputs=inputs, clock=NS(today=MONDAY))
    runs = cv.week_runs(state, MONDAY)
    assert runs[-1].startswith("Mercredi devient un footing"), "the most recent run last"
    assert len(cv.week_moves(state, MONDAY)) == 1
    assert cv.moved_line(moved) == "Séance déplacée de jeudi : journée pleine."
    assert cv.moved_line(moved, coach=True) == "Séance déplacée de jeudi."
