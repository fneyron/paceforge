"""Coaching, the hard sessions of every week (docs/coaching.md › « Les séances de chaque semaine »): one or two the
athlete brings — a club's intervals — on their weekday, at their duration, around which the plan is written. The owner's case week by week,
the profiles beside it, a plan without one unchanged, the screens and the routes."""
import hashlib
import itertools
import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models.coaching import CoachingPlan
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_view as cv
from tests.test_coaching import HTMX, _as, _plan, _rows, _run, beta, people  # noqa: F401

M0 = date(2026, 11, 23)  # a Monday
TRAIL = date(2027, 5, 23)  # a Sunday, 26 weeks on
CLUB = cp.Fixed(2, 75, "Club")  # Wednesday, 1 h 15, its content the athlete's


def _owner(fixed=(CLUB,), **more) -> cp.Inputs:
    """The owner's case: Tuesday, Wednesday, Friday, Saturday, Sunday; the long run on Sunday; base 5 h; a trail
    race with a time aimed at (« pour performer »), 2 000 m of climb in 6 h."""
    goal = cp.Goal(TRAIL, 360.0, True, 1, "Trail", "objectif", 2000 / 6)
    more.setdefault("adaptations", {})
    return cp.Inputs((1, 2, 4, 5, 6), 6, 300, M0, goal, intent=cp.COURSE, level=cp.REGULIER, fixed=fixed, **more)


def _weeks(inp: cp.Inputs) -> list[cp.Week]:
    """Every week to the race: the plan writes 24 weeks ahead, the last ones are read three weeks on."""
    weeks = {w.monday: w for t in (M0, M0 + timedelta(weeks=3)) for w in cp.build(inp, t)}
    return [weeks[m] for m in sorted(weeks)]


def _fixed(week: cp.Week) -> list[cp.Planned]:
    return [s for s in week.sessions if cp.is_fixed(s.structure)]


def _own_quality(week: cp.Week) -> list[cp.Planned]:
    return [s for s in week.sessions if s.kind in (cp.QUALITY, cp.HILLS) and not cp.is_fixed(s.structure)]


def _hard_days(weeks: list[cp.Week]) -> list[date]:
    return sorted(s.day for w in weeks for s in w.sessions if s.kind in cp.HARD)


# ── the owner's case, week by week ──────────────────────────────────────────

def test_the_owners_club_wednesday_week_by_week():
    weeks = _weeks(_owner())
    assert [w.index for w in weeks] == list(range(26)) and weeks[-1].monday == cp.monday_of(TRAIL)
    race_week = weeks[-1]
    for w in weeks[:-1]:
        club = _fixed(w)
        assert [(s.day.weekday(), s.minutes, s.kind) for s in club] == [(2, 75, cp.QUALITY)], w.monday
        assert club[0].structure["name"] == "Club" and club[0].structure["text"].startswith(cp.FIXED_TEXT)
        assert "bloc" not in json.dumps(club[0].structure), "no repetition written: its content is the athlete's"
        # no hard session of the plan's on Tuesday or Thursday, beside the club's
        assert not [s for s in w.sessions if s.kind in cp.HARD and s.day.weekday() in (1, 3)], w.monday
        hard = sum(cp.hard_minutes(s.structure) for s in w.sessions)
        assert hard <= cp.HARD_SHARE * w.minutes + 1e-9, (w.monday, hard, w.minutes)
        own = _own_quality(w)
        if w.light or w.phase == "affutage":
            assert own == [] and club[0].structure["note"] == cp.FIXED_NOTE[
                "affutage" if w.phase == "affutage" else "light"]
            assert club[0].structure["hard"] == cp.fixed_hard(75, True) == 9
        else:  # the second quality session stays the plan's, on Friday, never short intervals at speed
            assert [s.day.weekday() for s in own] == [4] and club[0].structure["note"] is None
            assert club[0].structure["hard"] == cp.fixed_hard(75) == 19
            key = own[0].structure["key"]
            assert key == ("cotes_courtes" if w.phase == "base" else key) and key not in ("fartlek", "intervalles")
            if w.phase == "specifique":
                assert key in ("seuil", "cotes_longues")
    # the race week: the plan's reminder stands, the club's session is not written
    assert _fixed(race_week) == [] and [s.structure["key"] for s in _own_quality(race_week)] == ["rappels"]
    assert {s.kind for s in race_week.sessions if s.day == TRAIL} == {cp.RACE}
    # never two hard days side by side, across the weeks too
    days = _hard_days(weeks)
    assert all((b - a).days >= 2 for a, b in zip(days, days[1:], strict=False))
    assert {w.phase for w in weeks if w.light} == {"base", "specifique"}
    assert sorted({s.structure["key"] for w in weeks if w.phase == "specifique" for s in _own_quality(w)}) == [
        "cotes_longues", "seuil"]


