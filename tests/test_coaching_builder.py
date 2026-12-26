"""« Construire la séance » (docs/coaching.md › « Le constructeur de séance »): a session written block by block — its
sum, its words, what the form accepts, who may build one, and that the plan never rewrites it."""
import math
from datetime import timedelta

import pytest
from httpx import AsyncClient

from app.connectors import garmin_training as gt
from app.models.coaching import CoachingLink, CoachingSession
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_screen as cs
from app.services import viz
from tests.test_coaching import HTMX, _as, _plan, _rows, beta, people  # noqa: F401 (fixtures)

NB = "\u00a0"
VMA = {"kind": "seance", "name": "VMA courte", "warm": "20", "cool": "10", "pause": "180",
       "reps_1": "10", "effort_1": "30", "recup_1": "30", "level_1": "4",
       "reps_2": "3", "effort_2": "480", "recup_2": "120", "level_2": "3",
       "reps_3": "0", "effort_3": "60", "recup_3": "60", "level_3": "4"}


def test_a_built_session_sums_its_steps_and_says_them():
    blocs = [cp.Bloc(reps=10, effort=30, recup=30, level=4), cp.Bloc(reps=3, effort=480, recup=120, level=3)]
    minutes, structure = cp.custom_session("  VMA   courte ", 20, blocs, 180, 10)
    # 20 + (10 × 30 s + 9 × 30 s) + 3 min + (3 × 8 min + 2 × 2 min) + 10 = 20 + 9.5 + 3 + 28 + 10 = 70.5 → 71
    assert minutes == 71
    assert structure["key"] == cp.CUSTOM_KEY and structure["name"] == "VMA courte"
    assert structure["text"] == "10 × 30 s vite, récup 30 s + récup 3 min + 3 × 8 min soutenu, récup 2 min"
    assert [s["t"] for s in structure["steps"]] == ["echauffement", "bloc", "recup", "bloc", "retour"]
    assert cp.title(cp.QUALITY, structure) == "VMA courte"
    # the hard minutes: the efforts of level 3 or more, as the plan's own (5 + 24)
    assert cp.hard_minutes(structure) == pytest.approx(29)
    # the form shows it again as it was written
    form = cp.custom_form(structure)
    assert (form["name"], form["warm"], form["cool"], form["pause"]) == ("VMA courte", 20, 10, 180)
    assert form["blocs"] == [{"reps": 10, "effort": 30, "recup": 30, "level": 4},
                             {"reps": 3, "effort": 480, "recup": 120, "level": 3}]
    # one of the plan's sessions opens the builder on its own blocks (its template), without a name
    _k, _t, seuil = cp.quality_session("seuil", 3)
    assert cp.custom_form(seuil)["blocs"] == [{"reps": 3, "effort": 480, "recup": 120, "level": 3}]
    assert cp.custom_form(seuil)["name"] == ""
    # two blocks with no pause between them open again with « Aucune », not the form's 3 min
    _m, joined = cp.custom_session(None, 10, blocs, 0, 10)
    assert "recup" not in [s["t"] for s in joined["steps"]] and cp.custom_form(joined)["pause"] == 0
    assert cp.custom_form(cp.custom_session(None, 10, blocs[:1], 0, 10)[1])["pause"] == cp.CUSTOM_PAUSE
    assert cp.secs(30) == "30 s" and cp.secs(90) == "1 min 30" and cp.secs(480) == "8 min"


