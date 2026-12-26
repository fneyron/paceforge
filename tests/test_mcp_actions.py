"""What a linked assistant may change besides one session (services/mcp_actions, docs/mcp.md): the races, the plan's
settings, whole weeks, a pause, the paces, what was done, the profile and the tests — and what it may not without the
athlete's yes."""
import re
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.models.coaching import CoachingPlan, CoachingSession
from app.models.coros import CorosConnection
from app.models.lactate import LactateTest
from app.models.mcp import McpGrant
from app.models.muscles import MuscleTest
from app.models.route import Route
from app.models.user import User
from app.services import coaching as co
from app.services import coaching_pace, health_consent, mcp_actions, plan_pace, watch_targets
from app.services import coaching_plan as cp
from tests.test_api_v1 import athlete, login, other  # noqa: F401 (fixtures)
from tests.test_coaching import _as, _plan
from tests.test_mcp import _link, _on, _tool  # noqa: F401 (the switch, on)

async def _token(client, user, **more):
    _id, tokens = await _link(client, user, **more)
    return tokens["access_token"]


async def _ok(client, token, name, /, **args):
    out, refused = await _tool(client, token, name, **args)
    assert not refused, out
    return out


async def _no(client, db, user, token, name, /, **args):
    said, refused = await _tool(client, token, name, **args)
    assert refused, said
    await db.refresh(user)  # a refused call is rolled back
    return said


async def _live(db, user, first, last):
    return list((await db.scalars(select(CoachingSession).where(
        CoachingSession.user_id == user.id, CoachingSession.day.between(first, last),
        CoachingSession.status != co.CANCELLED).order_by(CoachingSession.day, CoachingSession.id)
        .execution_options(populate_existing=True))).all())