def test_the_club_session_counts_for_the_days_ahead_and_is_never_shortened():
    # a short history: the plan's sessions are held to 10 % over the longest run of 30 days; the club's is not
    inp = _owner(recent=((M0 - timedelta(days=3), 40),))
    first = cp.build(inp, M0)[0]
    assert [s.minutes for s in _fixed(first)] == [75], "the athlete's duration"
    assert all(s.minutes <= first.limit for s in first.sessions if not cp.is_fixed(s.structure))
    second = cp.build(inp, M0)[1]
    assert second.limit == cp.session_limit(75), "the club's 75 min are a run of the 30 days before next week"


def test_the_second_quality_session_takes_what_is_left_of_the_hard_budget():
    without = {w.monday: w for w in _weeks(_owner(fixed=()))}
    for w in _weeks(_owner()):
        if _own_quality(w) and _own_quality(without[w.monday]):
            mine = sum(cp.hard_minutes(s.structure) for s in _own_quality(w))
            assert mine + cp.fixed_hard(75) <= cp.HARD_SHARE * w.minutes + 1e-9


# ── the profiles beside it ──────────────────────────────────────────────────

def test_two_days_a_week_with_the_club_session_and_a_long_run():
    inp = cp.Inputs((2, 6), 6, 150, M0, cp.Goal(), {}, intent=cp.PROGRESSER, level=cp.REGULIER,
                    fixed=(cp.Fixed(2, 60, "Piste"),))
    weeks = cp.build(inp, M0)
    assert cp.ceiling_of(inp, 150) == cp.long_cap_of(inp) + 60, "the week tops at the long run's cap and the club's"
    for w in weeks:
        assert [(s.day.weekday(), s.kind) for s in w.sessions] == [(2, cp.QUALITY), (6, cp.LONG)]
        assert cp.title(w.sessions[0].kind, w.sessions[0].structure) == "Piste"
    assert not cv.side_by_side(inp)
    # its weekday joins the days available when it was not among them
    joined = cp.Inputs((1, 6), 6, 150, M0, cp.Goal(), {}, intent=cp.PROGRESSER, level=cp.REGULIER,
                       fixed=(cp.Fixed(3, 60),))
    assert cp.days_used(joined) == (1, 3, 6)
    assert {s.day.weekday() for s in cp.build(joined, M0)[1].sessions} == {1, 3, 6}


def test_a_debutant_keeps_the_club_session_at_half_and_gets_no_quality_session_of_the_plans():
    inp = cp.Inputs((0, 1, 2, 4, 5, 6), 6, 90, M0, cp.Goal(), {}, intent=cp.PROGRESSER, level=cp.DEBUTANT,
                    fixed=(cp.Fixed(2, 60, "Club"),))
    assert 2 in cp.days_used(inp) and len(cp.days_used(inp)) == cp.NOVICE_MAX_DAYS, "the club's day is kept"
    for w in cp.build(inp, M0):
        assert [s.structure["note"] for s in _fixed(w)] == [cp.FIXED_NOTE["debutant"]]
        assert _own_quality(w) == [], "the athlete decided the club session; the plan adds none"


def test_garder_la_forme_keeps_the_club_session_whole_and_writes_no_other():
    inp = cp.Inputs((1, 2, 4, 6), 6, 180, M0, cp.Goal(), {}, intent=cp.ENTRETIEN, level=cp.REGULIER,
                    fixed=(CLUB,))
    for w in cp.build(inp, M0):
        assert [s.structure["note"] for s in _fixed(w)] == [None] and _own_quality(w) == []
        assert w.minutes == 180 or w.minutes <= 180


def test_an_eased_week_keeps_the_club_session_with_its_line():
    eased = {(M0 + timedelta(weeks=1)).isoformat(): {"reason": "ressenti", "factor": cp.ADAPT_FACTOR}}
    w = cp.build(_owner(adaptations=eased), M0)[1]
    assert [s.structure["note"] for s in _fixed(w)] == [cp.FIXED_NOTE["light"]] and _own_quality(w) == []
    assert cv.short_title(cp.QUALITY, _fixed(w)[0].structure) == "Club"


# ── a plan without a fixed session: unchanged ───────────────────────────────

