"""« Faire une pause », « Plus court », « Plus facile », « À emporter » (docs/coaching.md): a paused day holds nothing
and nothing is made up for; the plan comes back gently; the pause ends or is undone in one tap; a follower never acts."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from statistics import median
from types import SimpleNamespace

import pytest

from app.models.coaching import CoachingPlan, CoachingSession
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_screen as screen
from tests.test_coaching import HTMX, _plan, _rows, beta, people  # noqa: F401
from tests.test_coaching_start import MONDAY, clock  # noqa: F401

NOW = datetime(2026, 11, 16, 8, tzinfo=timezone.utc)
START = date(2026, 9, 28)
TODAY = date(2026, 10, 26)  # the Monday of week 4
GOAL = cp.Goal(date(2027, 3, 14), 240, trail=True, climb_rate=300)
INP = cp.Inputs((1, 3, 5, 6), 6, 240, START, GOAL)


def _weeks(first: date | None = None, days: int = 0, today: date = TODAY) -> dict[date, cp.Week]:
    pauses = ((first, first + timedelta(days=days - 1)),) if first else ()
    return {w.monday: w for w in cp.build(replace(INP, pauses=pauses), today)}


def _hard(week: cp.Week) -> list:
    return [s for s in week.sessions if s.kind in (cp.QUALITY, cp.HILLS)]


# ── the plan around a pause (pure) ──────────────────────────────────────────

@pytest.mark.parametrize("days", [1, 3, 7, 10, 14, 30])
def test_a_paused_day_holds_nothing_and_nothing_is_made_up_for(days):
    first = TODAY + timedelta(days=1)
    plain, weeks = _weeks(), _weeks(first, days)
    usual = max(w.target for w in plain.values())
    for week in weeks.values():
        assert not [s for s in week.sessions if first <= s.day < first + timedelta(days=days)]
        assert sum(s.minutes for s in week.sessions if s.kind != cp.RACE) <= usual, "never crammed"


def test_three_days_change_no_other_day():
    plain, weeks = _weeks(), _weeks(TODAY + timedelta(days=1), 3)
    assert {m: w.sessions for m, w in weeks.items() if m != TODAY} == {
        m: w.sessions for m, w in plain.items() if m != TODAY}


@pytest.mark.parametrize("days,share", [(7, 0.8), (13, 0.7)])
def test_a_week_or_two_off_comes_back_with_easy_sessions_only(days, share):
    back_week = TODAY + timedelta(weeks=2 if days == 13 else 1)
    weeks = _weeks(TODAY, days)
    plain = _weeks()
    week = weeks[back_week if days == 7 else TODAY + timedelta(weeks=2)]
    assert week.reason == cp.PAUSE and not _hard(week)
    assert week.target <= share * plain[week.monday].target + cp.STEP
    later = [w for m, w in weeks.items() if TODAY + timedelta(weeks=5) <= m < TODAY + timedelta(weeks=8)]
    assert any(_hard(w) for w in later), "the quality sessions come back"


@pytest.mark.parametrize("days,share", [(14, 0.6), (35, 0.5)])
def test_a_long_pause_starts_the_volume_again_lower(days, share):
    weeks = _weeks(TODAY, days)
    back = cp.monday_of(TODAY + timedelta(days=days))
    before = median(cp.week_targets(INP, TODAY)[TODAY - timedelta(weeks=i)]["target"] for i in range(1, 5))
    assert weeks[back].target <= share * before + cp.STEP
    assert not _hard(weeks[back]) and not _hard(weeks[back + timedelta(weeks=1)])
    assert weeks[back + timedelta(weeks=1)].target <= round(weeks[back].target * 1.1) + cp.STEP


def test_the_race_stays_and_a_taper_is_cut_no_further():
    race = GOAL.race_day
    weeks = _weeks(race - timedelta(days=2), 5, today=race - timedelta(days=10))
    assert [s.day for w in weeks.values() for s in w.sessions if s.kind == cp.RACE] == [race]
    late = race - timedelta(days=20)
    plain = cp.week_targets(INP, cp.monday_of(race))
    got = cp.week_targets(replace(INP, pauses=((late, late + timedelta(days=5)),)), cp.monday_of(race))
    assert got[cp.monday_of(race)]["target"] == plain[cp.monday_of(race)]["target"]


# ── the pause kept with the plan (pure) ─────────────────────────────────────

def _of(fixed=None) -> CoachingPlan:
    return CoachingPlan(user_id=1, start_monday=START, fixed=fixed)


def _row(day: date, status: str = co.PLANNED, **more) -> CoachingSession:
    return CoachingSession(**{"plan_id": 1, "user_id": 1, "day": day, "auto_day": day, "kind": cp.FOOTING,
                              "minutes": 45, "structure": cp.steady(45, 2), "status": status, "pinned": False,
                              "origin": "auto", "manual": False, "seq": 0, **more})


def test_a_pause_reaches_back_over_what_was_just_missed_and_is_undone_the_same_day():
    plan, today = _of({"off": ["2026-11-01"], "declined": [2]}), TODAY + timedelta(days=3)
    done, missed = _row(TODAY, co.DONE), _row(today - timedelta(days=1), co.MISSED)
    mine = _row(today + timedelta(days=2), pinned=True, origin="athlete", auto_day=None)
    rows = [done, missed, mine]
    assert co.set_pause(plan, rows, today, today + timedelta(days=6), today, NOW) == missed.day
    assert [r.status for r in rows] == [co.DONE, co.CANCELLED, co.CANCELLED]
    assert plan.fixed["off"] == ["2026-11-01"] and plan.fixed["declined"] == [2]
    assert co.fixed_state((), plan)["pauses"] == plan.fixed["pauses"]
    # changed the same day, then undone: as if it had never been
    co.set_pause(plan, rows, today, today + timedelta(days=2), today, NOW)
    assert co.pauses_of(plan) == ((missed.day, today + timedelta(days=2)),)
    co.end_pause(plan, rows, today, NOW)
    assert co.pauses_of(plan) == () and [r.status for r in rows] == [co.DONE, co.PLANNED, co.PLANNED]
    assert not any((r.structure or {}).get(co.PAUSED) for r in rows)


def test_a_run_since_stops_the_reach_back_and_resuming_keeps_the_days_behind():
    plan, rows = _of(), [_row(TODAY - timedelta(days=2), co.MISSED), _row(TODAY + timedelta(days=5), pinned=True)]
    ran = [SimpleNamespace(day=TODAY - timedelta(days=1))]
    assert co.set_pause(plan, rows, TODAY, TODAY + timedelta(days=9), TODAY, NOW, ran) == TODAY
    assert rows[0].status == co.MISSED
    co.end_pause(plan, rows, TODAY + timedelta(days=4), NOW)
    assert co.pauses_of(plan) == ((TODAY, TODAY + timedelta(days=3)),) and rows[1].status == co.PLANNED


def test_what_a_pause_refuses():
    for first, last in ((TODAY - timedelta(days=1), TODAY), (TODAY, TODAY - timedelta(days=1)),
                        (TODAY, TODAY + timedelta(days=cp.PAUSE_MAX))):
        with pytest.raises(co.Invalid):
            co.set_pause(_of(), [], first, last, TODAY, NOW)
    assert co.pauses_of(_of({"pauses": [{"from": "x"}, {}]})) == ()


# ── « Plus court », « Plus facile », « À emporter » (pure) ──────────────────

def test_shorter_keeps_the_intensity_and_easier_drops_it():
    kind, minutes, structure = cp.quality_session("intervalles", 7)
    got = cp.alternates(kind, minutes, {**structure, "climb": 300})
    k, m, s = got[cp.COURT]
    assert k == kind and m <= minutes - cp.SHORT_STEP and s["climb"] < 300
    assert (s["steps"][1]["level"], s["steps"][1]["effort"]) == (4, 3) and 4 <= s["steps"][1]["reps"] < 7
    assert sum(cp.quality_session("intervalles", s["steps"][1]["reps"])[1:2]) == m
    assert got[cp.FACILE][:2] == (cp.FOOTING, minutes) and cp.hard_minutes(got[cp.FACILE][2]) == 0
    assert cp.alternates(cp.LONG, 120, cp.steady(120, 2)) == {cp.COURT: (cp.LONG, 85, cp.steady(85, 2))}
    assert cp.alternates(cp.RECUP, 30, cp.steady(30, 1)) == {}, "nothing shorter than 30 min"
    assert cp.alternates(cp.RACE, 240, cp.steady(240, 3, "course")) == {}
    ride = cp.default_structure(cp.QUALITY, 90, cp.BIKE)
    assert all(cp.is_bike(x[2]) for x in cp.alternates(cp.QUALITY, 90, ride).values())


def test_a_long_session_says_what_to_eat():
    said = [screen.carry(_row(TODAY, minutes=m, kind=cp.LONG)) for m in (85, 90, 120, 180)]
    assert said[0] is None and all(f"{g}" in s for g, s in zip((30, 60, 90), said[1:]))
    assert screen.carry(_row(TODAY, minutes=240, kind=cp.RACE)) is None
    drawn = [screen.fuel(_row(TODAY, minutes=m, kind=cp.LONG)) for m in (85, 90, 120, 180)]
    assert drawn[0] is None and [(d["value"], d["gels"]) for d in drawn[1:]] == [("30", 1), ("60", 2), ("90", 3)]


def test_sessions_are_drawn_on_the_longest_ones_scale():
    long, short = screen.drawn([(cp.LONG, 120, cp.steady(120, 2)), (cp.FOOTING, 60, cp.steady(60, 2))])
    assert (long["w"], short["w"], short["dur"]) == (100, 50, "1h00") and long["graph"]["blocks"]


def test_the_weeks_around_this_one():
    bars = [{"current": i == 6, "h": 10 * (i + 1), "done": 20 if i <= 6 else None, "cls": "base", "i": i} for i in range(12)]
    got = screen.around(bars)
    assert [b["i"] for b in got] == [2, 3, 4, 5, 6, 7, 8] and max(b["h"] for b in got) == 100
    assert screen.around([{**b, "current": False} for b in bars]) == []


# ── the page ────────────────────────────────────────────────────────────────

async def test_pause_and_resume_from_the_calendar(client, people, db_session, clock):  # noqa: F811
    a = people.athlete
    await _plan(client, db_session, a)
    rows = await _rows(db_session, a)
    count = len([r for r in rows if r.status == co.PLANNED])
    page = await client.post("/coaching/pause", data={"days": "7"}, headers=HTMX)
    assert page.status_code == 200 and "En pause" in page.text and "Je reprends" in page.text
    today = (await co.clock(db_session, a)).today
    held = [r for r in await _rows(db_session, a) if r.status == co.PLANNED
            and today <= r.day < today + timedelta(days=7)]
    assert not held
    assert "Faire une pause" not in page.text, "one pause at a time: its line changes it"
    refused = await client.post("/coaching/pause", data={"day": today.isoformat()}, headers=HTMX)
    assert "Choisis le jour où tu reprends." in refused.text
    page = await client.post("/coaching/pause/stop", headers=HTMX)
    assert "En pause" not in page.text and "Faire une pause" in page.text
    assert len([r for r in await _rows(db_session, a) if r.status == co.PLANNED]) == count


async def test_one_tap_changes_a_session_and_gives_it_back(client, people, db_session, clock):  # noqa: F811
    a = people.athlete
    await _plan(client, db_session, a)
    row = next(r for r in await _rows(db_session, a) if cp.COURT in cp.alternates(r.kind, r.minutes, r.structure)
               and r.status == co.PLANNED)
    was, sid = (row.kind, row.minutes, row.structure), row.id
    assert (await client.post(f"/coaching/sessions/{sid}/quick", data={"value": "court"},
                              headers=HTMX)).status_code == 200
    row = next(r for r in await _rows(db_session, a) if r.id == sid)
    assert row.minutes < was[1] and row.pinned
    page = await client.post(f"/coaching/sessions/{sid}/quick", data={"value": "origine"}, headers=HTMX)
    row = next(r for r in await _rows(db_session, a) if r.id == sid)
    assert (row.kind, row.minutes, row.structure) == was and not row.pinned and "Plus court" in page.text
    bad = await client.post(f"/coaching/sessions/{sid}/quick", data={"value": "origine"}, headers=HTMX)
    assert "déjà celle du plan" in bad.text