def test_the_form_takes_only_what_it_offers():
    kind, minutes, structure = co.read_built(VMA)
    assert (kind, minutes) == ("seance", 71) and len([s for s in structure["steps"] if s["t"] == "bloc"]) == 2
    for field, value in (("kind", "course"), ("kind", "recup"), ("warm", "7"), ("effort_1", "3"),
                         ("effort_1", "m20"), ("effort_1", "mx"), ("pace_1", "1:30"), ("pace_1", "vite"),
                         ("reps_1", "+"), ("recup_1", "3600"),
                         ("level_1", "5"), ("level_1", "1"), ("reps_1", "41"), ("recup_2", "-30"), ("pause", "x")):
        with pytest.raises(co.Invalid):
            co.read_built({**VMA, field: value})
    with pytest.raises(co.Invalid, match="au moins un bloc"):
        co.read_built({**VMA, "reps_1": "0", "reps_2": ""})
    with pytest.raises(co.Invalid):  # under 10 min
        co.read_built({"kind": "seance", "warm": "0", "cool": "0", "pause": "0", "reps_1": "1", "effort_1": "300",
                       "recup_1": "0", "level_1": "3"})
    with pytest.raises(co.Invalid):  # over 10 h
        co.read_built({**VMA, "reps_1": "40", "effort_1": "3600", "reps_2": "0"})
    long_name = co.read_built({**VMA, "name": "x" * 80})[2]["name"]
    assert len(long_name) == cp.CUSTOM_NAME_MAX
    assert co.read_built({**VMA, "name": "   "})[2]["name"] == cp.CUSTOM_NAME


def test_its_steps_reach_the_screen_and_the_watch_in_seconds():
    _kind, minutes, structure = co.read_built(VMA)
    row = CoachingSession(kind="seance", minutes=minutes, structure=structure, day=None)
    lines = cs.plan_lines(row, reference=190)["lines"]
    assert [(x["what"], x["dur"]) for x in lines] == [
        ("Échauffement", "20 min"), (f"10 × 30{NB}s", ""), ("Récup", f"30{NB}s"),
        ("Récup entre les blocs", "3 min"), (f"3 × 8{NB}min", ""), ("Récup", f"2{NB}min"),
        ("Retour au calme", "10 min")]
    aria = viz.intensity_profile(structure)["aria"]
    assert "10 fois 30 secondes d’effort, 30 secondes de récupération" in aria and "récupération 3 minutes" in aria
    steps = gt.steps(row, reference=190)
    assert [s.get("intensity") or s["type"] for s in steps] == ["WARMUP", "WorkoutRepeatStep", "RECOVERY",
                                                                "WorkoutRepeatStep", "COOLDOWN"]
    assert steps[1]["repeatValue"] == 10 and steps[1]["steps"][0]["durationValue"] == 30.0
    assert steps[2]["durationValue"] == 180.0


