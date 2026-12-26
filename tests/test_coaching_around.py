"""The week written around the events the athlete comes to (docs/coaching.md › « Les événements »): the rules
(coaching_around, pure), then the plan and the calendar feed of a real account."""
import itertools
import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models.coaching import CoachingSession
from app.models.event import Event, EventMember
from app.models.route import Route
from app.models.user import User
from app.services import coaching as co
from app.services import coaching_around as around
from app.services import coaching_events as ce
from app.services import coaching_ics as ics
from app.services import coaching_plan as cp
from app.services import events as ev
from tests.test_mobile import login

MON = date(2026, 12, 28)
TUE, WED, THU, FRI, SAT, SUN = (MON + timedelta(days=i) for i in range(1, 7))
DAYS = (1, 2, 4, 5, 6)  # Tuesday, Wednesday, Friday, Saturday, Sunday


def inputs(*occasions, **more):
    values = {"days": DAYS, "long_day": 6, "base": 300, "start_monday": MON - timedelta(weeks=4),
              "recent": ((MON - timedelta(days=1), 120),), "intent": cp.PROGRESSER, "level": "regulier",
              "occasions": occasions}
    return cp.Inputs(**{**values, **more})


def outing(day, minutes=None, kind="sortie", known=MON, event=1, **more):
    return cp.Occasion(event, kind, day, known, minutes, **more)


def week(inp, monday=MON):
    return {s.day: s for w in cp.build(inp, MON) if w.monday == monday for s in w.sessions}


def total(days):
    return sum(s.minutes for s in days.values() if s.kind != cp.RACE)


def test_without_an_event_the_plan_is_the_same():
    assert cp.build(inputs(), MON) == cp.build(inputs(outing(MON + timedelta(days=400), 90)), MON)


def test_a_long_outing_replaces_the_long_run():
    before, after = week(inputs()), week(inputs(outing(SAT, 120)))
    assert before[SUN].kind == cp.LONG and before[SAT].kind in (cp.RECUP, cp.FOOTING)
    assert after[SAT].kind == cp.LONG and cp.is_event(after[SAT].structure) and after[SAT].minutes == 120
    assert "sortie longue" in after[SAT].structure["text"]
    assert after[SUN].kind == cp.RECUP, "Saturday's easy session takes Sunday, after the long outing"
    assert [s.kind for s in after.values()].count(cp.LONG) == 1
    assert total(after) <= max(total(before), total(before) - before[SUN].minutes + 120)
    assert len(after) == len(before)


def test_a_short_outing_on_the_long_run_s_day_sends_the_long_run_to_another_day():
    before, after = week(inputs()), week(inputs(outing(SUN, 45)))
    assert after[SUN].kind == cp.FOOTING and after[SUN].minutes == 45
    longs = [d for d, s in after.items() if s.kind == cp.LONG]
    assert longs == [SAT] and after[SAT].minutes == before[SUN].minutes


def test_an_outing_without_a_distance_takes_the_day_s_session():
    before = week(inputs())
    after = week(inputs(outing(SUN)))
    assert after[SUN].kind == cp.LONG and after[SUN].minutes == before[SUN].minutes
    assert {d: s for d, s in after.items() if d != SUN} == {d: s for d, s in before.items() if d != SUN}


def test_a_race_is_the_quality_session():
    after = week(inputs(outing(SAT, 60, kind="course")))
    assert after[SAT].kind == cp.QUALITY and cp.title(after[SAT].kind, after[SAT].structure) == "Course"
    assert cp.hard_minutes(after[SAT].structure) == 60
    assert [d for d, s in after.items() if s.kind in (cp.QUALITY, cp.HILLS)] == [SAT]
    assert after.get(SUN) is None or after[SUN].kind not in cp.HARD


def test_a_camp_keeps_its_days():
    after = week(inputs(outing(FRI, kind="stage", end=SUN)))
    assert not {FRI, SAT, SUN} & set(after)
    assert after and all(s.kind not in cp.HARD for d, s in after.items() if d == THU)


def test_a_day_off_stays_a_day_off():
    before, after = week(inputs()), week(inputs(outing(THU, 45)))
    assert THU not in before and THU in after and len(after) == len(before)