# what the generator wrote before « Ma séance fixe », for 3 840 plans (every intent and level, 2 to 6 days, four
# volumes, no race, a road race, a trail race, with and without real runs and a week eased): the same, byte for byte
# — but for the weeks that lost a footing past their long run's cap (test_coaching_plan's
# test_a_week_past_its_long_runs_cap_keeps_its_footings: 1 228 weeks of 317 plans, each only gaining that footing back)
# and for the « descent » a climbing session says (cp.with_climb, 22 Dec 2026: test_coaching_plan's
# test_a_trail_sessions_descents), left out of the hash
BEFORE_FIXED = (3840, "a7dfecb78d9e765ffac04928151d5f6bf782ecb3bc835269e62811d8b32fea8e")


def test_plans_without_a_fixed_session_write_exactly_what_they_wrote_before(monkeypatch):
    monkeypatch.setattr(cp, "is_long", lambda minutes, others: True)  # what the long day's run is called: is_long's own test
    # the last two days before the race, shorter since the 23rd of December: test_a_taper_gets_shorter_sessions_up_to_the_race
    monkeypatch.setattr(cp, "ease_taper", lambda sessions, *_: sessions)
    today = date(2026, 11, 21)
    m0 = cp.monday_of(today)
    goals = [cp.Goal(), cp.Goal(m0 + timedelta(weeks=10, days=6), 55.0, False, None, "10 km", "objectif"),
             cp.Goal(m0 + timedelta(weeks=20, days=5), 420.0, True, 7, "Trail", "approx", 300.0)]
    profiles = [(None, None)] + [(i, lv) for i in cp.INTENTS for lv in (cp.DEBUTANT, cp.REGULIER, cp.ENTRAINE)]
    recent = ((today - timedelta(days=6), 70), (today - timedelta(days=2), 40))
    adapt = {(m0 + timedelta(weeks=3)).isoformat(): {"reason": "ressenti", "factor": 0.8}}
    h, n = hashlib.sha256(), 0
    for k in (2, 3, 4, 5, 6):
        for days in list(itertools.combinations(range(7), k))[::4]:
            for base in (60, 150, 300, 480):
                for goal in goals:
                    for intent, level in profiles:
                        if (intent == cp.COURSE) != (goal.race_day is not None) and intent is not None:
                            continue
                        for variant in (0, 1):
                            inp = cp.Inputs(days, cp.default_long_day(days), base, m0, goal,
                                            adapt if variant else {}, recent if variant else (),
                                            intent=intent, level=level)
                            for w in cp.build(inp, today):
                                h.update(repr((w.monday, w.index, w.phase, w.target, w.light, w.reason, w.limit,
                                               [(s.day, s.kind, s.minutes, json.dumps({k: v for k, v in s.structure.items() if k != "descent"},
                                                           sort_keys=True))
                                                for s in w.sessions])).encode())
                            n += 1
    assert (n, h.hexdigest()) == BEFORE_FIXED


# ── two of them (owner, 23 Dec 2026: « Séances fixes il peut y en avoir plusieurs ») ──

TWO = (cp.Fixed(1, 60, "Piste"), cp.Fixed(3, 75, "Club"))  # Tuesday and Thursday, the long run on Sunday


def test_two_weekly_sessions_are_the_weeks_two_hard_ones():
    """Both kept every week, whole duration, the plan writing no quality session of its own; never two hard days
    side by side; past the week the rules give to one quality session only, the second is halved and says so."""
    weeks = _weeks(_owner(fixed=TWO))
    for w in weeks[:-1]:
        assert [(s.day.weekday(), s.minutes, s.structure["name"]) for s in _fixed(w)] == [
            (1, 60, "Piste"), (3, 75, "Club")], w.monday
        assert _own_quality(w) == [], w.monday
    assert _fixed(weeks[-1]) == [], "the race week: none"
    days = _hard_days(weeks[:-1])
    assert all((b - a).days >= 2 for a, b in zip(days, days[1:], strict=False))
    light = next(w for w in weeks if w.light)
    assert {s.structure["note"] for s in _fixed(light)} == {cp.FIXED_NOTE["light"]}
    one = cp.Inputs((1, 3, 6), 6, 150, M0, cp.Goal(), {}, intent=cp.ENTRETIEN, level=cp.REGULIER, fixed=TWO)
    for w in cp.build(one, M0):
        if not w.light:
            assert [s.structure["note"] for s in _fixed(w)] == [None, cp.FIXED_NOTE["deuxieme"]]