async def test_the_athlete_builds_a_session_on_a_coming_day_and_the_plan_keeps_it(client: AsyncClient, people, beta,
                                                                                 db_session, same_today):
    athlete = people.athlete
    _as(client, athlete)
    await _plan(client, db_session, athlete)
    target = same_today + timedelta(days=3)
    page = (await client.get(f"/coaching?jour={target.isoformat()}")).text
    assert 'action="/coaching/sessions/build"' in page and 'name="reps_4"' in page
    # no button under the calendar (owner, 23 Dec 2026: « Tu as remis les boutons en bas je ne comprends pas »)
    assert "pf-cal-dayact" not in page and 'id="coach-day-event"' not in page
    # Coaching's « + » (owner, 21 Dec 2026): a session on the day open, an event on that day, the events' list;
    # « Une séance » from another page opens « Ajouter une séance » already unfolded
    assert 'id="coach-addmenu"' in page
    assert f'href="/coaching?jour={target.isoformat()}&amp;ajout=1#coach-add"' in page
    assert f'href="/coaching/evenements/nouveau?jour={target.isoformat()}"' in page
    assert '<details class="pf-cal-fold pf-cal-editfold pf-cal-addfold" id="coach-add">' in page
    opened = (await client.get(f"/coaching?jour={target.isoformat()}&ajout=1")).text
    assert '<details class="pf-cal-fold pf-cal-editfold pf-cal-addfold" id="coach-add" open>' in opened
    r = await client.post("/coaching/sessions/build", data={**VMA, "day": target.isoformat()}, headers=HTMX)
    assert r.status_code == 200, r.text
    built = next(x for x in await _rows(db_session, athlete) if cp.is_custom(x.structure))
    assert (built.day, built.kind, built.minutes, built.pinned, built.origin, built.auto_day) == (
        target, "seance", 71, True, "athlete", None)
    assert "VMA courte" in r.text and f"10 × 30{NB}s" in r.text and f"3 × 8{NB}min" in r.text
    assert "Récup entre les blocs" in r.text
    # a regeneration (the plan made again) never rewrites it
    await _plan(client, db_session, athlete, base="120")
    again = await db_session.get(CoachingSession, built.id)
    await db_session.refresh(again)
    assert (again.minutes, again.structure["name"]) == (71, "VMA courte")
    # never on a day gone by
    r = await client.post("/coaching/sessions/build", data={**VMA, "day": (same_today - timedelta(days=1)).isoformat()},
                          headers=HTMX)
    assert "Choisis un jour à partir d’aujourd’hui." in r.text
    # one of the plan's sessions, rebuilt: pinned, its blocks the builder's
    generated = next(x for x in await _rows(db_session, athlete)
                     if x.origin == "auto" and x.day > same_today and x.status == co.PLANNED and x.kind != cp.RACE
                     and not cp.is_fixed(x.structure))
    r = await client.post(f"/coaching/sessions/{generated.id}/build",
                          data={**VMA, "kind": "sortie_longue", "name": "Longue avec seuil", "reps_1": "2",
                                "effort_1": "900", "recup_1": "300", "level_1": "3", "reps_2": "0", "warm": "45",
                                "cool": "30"}, headers=HTMX)
    assert r.status_code == 200
    await db_session.refresh(generated)
    assert (generated.kind, generated.minutes, generated.pinned) == ("sortie_longue", 110, True)
    assert cp.title(generated.kind, generated.structure) == "Longue avec seuil"


async def test_who_may_build(client: AsyncClient, people, beta, db_session, same_today):
    athlete, coach = people.athlete, people.coach
    plan = await _plan(client, db_session, athlete)
    link = CoachingLink(athlete_id=athlete.id, coach_id=coach.id, can_edit=False)
    db_session.add(link)
    await db_session.flush()
    base = f"/coaching/athletes/{athlete.id}"
    target = (same_today + timedelta(days=2)).isoformat()
    row = next(x for x in await _rows(db_session, athlete) if x.day > same_today and x.kind != cp.RACE)
    _as(client, coach)
    # a follower who only looks: neither the form nor the routes
    assert "/sessions/build" not in (await client.get(f"{base}?jour={target}")).text
    assert (await client.post(f"{base}/sessions/build", data={**VMA, "day": target})).status_code == 404
    assert (await client.post(f"{base}/sessions/{row.id}/build", data=VMA)).status_code == 404
    # one who may change the plan: both, signed as theirs
    link.can_edit = True
    await db_session.flush()
    page = (await client.get(f"{base}?jour={target}")).text
    assert f'action="{base}/sessions/build"' in page and "ses données" in page
    r = await client.post(f"{base}/sessions/build", data={**VMA, "day": target}, headers=HTMX)
    assert r.status_code == 200
    added = next(x for x in await _rows(db_session, athlete) if cp.is_custom(x.structure))
    assert added.origin == "coach" and added.plan_id == plan.id
    # and nobody else
    _as(client, people.outsider)
    assert (await client.post(f"{base}/sessions/build", data={**VMA, "day": target})).status_code == 404


CLUB = {"kind": "seance", "name": "Club", "warm": "20", "cool": "10", "pause": "180",
        "reps_1": "8", "effort_1": "m150", "recup_1": "0", "level_1": "4", "pace_1": "2:40",
        "reps_2": "+", "effort_2": "m600", "recup_2": "90", "level_2": "3", "pace_2": "3:20",
        "reps_3": "3", "effort_3": "m1000", "recup_3": "120", "level_3": "3", "pace_3": ""}