def test_nothing_changes_before_the_day_it_was_accepted():
    before, after = week(inputs()), week(inputs(outing(SAT, 120, known=FRI)))
    assert {d: s for d, s in after.items() if d < FRI} == {d: s for d, s in before.items() if d < FRI}
    late = week(inputs(outing(WED, 120, known=THU)))
    assert late == before, "accepted after the day: lived already"


def test_the_race_and_the_fixed_session_stay():
    goal = cp.Goal(SUN, 120, trail=False, time_kind="objectif")
    after = week(inputs(outing(SUN, 120, kind="course"), goal=goal))
    assert after[SUN].kind == cp.RACE
    fixed = (cp.Fixed(2, 75),)
    after = week(inputs(outing(TUE, 120), fixed=fixed))
    assert cp.is_weekly(after[WED].structure) and after[WED].kind in cp.HARD


def test_a_ride_in_a_running_plan_is_no_long_run():
    before, after = week(inputs()), week(inputs(outing(SAT, 180, sport=cp.BIKE)))
    assert after[SAT].structure["sport"] == cp.BIKE and after[SAT].kind == cp.FOOTING
    assert after[SUN].kind == cp.LONG and after[SUN].minutes == before[SUN].minutes


def test_an_outing_longer_than_usual_says_so():
    after = week(inputs(outing(SAT, 240)))
    assert around.SPIKE_NOTE in after[SAT].structure["text"] and after[SAT].minutes == 240
    assert around.SPIKE_NOTE not in week(inputs(outing(SAT, 100)))[SAT].structure["text"]


@pytest.mark.parametrize("days", [(1, 6), (1, 3, 6), DAYS, (0, 1, 2, 3, 4, 5)])
def test_never_a_hard_session_of_the_plan_beside_an_event(days):
    """Every weekday, length, kind and day of acceptance: no crash, one event session, the hard days apart, never
    more days than the week had (but the event's own), no session under 30 min."""
    long_day = days[-1]
    base_inp = inputs(days=days, long_day=long_day)
    for weeks, i, minutes, kind, k in itertools.product((0, 1, 2), range(7), (None, 45, 90, 150, 300),
                                                        ("sortie", "course", "stage"), (-3, 0, 2)):
        monday = MON + timedelta(weeks=weeks)
        day = monday + timedelta(days=i)
        known = monday + timedelta(days=k)
        o = outing(day, minutes, kind, known)
        before = week(base_inp, monday)
        after = week(inputs(o, days=days, long_day=long_day), monday)
        assert all(s.minutes >= cp.MIN_SESSION for s in after.values())
        assert {d: s for d, s in after.items() if d < known} == {d: s for d, s in before.items() if d < known}
        if day < known:
            continue
        if kind == "stage":
            assert day not in after
            hard = {day}
        else:
            assert cp.is_event(after[day].structure)
            left = [s for d, s in after.items() if d >= known and d != day and s.kind in (cp.FOOTING, cp.RECUP)]
            assert len(after) <= len(before) or (len(after) == len(before) + 1 and not left)
            hard = {day} if after[day].kind in cp.HARD else set()
        for d, s in after.items():
            if s.kind in cp.HARD and d >= known and d != day:
                assert not {d - timedelta(days=1), d + timedelta(days=1)} & hard, (days, o, after)


def test_expected_minutes():
    assert ce.expected_minutes(None, 300, cp.RUN, 9) is None
    assert ce.expected_minutes(18, 0, cp.RUN, 9) == 120
    assert ce.expected_minutes(16, 200, cp.RUN, 9) == 120, "100 m of climb: one km more"
    assert ce.expected_minutes(22, 0, cp.RUN, None) == 120
    assert ce.expected_minutes(50, 0, cp.BIKE, None) == 120


# ── a real account ──────────────────────────────────────────────────────────

async def _account(db):
    user = User(email="e@x.fr", email_verified=True, firstname="Eva", lastname="Martin")
    db.add(user)
    await db.flush()
    c = await co.clock(db, user)
    plan, state = await _plan(db, user, c)
    return user, c, plan, state


async def _plan(db, user, c):
    await co.save_plan(db, user, c, route_id=None, days=list(DAYS), long_day=6, base=300, intent=cp.PROGRESSER)
    plan = await co.get_plan(db, user.id)
    return plan, await co.sync(db, plan, user)


