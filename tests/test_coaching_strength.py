"""« Renforcement » (docs/coaching.md): where the sessions go, what they hold, and what the athlete says of them."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models.activity import Activity
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import strength as sg
from tests.test_coaching import HTMX, _plan, beta, people  # noqa: F401
from tests.test_coaching_start import MONDAY, clock  # noqa: F401

START = date(2026, 9, 28)
TODAY = date(2026, 10, 26)
GOAL = cp.Goal(date(2027, 3, 14), 240, trail=True, climb_rate=300)
INP = cp.Inputs((1, 3, 5, 6), 6, 240, START, GOAL)


def _rows(inp=INP, today=TODAY):
    return [SimpleNamespace(day=s.day, kind=s.kind, status="planned") for w in cp.build(inp, today) for s in w.sessions]


def _days(inp=INP, today=TODAY, fixed=None, **kw):
    return sg.days_of(SimpleNamespace(fixed=fixed), _rows(inp, today), inp, today, **kw)


@pytest.mark.parametrize("days", [(1, 6), (1, 3, 6), (1, 3, 5, 6), (0, 1, 3, 4, 6), (0, 1, 2, 3, 4, 6)])
def test_never_before_a_hard_day_nor_on_a_long_one_and_48_h_apart(days):
    inp = replace(INP, days=days)
    kinds: dict = {}
    for r in _rows(inp):
        kinds.setdefault(r.day, set()).add(r.kind)
    got = sorted(_days(inp))
    assert got
    for d in got:
        assert d.weekday() in days, "never a rest day taken"
        assert not kinds.get(d, set()) & {cp.LONG, cp.RACE}
        assert not kinds.get(d + timedelta(days=1), set()) & cp.HARD
    assert all((b - a).days >= 2 for a, b in zip(got, got[1:]))


def test_two_a_week_then_one_then_none_before_the_race():
    got = _days()
    per: dict = {}
    for d in got:
        per[cp.monday_of(d)] = per.get(cp.monday_of(d), 0) + 1
    for monday, n in per.items():
        assert n <= (2 if cp.phase_of(monday, INP) == "base" else 1)
    assert 2 in per.values() and 1 in per.values()
    assert max(got) < GOAL.race_day - timedelta(days=sg.CLEAR)


def test_none_on_the_light_days_around_a_race_on_the_way():
    rows, first = _rows(INP), min(_days())
    rows.append(SimpleNamespace(day=first + timedelta(days=1), kind=cp.QUALITY, status="planned",
                                structure={"key": cp.EVENT_KEY, "race": True, "autour": [2, 5]}))
    got = sg.days_of(SimpleNamespace(fixed=None), rows, INP, TODAY)
    assert got and not [d for d in got if first - timedelta(days=1) <= d <= first + timedelta(days=6)]


def test_a_session_put_off_goes_to_another_day_and_one_done_counts():
    first = min(_days())
    fixed = {"strength": {"skip": [first.isoformat()]}}
    assert first not in _days(fixed=fixed)
    done = _days(fixed={"strength": {"done": [TODAY.isoformat()]}})
    assert done[TODAY].status == sg.DONE
    assert sum(1 for d in done if d < TODAY + timedelta(days=7)) <= 2


def test_one_not_ticked_can_still_be_and_the_week_makes_room():
    first = min(_days())
    today = first + timedelta(days=1)
    assert first not in _days(today=today), "never done one: no reproach"
    later = _days(today=today, fixed={"strength": {"done": [START.isoformat()]}})
    assert later[first].status == sg.OPEN
    assert not [d for d, x in _days(today=TODAY + timedelta(days=7)).items() if d < TODAY + timedelta(days=7)]


def test_unavailable_days_and_the_week_after_a_long_pause():
    first = min(_days())
    assert first not in _days(away=frozenset({first}))
    pause = (TODAY, TODAY + timedelta(days=6))
    back = _days(replace(INP, pauses=(pause,)), away=frozenset(TODAY + timedelta(days=i) for i in range(7)))
    week = [d for d in back if TODAY + timedelta(days=7) <= d < TODAY + timedelta(days=14)]
    assert len(week) == 1 and min(back) > pause[1]


def test_off_keeps_only_what_was_done():
    fixed = {"strength": {"off": True, "done": [START.isoformat()]}}
    assert list(_days(fixed=fixed)) == [START]


def test_the_first_ones_are_lighter_without_jumps():
    got = [x for _, x in sorted(_days().items())]
    assert [x.light for x in got[:5]] == [True] * 4 + [False]
    assert "hop" not in [e["key"] for e in sg.session(True)]
    assert [e["key"] for e in sg.session(False)] == ["hop", "squat", "hinge", "calf"]
    assert "hop" not in [e["key"] for e in sg.session(False, bike=True)]


def test_the_plan_writes_the_progression_and_the_place_is_the_athletes():
    """Owner, 26 Dec 2026: two sets, three, then heavy, as the sessions done add up; « en salle » the squat takes a
    bar; a trail race adds the slow step-down, a ride never jumps nor steps down."""
    assert [sg.stage_of(n) for n in (0, 3, 4, 11, 12, 40)] == [0, 0, 1, 1, 2, 2]
    done = [(TODAY - timedelta(days=2 * i + 1)).isoformat() for i in range(12)]
    nxt = min((x for x in _days(fixed={"strength": {"done": done}}).values() if x.status == sg.PLANNED),
              key=lambda x: x.day)
    assert (nxt.stage, nxt.light, nxt.minutes) == (2, False, 30)
    gym = min((x for x in _days(fixed={"strength": {"done": done, "gym": True}}).values() if x.status == sg.PLANNED),
              key=lambda x: x.day)
    assert gym.minutes == sg.GYM_MINUTES
    home = {e["key"]: e for e in sg.session(False, stage=2)}
    assert home["squat"]["name"] == "Fente sur place" and home["squat"]["dose"] == "3 × 6 par jambe" and home["squat"]["heavy"]
    assert home["hop"]["dose"] == "3 × 5 par jambe" and not home["hop"]["heavy"]
    bar = {e["key"]: e for e in sg.session(False, stage=2, gym=True)}
    assert (bar["squat"]["name"], bar["squat"]["figure"], bar["squat"]["dose"]) == ("Squat avec barre", "squat", "3 × 5")
    assert {e["key"]: e for e in sg.session(True, gym=True)}["squat"]["dose"] == "2 × 8"
    trail = sg.session(False, weak=[{"key": "side"}], stage=1, downhill=True)
    assert [e["key"] for e in trail] == ["hop", "squat", "hinge", "calf", "down"], "five at most"
    assert trail[-1]["dose"] == "2 × 6 par jambe" and trail[-1]["figure"] == "stepdown"
    assert [e["key"] for e in sg.session(False, bike=True, downhill=True)] == ["squat", "hinge", "calf"]
    assert sg.progress(2) == {"n": 3, "of": 3, "word": "3 séries, lourd"} and "7 ou 8" in sg.load_line(2)
    plan = SimpleNamespace(fixed={"strength": {"done": ["2026-10-26"]}})
    sg.place(plan, True)
    assert sg.in_gym(plan) and sg.said(plan)["done"]
    sg.place(plan, False)
    assert plan.fixed == {"strength": {"done": ["2026-10-26"]}}


def test_a_weak_point_is_marked_or_added():
    got = sg.session(True, weak=[{"key": "calf"}, {"key": "side"}, {"key": "back"}])
    assert [e["key"] for e in got if e["weak"]] == ["calf", "side"], "one more at most"


def test_the_other_constraints_keep_the_ticks():
    plan = SimpleNamespace(fixed={"off": ["2026-11-03"], "strength": {"done": ["2026-10-26"]}})
    assert co.fixed_state((), plan) == plan.fixed
    sg.turn(plan, False)
    assert sg.is_off(plan) and plan.fixed["off"] and sg.said(plan)["done"]
    sg.turn(plan, True)
    assert plan.fixed == {"off": ["2026-11-03"], "strength": {"done": ["2026-10-26"]}}


async def test_the_page_shows_ticks_and_removes_it(client, db_session, people, clock):  # noqa: F811
    await _plan(client, db_session, people.athlete)
    ath = client
    page = (await ath.get("/coaching")).text
    assert "is-strength" in page
    plan = await co.get_plan(db_session, people.athlete.id)
    state = await co.sync(db_session, plan, people.athlete, watch=False)
    first = min(sg.of_state(state))
    part = (await ath.get(f"/coaching?jour={first.isoformat()}")).text
    assert "Fente sur place" in part and "Retirer de mon plan" in part
    today = state.clock.today
    r = await ath.post("/coaching/renfo", data={"value": "done", "day": today.isoformat()}, headers=HTMX)
    assert r.status_code == 200
    await db_session.refresh(plan)
    assert sg.said(plan)["done"] == [today.isoformat()]
    late = await ath.post("/coaching/renfo", data={"value": "done", "day": (today + timedelta(days=3)).isoformat()},
                          headers=HTMX)
    assert "le jour même" in late.text
    assert (await ath.post("/coaching/renfo", data={"value": "zzz", "day": today.isoformat()})).status_code == 404
    # « En salle »: the squat takes a bar, and back
    day = min(d for d, x in sg.of_state(await co.sync(db_session, plan, people.athlete, watch=False)).items()
              if x.status == sg.PLANNED).isoformat()
    in_gym = (await ath.post("/coaching/renfo", data={"value": "gym", "day": day}, headers=HTMX)).text
    assert "Squat avec barre" in in_gym and 'value="gym" id="coach-renfo-gym" aria-pressed="true"' in in_gym
    assert "Descente de marche lente" not in in_gym, "no trail race ahead"
    at_home = (await ath.post("/coaching/renfo", data={"value": "home", "day": day}, headers=HTMX)).text
    assert "Squat avec barre" not in at_home and "Fente sur place" in at_home
    off = (await ath.post("/coaching/renfo", data={"value": "off", "day": today.isoformat()}, headers=HTMX)).text
    assert "Remettre le renforcement" in off


async def test_a_recorded_session_ticks_itself(db_session, people, clock):  # noqa: F811
    db_session.add(Activity(user_id=people.athlete.id, name="Muscu", sport_type="WeightTraining", distance=0,
                            moving_time=1800, elapsed_time=2400, total_elevation_gain=0, raw_data={},
                            start_date=datetime.combine(MONDAY, datetime.min.time(), timezone.utc)
                            + timedelta(hours=9)))
    await db_session.flush()
    assert await sg.recorded(db_session, people.athlete.id, MONDAY, timezone.utc) == {MONDAY: 40}