def test_two_weekly_sessions_whatever_the_plan():
    """Every pair of weekdays, profile and volume: both there, nothing hard of the plan's the day before or after
    one, a rest day left, never more than one session a day."""
    for a, b in itertools.combinations(range(6), 2):
        for intent, level in itertools.product((cp.PROGRESSER, cp.ENTRETIEN), (cp.DEBUTANT, cp.REGULIER, cp.ENTRAINE)):
            for base in (90, 240, 420):
                inp = cp.Inputs((1, 3, 6), 6, base, M0, cp.Goal(), {}, intent=intent, level=level,
                                fixed=(cp.Fixed(a, 60, "Piste"), cp.Fixed(b, 90, "Club")))
                for w in cp.build(inp, M0)[:6]:
                    days = [s.day.weekday() for s in w.sessions]
                    assert len(days) == len(set(days)) <= 6
                    assert [s.day.weekday() for s in _fixed(w)] == [a, b]
                    assert not [s for s in _own_quality(w) if min(abs(s.day.weekday() - d) for d in (a, b)) <= 1]


# ── the content the plan writes (owner, 23 Dec 2026: « Il n'y a pas de vrai séance fractionné etc ? ») ──

def _steps_minutes(structure):
    return sum(s["min"] if "min" in s else s["reps"] * s["effort"] + (s["reps"] - 1) * s["recup"]
               for s in structure["steps"])


def test_a_weekly_session_without_a_name_is_written_by_the_plan():
    """Every week its blocks, from the phase, on its weekday and at its duration; the plan's own second session is
    the phase's other one; the hard share and « never two hard days » hold."""
    weeks = _weeks(_owner(fixed=(cp.Fixed(2, 95),)))
    allowed = {"base": {"cotes_courtes", "fartlek"}, "specifique": {"seuil", "cotes_longues"}, "affutage": {"rappels"}}
    for w in weeks[:-1]:
        (one,) = [s for s in w.sessions if cp.is_weekly(s.structure)]
        assert (one.day.weekday(), one.minutes, _steps_minutes(one.structure)) == (2, 95, 95)
        assert one.kind in (cp.QUALITY, cp.HILLS) and one.structure["key"] in allowed[w.phase] and one.structure["text"]
        own = [s for s in w.sessions if s.kind in (cp.QUALITY, cp.HILLS) and s is not one]
        assert all(s.structure["key"] != one.structure["key"] for s in own)
        assert sum(cp.hard_minutes(s.structure) for s in w.sessions) <= cp.HARD_SHARE * w.minutes + 1e-9
    assert not [s for s in weeks[-1].sessions if cp.is_weekly(s.structure)]
    days = _hard_days(weeks)
    assert all((b - a).days >= 2 for a, b in zip(days, days[1:], strict=False))
    assert {s.structure["key"] for w in weeks for s in w.sessions if cp.is_weekly(s.structure)} == set().union(*allowed.values())
    def reps(key):
        return [s.structure["steps"][1]["reps"] for w in weeks if not w.light for s in w.sessions
                if cp.is_weekly(s.structure) and s.structure["key"] == key]
    assert set(reps("cotes_courtes")) == {10} and set(reps("fartlek")) == {8}, "a real session from the first week"
    assert reps("seuil") == sorted(reps("seuil")) and reps("seuil")[-1] == 4
    assert {s.structure["steps"][1]["reps"] for w in weeks if w.light and w.phase == "base" for s in w.sessions
            if s.structure.get("key") == "fartlek"} == {5}, "a lighter week: the fewest"


def test_an_eased_week_makes_it_a_footing_and_the_next_one_brings_it_back():
    eased = {(M0 + timedelta(weeks=1)).isoformat(): {"reason": "ressenti", "factor": cp.ADAPT_FACTOR}}
    weeks = cp.build(_owner(fixed=(cp.Fixed(2, 60),), adaptations=eased), M0)
    kinds = [next(s.kind for s in w.sessions if cp.is_weekly(s.structure)) for w in weeks[:3]]
    assert kinds[1] == cp.FOOTING and kinds[0] in cp.HARD and kinds[2] in cp.HARD


def test_its_blocks_fill_its_duration_whatever_it_is():
    for minutes, sport, level, base in itertools.product(range(30, 181, 15), (cp.RUN, cp.BIKE),
                                                         (cp.DEBUTANT, cp.REGULIER, cp.ENTRAINE), (60, 300)):
        inp = cp.Inputs((1, 3, 6), 6, base, M0, cp.Goal(), {}, intent=cp.PROGRESSER, level=level,
                        fixed=(cp.Fixed(3, minutes),), sport=sport)
        for w in cp.build(inp, M0)[:6]:
            (one,) = [s for s in w.sessions if cp.is_weekly(s.structure)]
            assert _steps_minutes(one.structure) == one.minutes == minutes
            assert all(s.get("min", 1) > 0 and s.get("reps", 1) >= 1 for s in one.structure["steps"])
            assert cp.is_bike(one.structure) == (sport == cp.BIKE)