def test_an_effort_is_a_distance_with_its_pace_and_efforts_are_chained():
    """Owner, 26 Dec 2026 (his club's sessions written as times): « 8 × (150 m en 24 s + 600 m en 2:00) »."""
    kind, minutes, structure = co.read_built(CLUB, {3: 240.0})
    first, _pause, second = [s for s in structure["steps"] if s["t"] in ("bloc", "recup")]
    assert first["parts"] == [{"s": 24, "level": 4, "recup": 0, "m": 150, "pace": 160},
                              {"s": 120, "level": 3, "recup": 90, "m": 600, "pace": 200}]
    # read by its time alone, the block still sums right: one repetition, and the recovery between two
    assert (first["reps"], first["effort"], first["recup"], first["level"]) == (8, 144 / 60, 1.5, 4)
    # a distance without a typed pace: sized at the athlete's own pace for its level, no pace kept
    assert second["parts"] == [{"s": 240, "level": 3, "recup": 120, "m": 1000}]
    assert co.read_built(CLUB)[2]["steps"][3]["parts"][0]["s"] == cp.CUSTOM_PACE[3]
    assert minutes == 20 + 10 + 3 + math.ceil((8 * 144 + 7 * 90 + 3 * 240 + 2 * 120) / 60)
    assert structure["text"] == ("8 × (150 m en 24 s + 600 m en 2:00), récup 1 min 30 + récup 3 min + "
                                 "3 × 1000 m soutenu, récup 2 min")
    assert cp.hard_minutes(structure) == pytest.approx((8 * 144 + 3 * 240) / 60)
    assert cp.run_of(first)[:3] == [(0.4, 4, False), (2.0, 3, False), (1.5, 1, True)] and len(cp.run_of(first)) == 23
    # the builder opens on what was written: one row per effort, the chained one without repetitions of its own
    rows = cp.custom_form(structure)["blocs"]
    assert rows[0] == {"reps": 8, "effort": 24, "recup": 0, "level": 4, "metres": 150, "pace": 160, "pace_said": "2:40"}
    assert rows[1]["chain"] and rows[1]["reps"] == 0 and rows[1]["metres"] == 600 and rows[2]["metres"] == 1000
    # … and saved again as shown, it is the same session
    again = {"kind": "seance", "name": "Club", "warm": "20", "cool": "10", "pause": "180"}
    for i, r in enumerate(rows, start=1):
        again |= {f"reps_{i}": "+" if r.get("chain") else str(r["reps"]), f"effort_{i}": f"m{r['metres']}",
                  f"recup_{i}": str(r["recup"]), f"level_{i}": str(r["level"]), f"pace_{i}": r.get("pace_said", "")}
    assert co.read_built(again, {3: 240.0}) == (kind, minutes, structure)
    # a ride counts in time, a climb has no pace
    with pytest.raises(co.Invalid, match="vélo"):
        co.read_built({**CLUB, "sport": "velo"})
    with pytest.raises(co.Invalid, match="côte"):
        co.read_built({**CLUB, "kind": "cotes"})
    # a duration may carry its pace, any length the club runs
    timed = co.read_built({**VMA, "effort_1": "95", "pace_1": "3’17", "reps_2": "0"})[2]
    assert timed["steps"][1]["parts"] == [{"s": 95, "level": 4, "recup": 30, "pace": 197}]
    assert timed["text"] == "10 × 1 min 35 à 3:17/km, récup 30 s"