async def _event(db, user, day, **more):
    values = {"kind": "sortie", "title": "Crêtes, à plusieurs; Annecy", "starts_on": day, "start_min": 540,
              "ends_on": None, "place": "Parking du lac", "details": "Café après", "distance_km": 22.0, "climb_m": 0,
              "pace": "", "capacity": None, "route_id": None, **more}
    return await ev.create(db, user, values, datetime.now(timezone.utc))


async def _rows(db, day):
    return (await db.scalars(select(CoachingSession).where(CoachingSession.day == day,
                                                           CoachingSession.status != co.CANCELLED))).all()


async def test_the_plan_and_the_feed_follow_the_answer(client, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    user, c, plan, state = await _account(db_session)
    saturday = cp.monday_of(c.today) + timedelta(days=12)  # next week's
    sunday = saturday + timedelta(days=1)
    planned = {r.day: (r.kind, r.minutes) for r in state.rows}
    assert planned[sunday][0] == cp.LONG
    event = await _event(db_session, user, saturday)
    await co.sync(db_session, plan, user)
    row, = await _rows(db_session, saturday)
    assert row.kind == cp.LONG and row.minutes == 120 and row.slot_min == 540 and cp.is_event(row.structure)
    assert all(r.kind != cp.LONG for r in await _rows(db_session, sunday))
    seq = row.seq
    await co.sync(db_session, plan, user)
    assert row.seq == seq, "a second reading writes nothing"
    for change in (lambda: co.edit(row, c.now, kind=cp.FOOTING, minutes=30, origin="athlete"),
                   lambda: co.move(state.rows, row, sunday, c.today, c.now, "athlete")):
        with pytest.raises(co.Invalid):
            change()

    login(client, user)
    page = (await client.get(f"/coaching?jour={saturday.isoformat()}")).text
    assert "Compte comme ta sortie longue de la semaine." in page and f'id="coach-event-{event.id}"' in page
    assert f'id="coach-move-{row.id}"' not in page and f'id="coach-edit-{row.id}"' not in page
    assert row.structure["name"] == event.title and "is-event" in page
    assert "pf-cal-event is-" not in page and "pf-cal-evline" not in page, "one block: the event is the session"

    token = co.new_feed_token(plan)
    await db_session.flush()
    raw = (await client.get(f"/coaching/cal/{token}.ics")).text
    feed = raw.replace("\r\n ", "")
    assert all(len(line.encode()) <= 75 for line in raw.split("\r\n"))
    block = re.search(rf"BEGIN:VEVENT\r\nUID:evenement-{event.id}@.*?END:VEVENT", feed, re.S)[0]
    assert "SUMMARY:Crêtes\\, à plusieurs\\; Annecy" in block and "LOCATION:Parking du lac" in block
    assert "STATUS:CONFIRMED" in block and "TRANSP" not in block
    start, end = (datetime.strptime(re.search(rf"{k}:(\w+)Z", block)[1], "%Y%m%dT%H%M%S") for k in ("DTSTART", "DTEND"))
    assert end - start == timedelta(minutes=120)
    assert start.replace(tzinfo=timezone.utc).astimezone(c.zone).hour == 9
    assert f"UID:coaching-{row.id}@" not in feed, "the outing is written once"

    member = await db_session.scalar(select(EventMember).where(EventMember.event_id == event.id))
    await ev.answer(db_session, event, member, "peutetre", c.now)
    await co.sync(db_session, plan, user)
    back = {r.day: (r.kind, r.minutes) for r in await co.sessions_of(db_session, plan)}
    assert back == planned, "« Peut-être »: the plan is what it was"
    page = (await client.get(f"/coaching?jour={saturday.isoformat()}")).text
    assert "pf-cal-event is-sortie is-maybe" in page, "an event the plan does not count keeps its own line"
    assert (await _rows(db_session, saturday))[0].slot_min is None
    feed = (await client.get(f"/coaching/cal/{token}.ics")).text.replace("\r\n ", "")
    assert "SUMMARY:Peut-être : Crêtes" in feed and "STATUS:TENTATIVE" in feed

    await ev.answer(db_session, event, member, "non", c.now)
    assert "evenement-" not in (await client.get(f"/coaching/cal/{token}.ics")).text
    await ev.answer(db_session, event, member, "oui", c.now)
    event.cancelled_at = c.now
    await db_session.flush()
    await co.sync(db_session, plan, user)
    assert {r.day: (r.kind, r.minutes) for r in await co.sessions_of(db_session, plan)} == planned
    assert "evenement-" not in (await client.get(f"/coaching/cal/{token}.ics")).text


async def test_an_accepted_race_keeps_its_name_and_has_no_race_plan(client, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    user, c, plan, _ = await _account(db_session)
    saturday = cp.monday_of(c.today) + timedelta(days=12)
    event = await _event(db_session, user, saturday, kind="course")
    await co.sync(db_session, plan, user)
    row, = await _rows(db_session, saturday)
    assert cp.race_name(row.structure) == event.title
    login(client, user)
    page = (await client.get(f"/coaching?jour={saturday.isoformat()}")).text
    assert f'id="coach-event-{event.id}"' in page and "pf-cal-event is-" not in page
    assert "/simulator/routes/None" not in page


async def test_a_camp_in_the_feed_and_the_page(client, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    user, c, plan, _ = await _account(db_session)
    friday = cp.monday_of(c.today) + timedelta(days=11)
    event = await _event(db_session, user, friday, kind="stage", ends_on=friday + timedelta(days=2), distance_km=None)
    await co.sync(db_session, plan, user)
    for i in range(3):
        assert not await _rows(db_session, friday + timedelta(days=i))
    login(client, user)
    page = (await client.get(f"/coaching?jour={friday.isoformat()}")).text
    assert "Rien de prévu ce jour" not in page and "Crêtes" in page
    items = await ce.for_feed(db_session, user.id, c.today)
    text = ics.render([], c.today, host="h", zone=c.zone, events=items)
    assert f"DTSTART;VALUE=DATE:{friday:%Y%m%d}" in text
    assert f"DTEND;VALUE=DATE:{friday + timedelta(days=3):%Y%m%d}" in text and "TRANSP:TRANSPARENT" in text
    assert event.id and (await db_session.scalar(select(Event.id))) == event.id


# ── the races on the way (docs/coaching.md › « Les courses de préparation ») ──

def race(day, minutes, **more):
    return outing(day, minutes, "course", event=-7, route=7, name="Semi des Lacs", sport=cp.RUN, **more)


@pytest.mark.parametrize("minutes, sport, expected", [(60, None, (2, 2)), (150, None, (2, 2)), (151, None, (3, 5)),
                                                      (300, None, (3, 5)), (420, None, (6, 9)), (None, None, (2, 2)),
                                                      (420, cp.BIKE, (2, 2))])
def test_the_light_days_follow_the_race_s_time(minutes, sport, expected):
    assert around.ease_days(outing(SUN, minutes, "course", sport=sport), minutes) == expected


@pytest.mark.parametrize("days", [(1, 6), DAYS, (0, 1, 2, 3, 4, 5)])
@pytest.mark.parametrize("minutes", [60, 240, 420])
def test_the_days_around_a_race_are_light_across_the_weeks(days, minutes):
    """Every weekday: no hard session of the plan on the light days, none longer than it was, the other weeks as they
    were, never a session under 30 min."""
    base = inputs(days=days, long_day=days[-1])
    for i in range(7):
        day = MON + timedelta(weeks=2, days=i)
        o = race(day, minutes)
        before, after = around.ease_days(o, minutes)
        was = {s.day: s for w in cp.build(base, MON) for s in w.sessions}
        easy = max([cp.FORM_FOOTING_CAP] + [s.minutes for s in was.values() if s.kind in (cp.FOOTING, cp.RECUP)])
        now = {s.day: s for w in cp.build(inputs(o, days=days, long_day=days[-1]), MON) for s in w.sessions}
        assert now[day].structure["route"] == 7 and now[day].structure["autour"] == [before, after]
        for k in range(-before, after + 1):
            s = now.get(day + timedelta(days=k))
            if k and s is not None:
                assert s.kind in (cp.FOOTING, cp.RECUP) and s.minutes >= cp.MIN_SESSION
                assert s.minutes <= max(cp.MIN_SESSION, cp.round5(0.7 * easy))
                assert cp.eased(s.structure)["side"] == ("avant" if k < 0 else "apres")
        assert {d: s for d, s in now.items() if d < cp.monday_of(day - timedelta(days=before))} == {
            d: s for d, s in was.items() if d < cp.monday_of(day - timedelta(days=before))}


def test_a_weekly_session_and_the_plan_s_race_keep_their_place_around_a_race():
    after = week(inputs(race(FRI, 60), fixed=(cp.Fixed(2, 75, "Club"),)))
    assert cp.is_weekly(after[WED].structure) and after[WED].minutes == 75
    goal = cp.Goal(SUN, 120, trail=False, time_kind="objectif")
    assert week(inputs(race(FRI, 60), goal=goal))[SUN].kind == cp.RACE


def test_the_weeks_a_race_lightens():
    assert around.race_weeks([race(SUN, 60)]) == {MON, MON + timedelta(weeks=1)}
    assert around.race_weeks([outing(SUN, 60)]) == set()
    assert around.race_weeks([race(WED, 60, known=THU)]) == set()


async def _route(db, user, day, **more):
    values = {"name": "Semi des Lacs", "sport_type": "trail", "total_distance_km": 21.0, "total_elevation_gain": 400,
              "race_date": day.isoformat(), "start_hour": 9, "start_minute": 30, "target_time_s": 9000,
              "created_at": datetime.now(timezone.utc) - timedelta(days=30), **more}
    route = Route(user_id=user.id, **values)
    db.add(route)
    await db.flush()
    return route


async def test_a_dated_race_before_the_goal_writes_the_plan(client, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    user, c, plan, state = await _account(db_session)
    planned = {r.day: (r.kind, r.minutes) for r in state.rows}
    sunday = cp.monday_of(c.today) + timedelta(days=13)
    route = await _route(db_session, user, sunday)
    await co.sync(db_session, plan, user)
    row, = await _rows(db_session, sunday)
    assert (row.minutes, row.slot_min, row.structure["route"]) == (150, 570, route.id)
    seq = row.seq
    await co.sync(db_session, plan, user)
    assert row.seq == seq, "a second reading writes nothing"

    login(client, user)
    page = (await client.get(f"/coaching?jour={sunday.isoformat()}")).text
    assert "Semi des Lacs" in page and f'href="/simulator/routes/{route.id}"' in page
    assert "2 jours légers avant" in page and "2 jours de récup après" in page and "<em aria-hidden" in page
    assert 'class="pf-cal-strip has-flags"' in page, "the strip keeps the room for its flags over its bars"
    eased = next(r for r in await co.sessions_of(db_session, plan) if (cp.eased(r.structure) or {}).get("side") == "avant")
    page = (await client.get(f"/coaching?jour={eased.day.isoformat()}")).text
    assert "Allégée avant Semi des Lacs" in page
    token = co.new_feed_token(plan)
    await db_session.flush()
    assert "SUMMARY:Semi des Lacs 2h30" in (await client.get(f"/coaching/cal/{token}.ics")).text

    route.race_date = None
    await db_session.flush()
    await co.sync(db_session, plan, user)
    assert {r.day: (r.kind, r.minutes) for r in await co.sessions_of(db_session, plan)} == planned


async def test_which_races_count(db_session):
    user, c, plan, _ = await _account(db_session)
    day = cp.monday_of(c.today) + timedelta(days=13)
    await _route(db_session, user, day)
    second = await _route(db_session, user, day)
    later = await _route(db_session, user, day + timedelta(days=20))

    async def read(goal=cp.Goal(), acts=None, start=None):
        found, _ = await ce.occasions(db_session, user.id, acts or {}, cp.RUN, c, c.today, goal, start)
        return [o.route for o in found]

    assert await read() == [second.id, later.id], "one a day, the last made"
    assert await read(cp.Goal(day + timedelta(days=20), 120, route_id=later.id)) == [second.id]
    assert await read(cp.Goal(day, 120, route_id=second.id)) == [], "never beside or after the plan's own race"
    event = await _event(db_session, user, day + timedelta(days=20), kind="course", route_id=later.id)
    assert await read() == [None, second.id], "an accepted event stands for its race"
    await db_session.delete(event)
    behind = await _route(db_session, user, c.today - timedelta(days=3))
    ran = SimpleNamespace(day=c.today - timedelta(days=3), minutes=200, km=20, dplus=0)
    other = SimpleNamespace(day=c.today - timedelta(days=5), minutes=40, km=7, dplus=0)
    assert behind.id in await read(acts={cp.RUN: [ran]})
    assert behind.id not in await read(acts={cp.RUN: [other]}), "not run: nothing to recover from"
    assert behind.id not in await read(acts={cp.RUN: [ran]}, start=c.today), "before the plan"