def test_two_written_ones_are_the_phases_two_sessions():
    for w in cp.build(_owner(fixed=(cp.Fixed(1, 30), cp.Fixed(4, 60))), M0)[:8]:
        keys = [s.structure["key"] for s in w.sessions if cp.is_weekly(s.structure)]
        assert len(set(keys)) == 2, w.monday


def test_the_morning_and_the_watch_say_its_blocks():
    from app.models.coaching import CoachingSession
    from app.services import coaching_screen, coaching_today, coros_watch

    kind, structure = cp.weekly_session(95, ("cotes_courtes", "fartlek"), 60, 4, False)
    row = CoachingSession(kind=kind, minutes=95, structure=structure, day=M0, status="planned")
    assert coaching_today.announce(row) == "Côtes courtes de 1h35 : 10 × 1 min en côte, récup en descente."
    sections = coros_watch.course(row, reference=190)["sections"]
    assert [s.get("repeats") for s in sections] == [None, 10, None, None]
    assert sum(s.get("repeats", 1) * sum(x["targetValue"] for x in s.get("sets", [s])) for s in sections) == 95 * 60
    lines = coaching_screen.plan_lines(row, reference=190)["lines"]
    assert [x["what"].replace("\u00a0", " ") for x in lines] == ["Échauffement", "10 × 1 min", "Récup", "Footing", "Retour au calme"]


# ── the screens and the routes ──────────────────────────────────────────────

def test_what_is_typed_is_cleaned_and_what_cannot_be_is_said():
    assert co.clean_fixed("2", "77", "  Club  du   jeudi ") == cp.Fixed(2, 75, "Club du jeudi")
    assert co.clean_fixed("2", "500", "") == cp.Fixed(2, 180, cp.FIXED_NAME)
    with pytest.raises(co.Invalid, match="le jour de cette séance"):
        co.clean_fixed("", "75", "")
    club = cp.Fixed(2, 75)
    co.check_fixed((club, cp.Fixed(4, 60)), (1, 3, 6), 6)
    with pytest.raises(co.Invalid, match="Ta sortie longue est le dimanche"):
        co.check_fixed((cp.Fixed(6, 75),), (1, 3, 6), 6)
    with pytest.raises(co.Invalid, match="6 jours au plus"):
        co.check_fixed((club,), (0, 1, 3, 4, 5, 6), 6)
    with pytest.raises(co.Invalid, match="déjà une séance chaque mercredi"):
        co.check_fixed((club, cp.Fixed(2, 60)), (1, 3, 6), 6)
    with pytest.raises(co.Invalid, match="Deux séances intenses par semaine au plus"):
        co.check_fixed((club, cp.Fixed(4, 60), cp.Fixed(0, 60)), (1, 6), 6)
    assert co.fixed_warnings((cp.Fixed(5, 75),), 6) == [
        "Ta séance du samedi est la veille de ta sortie longue : deux jours durs de suite."]
    assert co.fixed_warnings((cp.Fixed(0, 75),), 6)[0].startswith("Ta séance du lundi est le lendemain")
    assert co.fixed_warnings((cp.Fixed(1, 60), club), 6) == [
        "Tes séances du mardi et du mercredi se suivent : deux jours durs de suite."]
    assert co.fixed_warnings((club, cp.Fixed(4, 60)), 6) == []


def test_the_fixed_session_of_before_is_carried_over():
    """One at most, at the root of the column, until 23 Dec 2026: read as it is, kept when a second one is added."""
    plan = SimpleNamespace(fixed={"day": 2, "minutes": 75, "name": "Piste", "declined": [4], "off": ["2026-12-01"]},
                           weekdays=(1, 6), long_day=6)
    assert co.fixed_of(plan) == (cp.Fixed(2, 75, "Piste"),)
    co.add_fixed(plan, cp.Fixed(0, 60))
    assert plan.fixed == {"weekly": [{"day": 0, "minutes": 60, "name": "Séance intense"},
                                     {"day": 2, "minutes": 75, "name": "Piste"}],
                          "declined": [4], "off": ["2026-12-01"]}


def _on(rows, today, weekday):
    return [r for r in rows if r.day >= today and r.day.weekday() == weekday and r.status != co.CANCELLED]


def _weekly(rows, today, weekday):
    return [r for r in _on(rows, today, weekday) if cp.is_weekly(r.structure)]