def test_chained_efforts_reach_the_screen_and_the_watches():
    _kind, minutes, structure = co.read_built(CLUB, {3: 240.0})
    row = CoachingSession(kind="seance", minutes=minutes, structure=structure, day=None)
    lines = cs.plan_lines(row, reference=190)["lines"]
    assert [(x["what"], x["dur"]) for x in lines] == [
        ("Échauffement", "20 min"), (f"8 × 150{NB}m", ""), (f"puis 600{NB}m", ""), ("Récup", f"1{NB}min{NB}30"),
        ("Récup entre les blocs", "3 min"), (f"3 × 1000{NB}m", ""), ("Récup", f"2{NB}min"),
        ("Retour au calme", "10 min")]
    assert lines[1]["targets"][:2] == ["2:40\u202f/km", f"en{NB}24{NB}s"] and lines[2]["targets"][0] == "3:20\u202f/km"
    profile = viz.intensity_profile(structure)
    assert len(profile["blocks"]) == 1 + 23 + 1 + 5 + 1
    assert "8 fois 150 m en 24 s, puis 600 m en 2:00" in profile["aria"]
    # Garmin and Wahoo: each effort its time, its distance in words; COROS: its metres
    steps = gt.steps(row, reference=190, pace_on=True)
    repeat = steps[1]
    assert (repeat["repeatValue"], [s["intensity"] for s in repeat["steps"]]) == (8, ["INTERVAL", "INTERVAL", "RECOVERY"])
    assert [(s["durationType"], s["durationValue"]) for s in repeat["steps"]] == [("TIME", 24.0), ("TIME", 120.0),
                                                                                  ("TIME", 90.0)]
    assert repeat["steps"][0]["description"].startswith("150 m en 24 s, allure 2:40 /km.")
    assert repeat["steps"][0]["targetType"] == "PACE"
    assert repeat["steps"][0]["targetValueLow"] == pytest.approx(1000 / 165, abs=1e-3)
    from app.services import coros_watch

    course = coros_watch.course(row, reference=190)
    group = course["sections"][1]
    assert group["repeats"] == 8 and [(s["targetType"], s["targetValue"]) for s in group["sets"]] == [
        (coros_watch.BY_DISTANCE, 150), (coros_watch.BY_DISTANCE, 600), (coros_watch.BY_TIME, 90)]
    assert (group["sets"][0]["intensityType"], group["sets"][0]["intensityValueStart"],
            group["sets"][0]["intensityValueEnd"]) == (coros_watch.BY_PACE, 155, 165)
    third = course["sections"][3]["sets"][0]  # no pace typed, none known: its metres, the heart rate
    assert (third["targetType"], third["targetValue"]) == (coros_watch.BY_DISTANCE, 1000)
    from app.connectors import wahoo_plans

    assert [i["exit_trigger_value"] for i in wahoo_plans.workout(row)["plan"]["intervals"]][1:4] == [24, 120, 90]


def test_a_pyramid_is_one_line_and_every_step_is_drawn():
    steps = [15, 30, 45, 60, 90, 60, 45, 30, 15]
    parts = tuple(co.built_part(level=4, seconds=s, recup=s, pace=160 + s // 4) for s in steps)
    _kind, minutes, structure = co.built("seance", "Pyramides", 20, [cp.Bloc(reps=2, parts=parts)], 0, 10)
    assert minutes == 20 + 10 + math.ceil((2 * (390 + 375) + 15) / 60)
    row = CoachingSession(kind="seance", minutes=minutes, structure=structure, day=None)
    lines = cs.plan_lines(row, reference=190)["lines"]
    assert [(x["what"], x["dur"]) for x in lines][1:3] == [
        (f"2 × 9{NB}efforts", f"15{NB}s à 1{NB}min{NB}30"), ("Récup", f"15{NB}s à 1{NB}min{NB}30")]
    assert lines[1]["targets"][0].replace("\u2060", "") == "2:43–3:02\u202f/km"
    assert len(viz.intensity_profile(structure)["blocks"]) == 2 + 2 * 18 - 1
    with pytest.raises(co.Invalid, match="efforts écrits"):
        co.built("seance", "", 20, [cp.Bloc(reps=1, parts=parts)] * 3, 0, 10)