async def test_a_race_is_created_aimed_at_changed_and_deleted(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    day = same_today + timedelta(days=107)
    race = {"name": "Trail des Baronnies", "date": day.isoformat(), "sport": "trail", "distance_km": 42,
            "elevation_gain_m": 2100, "start_time": "07:30"}
    out = await _ok(client, token, "create_race", **race)
    assert out["race"] | race == out["race"] and "target_minutes" not in out["race"]
    assert "update_plan makes one" in out["plan"]
    again = await _ok(client, token, "create_race", **race)  # sent twice: one race
    assert again["race"]["id"] == out["race"]["id"]

    out = await _ok(client, token, "update_plan", goal="race", race_id=out["race"]["id"],
                    available_weekdays=["tuesday", "wednesday", "thursday", "saturday", "sunday"],
                    long_session_weekday="sunday", starting_weekly_minutes=300, peak_weekly_minutes=780)
    race_id = out["settings"]["race_id"]
    assert out["result"] == "plan created" and out["settings"]["goal"] == "race"
    assert out["settings"]["peak_weekly_minutes"] == 780 and len(out["weeks"]) >= 15
    assert any(w["light_week"] for w in out["weeks"])
    assert (await _ok(client, token, "get_training_plan"))["race"]["name"] == race["name"]

    out = await _ok(client, token, "create_race", name="10 km d'Annecy", sport="road", distance_km=10,
                    date=(same_today + timedelta(days=60)).isoformat(), target_minutes=37, aim_the_plan_at_it=True)
    road = out["race"]["id"]
    assert out["settings"]["race_id"] == road and out["race"]["target_minutes"] == 37
    assert out["settings"]["peak_weekly_minutes"] == 780  # the rest of the plan stays
    out = await _ok(client, token, "update_race", race_id=road, target_minutes=36, start_time="09:15")
    assert (out["race"]["target_minutes"], out["race"]["start_time"]) == (36, "09:15")
    kept = await db_session.get(Route, road, populate_existing=True)
    assert (kept.total_distance_km, kept.params_json["target_v"]) == (10, 2)
    out = await _ok(client, token, "update_race", race_id=road, distance_km=21.1, target_minutes=0)
    assert out["race"]["distance_km"] == 21.1 and "target_minutes" not in out["race"]

    said = await _no(client, db_session, athlete, token, "delete_race", race_id=race_id, confirmed_by_athlete=False)
    assert "Ask the athlete" in said
    out = await _ok(client, token, "delete_race", race_id=race_id, confirmed_by_athlete=True)
    assert out["result"] == "race deleted" and await db_session.scalar(select(func.count(Route.id))) == 1


async def test_a_race_with_its_course_keeps_its_distance(client, athlete, other, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    race = Route(user_id=athlete.id, name="UTMB", total_distance_km=171, total_elevation_gain=10000, sport_type="trail",
                 race_date=(same_today + timedelta(days=200)).isoformat(), course_json={"points": []})
    theirs = Route(user_id=other.id, name="À eux", total_distance_km=10, sport_type="road")
    db_session.add_all([race, theirs])
    await db_session.commit()
    race_id, theirs_id = race.id, theirs.id
    said = await _no(client, db_session, athlete, token, "update_race", race_id=race_id, distance_km=100)
    assert "GPX" in said
    out = await _ok(client, token, "update_race", race_id=race_id, target_minutes=1800, name="UTMB 2027")
    assert out["race"]["name"] == "UTMB 2027" and out["race"]["distance_km"] == 171
    for name, more in (("update_race", {"name": "x"}), ("delete_race", {"confirmed_by_athlete": True})):
        assert "No such race" in await _no(client, db_session, athlete, token, name, race_id=theirs_id, **more)


async def test_the_plan_s_settings_change_and_are_said(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    said = await _no(client, db_session, athlete, token, "update_plan", goal="progress")
    assert "available_weekdays" in said
    plan = await _plan(client, db_session, athlete)
    monday = cp.monday_of(same_today) - timedelta(weeks=3)
    plan.start_monday = monday
    await db_session.commit()

    out = await _ok(client, token, "update_plan", available_weekdays=["monday", "wednesday", "friday", "saturday"],
                    long_session_weekday="saturday", weekday_max_minutes=75)
    s = out["settings"]
    assert (s["available_weekdays"], s["long_session_weekday"], s["weekday_max_minutes"]) == (
        ["monday", "wednesday", "friday", "saturday"], "saturday", 75)
    await db_session.refresh(plan)
    assert plan.start_monday == monday  # the days alone: the progress stays
    out = await _ok(client, token, "update_plan", starting_weekly_minutes=720, peak_weekly_minutes=780)
    assert (out["settings"]["starting_weekly_minutes"], out["settings"]["peak_weekly_minutes"]) == (720, 780)
    assert out["settings"]["weekday_max_minutes"] == 75
    for bad, words in (({"peak_weekly_minutes": 5000}, "peak_weekly_minutes"), ({"goal": "race"}, "race_id"),
                       ({"available_weekdays": ["monday"]}, "2 to 6"), ({"long_session_weekday": "sunday"}, "one of"),
                       ({"race_id": 999999}, "disponible"), ({}, "Say what")):
        assert words in await _no(client, db_session, athlete, token, "update_plan", **bad)

    out = await _ok(client, token, "set_weekly_session", weekday="wednesday", minutes=80, name="Club")
    assert out["settings"]["weekly_sessions"] == [
        {"weekday": "wednesday", "minutes": 80, "name": "Club", "written_by_the_plan": False}]
    out = await _ok(client, token, "set_weekly_session", weekday="wednesday", written_by_the_plan=True)
    assert out["settings"]["weekly_sessions"][0]["written_by_the_plan"] is True
    out = await _ok(client, token, "set_weekly_session", weekday="wednesday", remove=True)
    assert out["settings"]["weekly_sessions"] == []

    off = [(same_today + timedelta(days=n)).isoformat() for n in (3, 4)]
    assert (await _ok(client, token, "set_days_off", dates=off))["settings"]["days_off"] == off
    assert (await _ok(client, token, "set_days_off", dates=off[:1], available=True))["settings"]["days_off"] == off[1:]
    assert (await _ok(client, token, "set_strength", enabled=False))["settings"]["strength_sessions"] is False

    back = same_today + timedelta(days=10)
    out = await _ok(client, token, "pause_plan", resume_on=back.isoformat())
    assert out["settings"]["pause"]["resume_on"] == back.isoformat()
    assert not [r for r in await _live(db_session, athlete, same_today, back - timedelta(days=1))]
    assert "pause" not in (await _ok(client, token, "resume_plan"))["settings"]
    assert "No pause" in await _no(client, db_session, athlete, token, "resume_plan")


async def test_whole_weeks_are_written_at_once_and_given_back(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    first = cp.monday_of(same_today) + timedelta(weeks=1)
    last = first + timedelta(days=13)
    before = [(r.day, r.kind, r.minutes) for r in await _live(db_session, athlete, first, last)]
    beyond = last + timedelta(days=1), last + timedelta(days=7)
    after = [(r.day, r.id) for r in await _live(db_session, athlete, *beyond)]
    span = {"replace_from": first.isoformat(), "replace_to": last.isoformat()}
    typical = [{"date": (first + timedelta(days=7 * w + d)).isoformat(), **what} for w in (0, 1) for d, what in (
        (1, {"kind": "easy", "minutes": 60, "pace_s_per_km": 300}),
        (3, {"kind": "quality", "blocks": [{"repetitions": 3, "effort_s": 600, "recovery_s": 120,
                                            "intensity": "threshold"}]}),
        (4, {"kind": "easy", "minutes": 90, "sport": "cycling"}),
        (6, {"kind": "long", "minutes": 150 - 60 * w}))]
    out = await _ok(client, token, "write_sessions", sessions=typical, **span)
    assert out["written"] == 8 and out["replaced"] == len(before)
    rows = await _live(db_session, athlete, first, last)
    assert [r.day.isoformat() for r in rows] == [s["date"] for s in typical]
    assert all(r.pinned and r.origin == "athlete" for r in rows) and rows[0].structure["cible"]["pace"]
    assert rows[2].structure["sport"] == "velo" and len(out["weeks"]) == 2
    assert [(r.day, r.id) for r in await _live(db_session, athlete, *beyond)] == after
    again = await _ok(client, token, "write_sessions", sessions=typical, **span)  # the same: nothing doubles
    assert again["replaced"] == 8 and len(await _live(db_session, athlete, first, last)) == 8

    broken = [*typical[:2], {"date": typical[2]["date"], "kind": "long", "minutes": 5}]
    said = await _no(client, db_session, athlete, token, "write_sessions", sessions=broken, **span)
    assert said.startswith("sessions[2]") and len(await _live(db_session, athlete, first, last)) == 8
    aimed = [{"date": typical[0]["date"], "kind": "recovery", "minutes": 30, "intensity": "fast"}]
    assert "sessions[0]" in await _no(client, db_session, athlete, token, "write_sessions", sessions=aimed, **span)
    outside = [{"date": (last + timedelta(days=1)).isoformat(), "kind": "easy", "minutes": 30}]
    assert "within" in await _no(client, db_session, athlete, token, "write_sessions", sessions=outside, **span)
    assert len(await _live(db_session, athlete, first, last)) == 8

    await _ok(client, token, "write_sessions", sessions=[], **span)  # a span cleared stays so
    await _ok(client, token, "get_training_plan")
    assert await _live(db_session, athlete, first, last) == []
    out = await _ok(client, token, "restore_plan_sessions", **{"from": first.isoformat(), "to": last.isoformat()})
    assert [(r.day, r.kind, r.minutes) for r in await _live(db_session, athlete, first, last)] == before
    assert out["changed"] >= len(before)


async def test_what_is_not_the_plan_s_stays(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    day = same_today + timedelta(days=4)
    out = await _ok(client, token, "add_club_session", date=day.isoformat(), minutes=80, description="6 × 800 m")
    assert out["result"] == "club session added"
    out = await _ok(client, token, "write_sessions", sessions=[], replace_from=day.isoformat(),
                    replace_to=day.isoformat())
    assert out["replaced"] == 0 and len(out["left_as_they_are"]) == 1
    club_id = out["left_as_they_are"][0]["id"]
    assert (await _ok(client, token, "delete_session", session_id=club_id))["result"] == "deleted"
    assert not any(cp.is_club(r.structure) for r in await _live(db_session, athlete, day, day))


async def test_the_plan_s_own_session_is_removed_for_good(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    row = (await _live(db_session, athlete, same_today + timedelta(days=1), same_today + timedelta(days=8)))[0]
    await _ok(client, token, "delete_session", session_id=row.id)
    await _ok(client, token, "get_training_plan")
    assert not await _live(db_session, athlete, row.day, row.day)


async def test_a_session_done_is_told(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    out = await _ok(client, token, "add_session", date=same_today.isoformat(), kind="easy", minutes=40)
    sid = out["session"]["id"]
    out = await _ok(client, token, "record_session", session_id=sid, status="done", minutes=35, effort_felt_1_to_5=2,
                    note="Main bandée")
    s = out["session"]
    assert (s["status"], s["done_minutes"], s["effort_felt_1_to_5"]) == ("done", 35, 2)
    assert s["athlete_note"] == "Main bandée"
    out = await _ok(client, token, "record_session", session_id=sid, status="missed")
    assert out["session"]["status"] == "missed"
    assert "Say status" in await _no(client, db_session, athlete, token, "record_session", session_id=sid)
    ahead = (await _live(db_session, athlete, same_today + timedelta(days=1), same_today + timedelta(days=8)))[0].id
    assert "à venir" in await _no(client, db_session, athlete, token, "record_session", session_id=ahead, status="done")


async def test_the_paces_are_corrected_for_a_while(client, athlete, db_session, same_today, monkeypatch):  # noqa: F811
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    queued = []
    monkeypatch.setattr(watch_targets, "queue", lambda user_id, *a, **k: queued.append(user_id))
    until = same_today + timedelta(days=21)
    out = await _ok(client, token, "set_training_paces", threshold_pace_s_per_km=216, until=until.isoformat())
    fast, slow = out["paces"]["s_per_km"]["threshold"]
    assert fast < 216 < slow and out["paces"]["s_per_km"]["easy_not_faster_than"] == 249 and queued == [athlete.id]
    ctx = await _ok(client, token, "get_training_context")
    paces = ctx["references"]["paces"]
    assert paces["s_per_km"]["threshold"] == [fast, slow] and "by hand" in paces["from"]
    # every reader of the plan's paces follows: the page, the watch; the runner's level does not
    _hr, critical = await watch_targets.targets_of(db_session, athlete)
    assert [round(x) for x in coaching_pace.threshold(critical)] == [fast, slow]
    assert await coaching_pace.for_athlete(db_session, athlete.id, same_today) is None
    assert await plan_pace.for_athlete(db_session, athlete.id, until + timedelta(days=1)) is None  # it ends by itself
    # a weekly session changed keeps it
    await _ok(client, token, "set_weekly_session", weekday="thursday", minutes=60)
    login(client, athlete)
    page = (await client.get("/coaching?refaire=1")).text
    assert "3:36/km" in page and "coach-pace-auto" in page
    assert (await client.post("/coaching/allures/auto")).status_code == 303
    assert "coach-pace-auto" not in (await client.get("/coaching?refaire=1")).text
    client.cookies.clear()
    for bad in ({"threshold_pace_s_per_km": 60},
                {"threshold_pace_s_per_km": 216, "until": (same_today + timedelta(days=400)).isoformat()}):
        await _no(client, db_session, athlete, token, "set_training_paces", **bad)


async def test_the_weight_and_the_tests_need_the_health_box(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    out = await _ok(client, token, "update_profile", max_heart_rate_bpm=188, ftp_watts=250)
    assert out["profile"] == {"max_heart_rate_bpm": 188, "ftp_watts": 250}
    stages = {"date": same_today.isoformat(), "unit": "pace", "device": "Lactate Pro 2", "protocol": "5 × 6 min",
              "stages": [{"intensity": "4:30", "lactate_mmol_l": 1.4, "heart_rate_bpm": 140},
                         {"intensity": "3:40", "lactate_mmol_l": 3.9}]}
    muscle = {"date": same_today.isoformat(), "calf_left": 25, "calf_right": 24}
    for name, args in (("update_profile", {"weight_kg": 70}), ("record_lactate_test", stages),
                       ("record_muscle_test", muscle)):
        assert "did not share their health data" in await _no(client, db_session, athlete, token, name, **args)

    health_consent.record(athlete)
    await db_session.commit()
    token = await _token(client, athlete, health="1")
    assert (await _ok(client, token, "update_profile", weight_kg=70.5))["profile"] == {"weight_kg": 70.5}
    assert "/sante/lactate/" in (await _ok(client, token, "record_lactate_test", **stages))["page"]
    assert "/sante/muscles/" in (await _ok(client, token, "record_muscle_test", **muscle))["page"]
    assert len((await db_session.scalars(select(LactateTest))).one().stages) == 2
    assert (await db_session.scalars(select(MuscleTest))).one().results == {"calf": {"left": 25, "right": 24}}
    assert "deux côtés" in await _no(client, db_session, athlete, token, "record_muscle_test",
                                     date=same_today.isoformat(), calf_left=20)


async def test_a_link_made_before_asks_for_one_tap(client, athlete, other, db_session):  # noqa: F811
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    grant = await db_session.scalar(select(McpGrant).where(McpGrant.user_id == athlete.id))
    grant.scopes, grant_id = "plan all polar health", grant.id
    await db_session.commit()
    for name in mcp_actions.ACTIONS:
        assert "taps « Autoriser »" in await _no(client, db_session, athlete, token, name)
    await db_session.refresh(other)
    client.cookies.clear()
    csrf = _csrf((await client.get("/settings")).text)
    _as(client, other)
    await client.post(f"/settings/assistants/{grant_id}/allow", data={"csrf_token": csrf})
    await db_session.refresh(grant)
    assert not grant.manage  # only its owner's yes
    await db_session.refresh(athlete)
    _as(client, athlete)
    html = (await client.get("/settings")).text
    assert f"/settings/assistants/{grant_id}/allow" in html
    r = await client.post(f"/settings/assistants/{grant_id}/allow", data={"csrf_token": _csrf(html)})
    assert r.status_code == 303
    await db_session.refresh(grant)
    assert grant.manage and grant.health and grant.wide
    assert "/allow" not in (await client.get("/settings")).text
    client.cookies.clear()
    await _ok(client, token, "set_strength", enabled=False)


def _csrf(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html)[1]


async def test_stopping_the_plan_needs_a_yes(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    assert "cannot be undone" in await _no(client, db_session, athlete, token, "delete_plan",
                                           confirmed_by_athlete=False)
    await _ok(client, token, "delete_plan", confirmed_by_athlete=True)
    assert await db_session.scalar(select(func.count(CoachingPlan.id))) == 0
    assert await db_session.get(User, athlete.id) is not None


async def test_the_watch_is_read_on_demand(client, athlete, db_session, monkeypatch):  # noqa: F811
    from app.services import coros

    token = await _token(client, athlete)
    assert "No watch account" in await _no(client, db_session, athlete, token, "sync_watch")
    asked = []

    async def queue(db, conn, pressed=False):
        asked.append(pressed)
        return True

    monkeypatch.setattr(coros, "queue_sync", queue)
    monkeypatch.setattr(coros, "tokens_readable", lambda conn: True)
    db_session.add(CorosConnection(user_id=athlete.id, issuer="i", client_id="c", access_token_encrypted=b"x",
                                   resource_url="https://x", token_endpoint="https://x"))
    await db_session.commit()
    assert "started" in (await _ok(client, token, "sync_watch"))["result"] and asked == [True]


@pytest.mark.parametrize("fixed", [None, {}, {"pace": 3}, {"pace": {"threshold": 216}},
                                   {"pace": {"threshold": 20, "until": "2030-01-01"}},
                                   {"pace": {"threshold": 216, "until": "2020-01-01"}}])
def test_a_correction_that_does_not_read_changes_nothing(fixed):
    assert plan_pace.corrected(None, fixed, date(2026, 12, 25)) is None


async def test_a_run_of_the_plan_becomes_a_ride_and_comes_back(client, athlete, db_session, same_today):  # noqa: F811
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    rows = await _live(db_session, athlete, same_today + timedelta(days=1), same_today + timedelta(days=8))
    row = next(r for r in rows if r.kind not in (cp.QUALITY, cp.HILLS))
    row_id, day, was = row.id, row.day, (row.kind, row.minutes)
    out = await _ok(client, token, "update_session", session_id=row_id, sport="cycling", kind="easy", minutes=90)
    assert (out["session"]["sport"], out["session"]["planned_minutes"]) == ("cycling", 90)
    await _ok(client, token, "get_training_plan")
    now, = await _live(db_session, athlete, day, day)  # the plan does not write its run beside it
    assert (now.id, now.kind, cp.is_bike(now.structure)) == (row_id, cp.FOOTING, True)
    out = await _ok(client, token, "update_session", session_id=row_id, sport="running")
    assert out["session"]["sport"] == "running" and out["session"]["planned_minutes"] == 90
    await _ok(client, token, "update_session", session_id=row_id, sport="cycling")
    await _ok(client, token, "restore_plan_sessions", **{"from": day.isoformat(), "to": day.isoformat()})
    now, = await _live(db_session, athlete, day, day)
    assert (now.kind, now.minutes, cp.is_bike(now.structure)) == (*was, False)


@pytest.mark.parametrize("aimed", [False, True])
@pytest.mark.parametrize("before", ["written", "deleted"])
async def test_a_plan_written_by_hand_meets_its_race_and_its_volume(client, athlete, db_session, same_today,  # noqa: F811
                                                                    before, aimed):
    """Weeks written by hand up to a race made afterwards: the race takes its day, and a new volume rewrites none."""
    token = await _token(client, athlete)
    await _plan(client, db_session, athlete)
    goal = await _ok(client, token, "create_race", name="Grand trail", sport="trail", distance_km=99,
                     elevation_gain_m=6900, date=(same_today + timedelta(days=155)).isoformat())
    days = ["tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    await _ok(client, token, "update_plan", goal="race", race_id=goal["race"]["id"], available_weekdays=days,
              long_session_weekday="saturday", starting_weekly_minutes=420, peak_weekly_minutes=1500)
    sunday = same_today + timedelta(days=30 + (6 - (same_today + timedelta(days=30)).weekday()))
    first = sunday - timedelta(days=13)
    mine = [{"date": (first + timedelta(days=i)).isoformat(), "kind": "recovery" if i % 7 == 6 else "easy",
             "minutes": 20 if i % 7 == 6 else 55} for i in range(14) if i % 7]
    await _ok(client, token, "write_sessions", sessions=mine, replace_from=first.isoformat(),
              replace_to=sunday.isoformat())
    if before == "deleted":
        row, = await _live(db_session, athlete, sunday, sunday)
        await _ok(client, token, "delete_session", session_id=row.id)
    kept = [(r.day, r.kind, r.minutes) for r in await _live(db_session, athlete, first, sunday - timedelta(days=1))]
    assert len(kept) == 11
    out = await _ok(client, token, "update_plan", peak_weekly_minutes=540)
    assert out["settings"]["peak_weekly_minutes"] == 540
    await _ok(client, token, "create_race", name="Course du printemps", sport="trail", distance_km=30,
              elevation_gain_m=1500, date=sunday.isoformat(), aim_the_plan_at_it=aimed)
    await _ok(client, token, "get_training_plan")
    assert [(r.day, r.kind, r.minutes) for r in
            await _live(db_session, athlete, first, sunday - timedelta(days=1))] == kept
    there = await _live(db_session, athlete, sunday, sunday)
    race = [r for r in there if r.kind == cp.RACE or cp.is_event(r.structure)]
    assert len(race) == 1 and (race[0].kind == cp.RACE) is aimed
    assert [r.minutes for r in there if r not in race] == ([20] if before == "written" else [])  # theirs is not lost
    await _ok(client, token, "get_training_plan")
    assert len(await _live(db_session, athlete, sunday, sunday)) == len(there)


async def test_a_plan_is_set_in_a_handful_of_calls(client, athlete, db_session, same_today):  # noqa: F811
    """What took 120 changes one by one (owner, 25 Dec 2026): races, two weekly sessions, Sunday by bike, light weeks."""
    token = await _token(client, athlete)
    race = await _ok(client, token, "create_race", name="Grand trail", sport="trail", distance_km=99,
                     elevation_gain_m=6900, date=(same_today + timedelta(days=155)).isoformat())
    days = ["tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    monday = cp.monday_of(same_today)
    await _ok(client, token, "update_plan", goal="race", race_id=race["race"]["id"], available_weekdays=days,
              long_session_weekday="saturday", starting_weekly_minutes=420, peak_weekly_minutes=540)
    for weekday in ("wednesday", "friday"):
        await _ok(client, token, "set_weekly_session", weekday=weekday, minutes=60)
    for ahead in range(4):  # any week of the four
        chosen = monday + timedelta(weeks=4 + ahead)
        out = await _ok(client, token, "update_plan", light_week=(chosen + timedelta(days=2)).isoformat())
        light = [date.fromisoformat(w["monday"]) for w in out["weeks"] if w["light_week"]]
        assert chosen in light and all((d - chosen).days % 28 == 0 for d in light) and len(light) >= 3
        assert (date.fromisoformat(out["settings"]["light_week_every_4_weeks"]) - chosen).days % 28 == 0
        minutes = {w["monday"]: w["planned_minutes"] for w in out["weeks"]}
        assert minutes[chosen.isoformat()] < minutes[(chosen - timedelta(weeks=1)).isoformat()]
    first, last = same_today + timedelta(days=1), same_today + timedelta(days=100)
    out = await _ok(client, token, "change_sessions", **{"from": first.isoformat(), "to": last.isoformat()},
                    only_weekday="sunday", sport="cycling", kind="easy", minutes=90)
    rows = await _live(db_session, athlete, first, last)
    sundays = [r for r in rows if r.day.weekday() == 6]
    assert out["changed"] == len(sundays) >= 13
    assert all(cp.is_bike(r.structure) and r.minutes == 90 for r in sundays)
    assert not any(cp.is_bike(r.structure) for r in rows if r.day.weekday() != 6)
    # the page says the rhythm chosen and gives the plan's own back; the rides stay
    login(client, athlete)
    assert "coach-light-auto" in (await client.get("/coaching?refaire=1")).text
    assert (await client.post("/coaching/semaines-legeres/auto")).status_code == 303
    assert "coach-light-auto" not in (await client.get("/coaching?refaire=1")).text
    client.cookies.clear()
    out = await _ok(client, token, "change_sessions", **{"from": first.isoformat(), "to": last.isoformat()},
                    only_sport="cycling", delete=True)
    assert out["changed"] == len(sundays)
    assert not any(r.day.weekday() == 6 for r in await _live(db_session, athlete, first, last))
    span = {"from": first.isoformat(), "to": last.isoformat()}
    for bad in (span, {**span, "delete": True, "minutes": 40}, {**span, "only_sport": "cycling", "minutes": 40},
                {**span, "minutes": 5}):
        await _no(client, db_session, athlete, token, "change_sessions", **bad)


def test_the_light_week_chosen_moves_the_rhythm_not_the_progression():
    start = date(2026, 12, 21)
    inp = cp.Inputs((1, 2, 3, 4, 5, 6), 5, 420, start, peak=540)
    until = start + timedelta(weeks=16)
    own = cp.week_targets(inp, until)
    same = cp.week_targets(cp.replace(inp, light=start + timedelta(weeks=3)), until)
    assert same == own  # the plan's own rhythm, said
    moved = cp.week_targets(cp.replace(inp, light=start + timedelta(weeks=4)), until)
    assert [i for i, m in enumerate(sorted(moved)) if moved[m]["light"]] == [0, 4, 8, 12, 16]
    assert cp.blocks(cp.replace(inp, light=start + timedelta(weeks=4)), until)[0][0] == start + timedelta(weeks=1)