async def test_added_changed_skipped_and_stopped_from_the_calendar(client, people, beta, db_session, same_today):
    athlete = people.athlete
    plan = await _plan(client, db_session, athlete)  # Tuesday, Thursday, Saturday, Sunday
    before = [(r.day, r.kind, r.minutes, r.structure) for r in await _rows(db_session, athlete)]
    page = (await client.get("/coaching")).text
    settings_page = (await client.get("/settings")).text
    assert "éance fixe" not in page + settings_page and 'id="seance-fixe"' not in settings_page
    assert [(r.day, r.kind, r.minutes, r.structure) for r in await _rows(db_session, athlete)] == before
    tue = cp.monday_of(same_today) + timedelta(weeks=1, days=1)
    page = (await client.get(f"/coaching?d={tue.isoformat()}")).text
    assert 'name="weekly"' in page and "Chaque mardi" in page
    # a Tuesday to come that the athlete edited stays as it is
    edited = next(r for r in await _rows(db_session, athlete) if r.day == tue + timedelta(weeks=1) and r.status == co.PLANNED)
    await client.post(f"/coaching/sessions/{edited.id}/edit", data={"kind": cp.FOOTING, "minutes": "40"})
    add = {"minutes": "75", "weekly": "1", "name": "", "kind": cp.FOOTING, "sport": "run"}
    r = await client.post("/coaching/sessions", data={"day": tue.isoformat(), **add}, headers=HTMX)
    assert r.status_code == 200 and "Chaque mardi, le plan s’écrit autour." in r.text
    await db_session.refresh(plan)
    assert plan.fixed == {"weekly": [{"day": 1, "minutes": 75, "name": "Séance intense"}]}
    rows = await _rows(db_session, athlete)
    club = _weekly(rows, same_today, 1)
    assert club[0].day <= tue and all(r.minutes == 75 and r.structure["text"] and not cp.is_fixed(r.structure) for r in club)
    assert (edited.kind, edited.minutes, edited.pinned) == (cp.FOOTING, 40, True), "a person's edit stays"
    assert {r.day for r in _on(rows, same_today, 1) if not cp.is_weekly(r.structure)} == {edited.day}
    # the same weekday twice, the long run's day: refused, nothing written
    r = await client.post("/coaching/sessions", data={"day": tue.isoformat(), **add}, headers=HTMX)
    assert "Tu as déjà une séance chaque mardi." in r.text
    r = await client.post("/coaching/sessions", data={"day": (tue + timedelta(days=5)).isoformat(), **add}, headers=HTMX)
    assert "Ta sortie longue est le dimanche" in r.text
    # a second one; never a third
    r = await client.post("/coaching/sessions", data={"day": (tue + timedelta(days=2)).isoformat(), **add,
                                                      "name": "Club"}, headers=HTMX)
    r = await client.post("/coaching/sessions", data={"day": (tue + timedelta(days=4)).isoformat(), **add}, headers=HTMX)
    assert "Deux séances intenses par semaine au plus" in r.text
    await db_session.refresh(plan)
    assert co.fixed_of(plan) == (cp.Fixed(1, 75, "Séance intense"), cp.Fixed(3, 75, "Club"))
    # changed from one of its days, for every week
    one = next(r for r in club if r.day == tue)
    card = (await client.get(f"/coaching?d={tue.isoformat()}")).text
    assert f'id="coach-weekly-{one.id}"' in card and f'id="coach-edit-{one.id}"' not in card
    # « Contenu libre (club) », then written by the plan again: one tap each
    assert 'value="free"' in card and "Contenu libre (club)" in card and 'name="fixed_name"' not in card
    url = f"/coaching/sessions/{one.id}/weekly/content"
    r = await client.post(url, data={"value": "free"}, headers=HTMX)
    assert "Séance écrite par le plan" in r.text and "Son contenu est le tien" in r.text and 'name="fixed_name"' in r.text
    await db_session.refresh(plan)
    assert co.fixed_of(plan)[0] == cp.Fixed(1, 75, cp.FREE_NAME)
    await client.post(f"/coaching/sessions/{one.id}/weekly", data={"fixed_day": "1", "fixed_minutes": "70"}, headers=HTMX)
    await db_session.refresh(plan)
    assert co.fixed_of(plan)[0] == cp.Fixed(1, 70, cp.FREE_NAME), "no name typed: its content stays the athlete's"
    r = await client.post(url, data={"value": "plan"}, headers=HTMX)
    assert "Contenu libre (club)" in r.text and "Séance écrite par le plan" not in r.text
    await client.post(f"/coaching/sessions/{one.id}/weekly", data={"fixed_day": "1", "fixed_minutes": "65",
                                                                   "fixed_name": "Piste"}, headers=HTMX)
    club = _weekly(await _rows(db_session, athlete), same_today, 1)
    assert club and {(r.minutes, r.structure["name"]) for r in club} == {(65, "Piste")}
    r = await client.post(f"/coaching/sessions/{club[0].id}/weekly", data={"fixed_day": "6", "fixed_minutes": "65"},
                          headers=HTMX)
    assert "Ta sortie longue est le dimanche" in r.text
    # « Pas cette semaine »: that day only, and it does not come back at the next reading
    one = next(r for r in club if r.day == tue)
    await client.post(f"/coaching/sessions/{one.id}/delete", headers=HTMX)
    await client.get("/coaching")
    left = {r.day for r in _weekly(await _rows(db_session, athlete), same_today, 1)}
    assert tue not in left and tue + timedelta(weeks=2) in left
    # « Ne plus répéter »: the plan places its own sessions again, the other weekly one stays
    other = next(r for r in _weekly(await _rows(db_session, athlete), same_today, 1) if r.day > tue)
    await client.post(f"/coaching/sessions/{other.id}/weekly/stop", headers=HTMX)
    await db_session.refresh(plan)
    assert plan.fixed == {"weekly": [{"day": 3, "minutes": 75, "name": "Club"}], "declined": [1]}
    rows = await _rows(db_session, athlete)
    assert not _weekly(rows, same_today, 1) and _weekly(rows, same_today, 3)


async def test_the_plan_made_again_keeps_them_and_refuses_what_they_do_not_fit(client, people, beta, db_session,
                                                                               same_today):
    athlete = people.athlete
    plan = await _plan(client, db_session, athlete)
    co.add_fixed(plan, cp.Fixed(2, 75, "Piste"))
    await db_session.flush()
    query = {"intent": cp.PROGRESSER, "goal": "none", "days": ["1", "3", "5", "6"], "long_day": "6", "base": "240"}
    r = await client.get("/coaching/apercu", params=query, headers=HTMX)
    assert "mercredi : Piste 1 heure 15" in r.text, "the week drawn follows them"
    r = await client.get("/coaching/apercu", params={**query, "days": ["1", "2", "5"], "long_day": "2"}, headers=HTMX)
    assert "Ta sortie longue est le mercredi" in r.text
    assert (await client.post("/coaching/plan", data=query)).status_code == 303
    await db_session.refresh(plan)
    assert co.fixed_of(plan) == (cp.Fixed(2, 75, "Piste"),)


async def test_a_follower_sets_one_only_where_they_may_edit(client, people, beta, db_session, same_today):
    from app.models.coaching import CoachingLink

    athlete, coach = people.athlete, people.coach
    plan = await _plan(client, db_session, athlete)
    link = CoachingLink(athlete_id=athlete.id, coach_id=coach.id, can_edit=False)
    db_session.add(link)
    await db_session.flush()
    _as(client, coach)
    wed = cp.monday_of(same_today) + timedelta(weeks=1, days=2)
    data = {"day": wed.isoformat(), "minutes": "60", "weekly": "1", "name": "Club"}
    base = f"/coaching/athletes/{athlete.id}/sessions"
    assert (await client.post(base, data=data, headers=HTMX)).status_code in (403, 404)
    assert co.fixed_of(plan) == ()
    link.can_edit = True
    await db_session.flush()
    assert (await client.post(base, data=data, headers=HTMX)).status_code == 200
    await db_session.refresh(plan)
    assert co.fixed_of(plan) == (cp.Fixed(2, 60, "Club"),)


async def test_a_follower_the_feed_and_the_export_see_it_like_any_session(client, people, beta, db_session,
                                                                         same_today):
    from app.dependencies import get_current_user
    from app.models.coaching import CoachingLink
    from app.services import data_export

    athlete, coach = people.athlete, people.coach
    plan = await _plan(client, db_session, athlete)
    co.add_fixed(plan, cp.Fixed(2, 75, "VMA club"))
    await db_session.flush()
    await client.get("/coaching")
    club = [r for r in _on(await _rows(db_session, athlete), same_today, 2) if cp.is_fixed(r.structure)][0]
    assert (await data_export.coaching(db_session, athlete))["plan"]["fixed"] == {
        "weekly": [{"day": 2, "minutes": 75, "name": "VMA club"}]}
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db_session.flush()
    _as(client, coach)
    followed = (await client.get(f"/coaching/athletes/{athlete.id}?d={club.day.isoformat()}")).text
    assert '<p class="pf-cal-one"><span>1h15</span>' in followed and ">VMA club<" in followed and "Chaque mercredi" in followed
    client._transport.app.dependency_overrides.pop(get_current_user)
    feed = (await client.get(f"/coaching/cal/{plan.feed_token}.ics")).text
    assert "SUMMARY:VMA club 1h15" in feed
    _as(client, athlete)
    await client.post("/coaching/stop")
    assert await db_session.scalar(select(CoachingPlan.id)) is None


async def test_a_low_morning_leaves_the_club_session_alone(client, people, beta, db_session, same_today,
                                                           monkeypatch):
    """The form turns the day's hard session into a footing on a low morning — never the club's: the athlete
    decided it (« Alléger aujourd'hui » stays theirs to tap)."""
    athlete = people.athlete
    plan = await _plan(client, db_session, athlete)
    if plan.long_day == same_today.weekday() or len(set(plan.weekdays) | {same_today.weekday()}) > 6:
        pytest.skip("today is the long run's day")
    co.add_fixed(plan, cp.Fixed(same_today.weekday(), 75, "Club"))
    await db_session.flush()
    await client.get("/coaching")
    rows = await _rows(db_session, athlete)
    today_rows = [r for r in rows if r.day == same_today and cp.is_fixed(r.structure)]
    assert today_rows
    c = await co.clock(db_session, athlete)
    inp = co.inputs(plan, cp.Goal())
    co.lighten_today(db_session, plan, rows, inp, c)
    assert cp.is_fixed(today_rows[0].structure) and today_rows[0].kind == cp.QUALITY and not today_rows[0].form



async def test_a_low_morning_lightens_one_the_plan_writes(client, people, beta, db_session, same_today):
    """Its content is the plan's: it follows the form as the plan's own sessions; moved, it does not come back
    every week on its new day."""
    athlete = people.athlete
    plan = await _plan(client, db_session, athlete)
    if plan.long_day == same_today.weekday() or len(set(plan.weekdays) | {same_today.weekday()}) > 6:
        pytest.skip("today is the long run's day")
    co.add_fixed(plan, cp.Fixed(same_today.weekday(), 75))
    await db_session.flush()
    await client.get("/coaching")
    rows = await _rows(db_session, athlete)
    one = next(r for r in rows if r.day == same_today and cp.is_weekly(r.structure))
    out = co.lighten_today(db_session, plan, rows, co.inputs(plan, cp.Goal()), await co.clock(db_session, athlete))
    assert one.kind == cp.FOOTING and one.form == cp.LIGHTENED
    assert not [r for r in out if r.form == cp.MOVED and cp.is_weekly(r.structure)]


def test_the_agenda_gives_the_club_session_no_time_and_offers_no_other():
    """The club's hour is the club's: « Mon agenda » places the plan's sessions and leaves the fixed one alone."""
    from types import SimpleNamespace

    from app.models.coaching import CoachingSession
    from app.services import coaching_agenda as ag
    from app.services import coaching_slots as cs

    today = date(2026, 11, 23)
    fixed = cp.Fixed(2, 75, "Séance club")

    def row(day, structure, kind):
        return CoachingSession(plan_id=1, user_id=1, day=day, auto_day=day, kind=kind, minutes=60, structure=structure,
                               status="planned", pinned=False, origin="auto", manual=False, seq=0, slot_chosen=False)
    club = row(today + timedelta(days=2), cp.fixed_structure(fixed), cp.QUALITY)
    footing = row(today + timedelta(days=1), cp.default_structure(cp.FOOTING, 60), cp.FOOTING)
    plan = SimpleNamespace(weekdays=(1, 2, 6), moments=None)
    ag.place([club, footing], cs.Agenda(), plan, today, 0, None, lambda r: True, lambda r: None)
    assert footing.slot_min is not None, "a session of the plan gets its time"
    assert (club.slot_min, club.slot_flag, club.day) == (None, None, today + timedelta(days=2))


def test_its_words_assume_no_club():
    """The owner, 26 Nov 2026: « On ne sait pas si c'est une sortie club ». The name given by default, its line,
    its board word say nothing of a club; a plan kept with a name of before (« Séance club », « Séance fixe »)
    reads as today's."""
    assert (cp.FIXED_NAME, cp.FIXED_TEXT) == ("Séance intense", "Son contenu est le tien.")
    s = cp.fixed_structure(cp.Fixed(2, 75))
    assert cp.title(cp.QUALITY, s) == "Séance intense" and cv.short_title(cp.QUALITY, s) == "Séance"
    for before in ("Séance club", "Séance fixe", "Séance dure"):
        plan = SimpleNamespace(fixed={"day": 2, "minutes": 75, "name": before})
        assert co.fixed_of(plan) == (cp.Fixed(2, 75, cp.FIXED_NAME),)
    typed = SimpleNamespace(fixed={"weekly": [{"day": 2, "minutes": 75, "name": "Séance club"}]})
    assert co.fixed_of(typed)[0].name == "Séance club", "typed since: the athlete's own name"
    plan.fixed["name"] = "Piste du mercredi"
    assert co.fixed_of(plan)[0].name == "Piste du mercredi" and cv.short_title(
        cp.QUALITY, cp.fixed_structure(co.fixed_of(plan)[0])) == "Piste"
