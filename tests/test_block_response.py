"""Coaching › Progression par bloc (app/services/block_response.py, docs/progression-par-bloc.md)."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import block_response as br
from app.services import coaching_plan as cp

START = date(2026, 11, 2)  # a Monday: week 0
AFTER = START + timedelta(weeks=4)  # the Monday after the first block
REF = 190.0  # easy: 155.8 bpm at most


def run(day, hr=140.0, pace=330, km=8, grade=0.0, ident=1, **kw):
    splits = tuple((pace / 60, 1.0, hr, grade) for _ in range(km))
    base = dict(id=ident, sport="Run", minutes=pace * km / 60, day=day, km=float(km), dplus=20.0, hr=hr,
                speed=1000 / pace, start=datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc), indoor=False,
                feels=10.0, temp=None, splits=splits, is_race=False, workout_type=None)
    return SimpleNamespace(**{**base, **kw})


def block(*values):
    return br.Block(START, AFTER, tuple(values))


def inputs(**kw):
    base = dict(days=(1, 3, 5, 6), long_day=6, base=200, start_monday=START, intent=cp.PROGRESSER, level=cp.REGULIER)
    return cp.Inputs(**{**base, **kw})


# ── the measure ─────────────────────────────────────────────────────────────

def test_only_comparable_runs_are_read():
    today = AFTER
    keep = run(START)
    out = [run(START, feels=28.0), run(START, indoor=True), run(START, is_race=True), run(START, workout_type=3),
           run(START, km=4), run(START, hr=160.0), run(START, sport="Ride"), run(START - timedelta(days=400)),
           run(START, grade=0.08)]
    # intervals: fast and slow km in turn, never a constant speed
    fast = tuple(((240 if i % 2 else 390) / 60, 1.0, 145.0, 0.0) for i in range(8))
    found = br.points([keep, *out, run(START, splits=fast)], REF, today)
    assert [p.day for p in found] == [START] and found[0].speed == pytest.approx(1000 / 330)
    assert br.points([keep], None, today) == []


def test_a_climb_is_brought_to_the_flat():
    up = br.points([run(START, grade=0.03)], REF, AFTER)[0]
    assert up.speed > 1000 / 330


def test_a_run_without_grade_counts_only_when_flat():
    assert br.points([run(START, grade=None)], REF, AFTER)
    assert not br.points([run(START, grade=None, dplus=400.0)], REF, AFTER)


def test_runs_without_splits_are_read_by_their_averages():
    assert len(br.points([run(START, splits=()), run(START, splits=(), dplus=400.0)], REF, AFTER)) == 1


def test_the_same_athlete_at_two_paces_reads_the_same():
    """A run faster by 20 s/km with the heart rate that goes with it says nothing of progress."""
    found = br.points([run(START + timedelta(days=i), hr=140 + (330 - p) / 4, pace=p, ident=i)
                       for i, p in enumerate((330, 310, 350, 320, 340, 330, 315, 345))], REF, AFTER)
    b = br.Reader(found).block(START, AFTER)
    assert max(b.values) - min(b.values) < 1.0


# ── the verdict ─────────────────────────────────────────────────────────────

def test_the_verdicts():
    before = block(*[140.0] * 10)
    # 3 % typical error over 10 + 10 runs: 1.34 %, 1.9 bpm
    assert br.error(before, before) == pytest.approx(0.03 * 140 * (2 / 10) ** 0.5)
    assert br.verdict(before, block(*[137.0] * 10)) == br.PROGRES
    assert br.verdict(before, block(*[139.0] * 10)) == br.STABLE
    assert br.verdict(before, block(*[143.0] * 10)) == br.HAUSSE


def test_too_few_or_too_noisy_runs_say_nothing():
    before = block(*[140.0] * 10)
    assert br.verdict(before, block(130.0, 130.0, 130.0)) == br.FLOU
    # four runs each: an error of 2.1 %: a stable block cannot be told from one not seen
    assert br.verdict(block(*[140.0] * 4), block(*[140.0] * 4)) == br.FLOU
    assert br.verdict(before, block(*[125.0, 155.0] * 5)) == br.FLOU


# ── what follows ────────────────────────────────────────────────────────────

def dose(inp=None, done=200, facts=(), low=(), targets=None):
    inp = inp or inputs()
    weeks = [START + timedelta(weeks=i) for i in range(4)]
    return br.next_dose(inp, START, AFTER, targets or cp.week_targets(inp, AFTER), list(facts),
                        {m: done for m in weeks}, {m: 200 for m in weeks}, list(low))


def test_a_block_really_run_without_fatigue_gets_a_dose():
    assert dose() is None


def test_nothing_is_added_without_a_followed_block_or_with_fatigue():
    assert dose(done=150) == br.SUIVI
    felt = cp.Fact(START + timedelta(days=9), cp.FOOTING, "done", 4)
    assert dose(facts=[felt]) == br.FATIGUE
    assert dose(low=[AFTER - timedelta(days=k) for k in (1, 2, 3)]) == br.FATIGUE
    eased = inputs(adaptations={(START + timedelta(weeks=1)).isoformat(): {"reason": "ressenti", "factor": 0.8}})
    assert dose(eased) == br.FATIGUE
    recovery = inputs(adaptations={START.isoformat(): {"reason": cp.RECOVERY, "factor": 0.6}})
    assert dose(recovery) == br.REGLES


@pytest.mark.parametrize("kw", [
    {"intent": cp.ENTRETIEN}, {"level": cp.DEBUTANT}, {"intent": None},
    {"intent": cp.COURSE, "goal": cp.Goal(race_day=AFTER + timedelta(days=10), race_minutes=300)},
    {"peak": 300, "fixed": cp.Fixed(3, 75)},
    {"start_monday": START - timedelta(weeks=8), "doses": (START - timedelta(weeks=4), START)},
])
def test_plans_that_never_add(kw):
    assert not cp.may_add(inputs(**kw), AFTER)


def test_a_dose_raises_the_ceiling_and_the_repetitions_never_the_limits():
    # a base near its ceiling: « Progresser », 1.5 × 200 = 300 min
    today = START + timedelta(weeks=8)
    plain, more = inputs(), inputs(doses=(today,))
    a, b = cp.week_targets(plain, today + timedelta(weeks=10)), cp.week_targets(more, today + timedelta(weeks=10))
    assert max(x["target"] for x in a.values()) == 300 and max(x["target"] for x in b.values()) == 330
    assert all(a[m]["target"] == b[m]["target"] for m in a if m < today)  # the weeks behind never change
    loading = [b[m]["target"] for m in sorted(b) if not b[m]["light"]]
    assert all(y <= x * (1 + cp.GROWTH) + cp.STEP for x, y in zip(loading, loading[1:]))
    early = replace(more, doses=(AFTER,))
    hard = lambda w: sum(cp.hard_minutes(s.structure) for s in w.sessions)  # noqa: E731
    wa, wb = cp.build(plain, AFTER), cp.build(early, AFTER)
    assert sum(map(hard, wb)) > sum(map(hard, wa))
    assert all(hard(w) <= cp.HARD_SHARE * w.minutes + 1e-6 for w in wb)
    assert cp.doses_at(replace(more, doses=tuple(START + timedelta(weeks=k) for k in range(1, 6))), today) == cp.DOSE_MAX


def test_a_dose_that_would_change_nothing_is_not_given():
    assert br._changes(inputs(), AFTER)
    assert not br._changes(inputs(intent=cp.ENTRETIEN, peak=200), AFTER)


def test_the_peak_the_athlete_chose_stays():
    inp = inputs(peak=250, doses=(AFTER,))
    assert max(x["target"] for x in cp.week_targets(inp, AFTER + timedelta(weeks=12)).values()) == 250


def test_the_blocks_follow_the_lighter_weeks():
    until = START + timedelta(weeks=9)
    assert cp.blocks(inputs(), until) == [(START, AFTER), (AFTER, AFTER + timedelta(weeks=4))]
    # a restart in the third week opens a new block
    again = START + timedelta(weeks=2)
    restart = inputs(adaptations={again.isoformat(): {"reason": "reprise", "base": 100}})
    assert cp.blocks(restart, until) == [(again, again + timedelta(weeks=4))]


# ── kept on the plan, and drawn ─────────────────────────────────────────────

def history(before=140.0, during=140.0):
    days = [START - timedelta(days=28 - 2 * i) for i in range(14)] + [START + timedelta(days=2 * i) for i in range(14)]
    return [run(d, hr=(before if d < START else during) + (-1) ** i, ident=i + 1) for i, d in enumerate(days)]


async def settled(monkeypatch, runs, today=AFTER, plan=None, inp=None, **kw):
    async def reader(db, user, day, zone):
        return br.Reader(br.points(runs, REF, day))

    monkeypatch.setattr(br, "_reader", reader)
    plan = plan or SimpleNamespace(block_responses=None)
    weeks = {START + timedelta(weeks=i): 200 for i in range(4)}
    changed = await br.settle(None, plan, None, inp or inputs(), [], weeks, weeks, [],
                              SimpleNamespace(today=today, zone=None))
    return changed, plan


async def test_a_stable_block_is_kept_with_its_dose(monkeypatch):
    changed, plan = await settled(monkeypatch, history())
    assert changed and plan.block_responses == {AFTER.isoformat(): {"verdict": br.STABLE, "dose": True}}
    # read once: later runs never change it
    assert not (await settled(monkeypatch, history(during=120.0), plan=plan))[0]


async def test_a_block_that_worked_changes_nothing(monkeypatch):
    _, plan = await settled(monkeypatch, history(during=134.0))
    assert plan.block_responses == {AFTER.isoformat(): {"verdict": br.PROGRES, "dose": False}}


async def test_a_late_run_settles_an_unclear_block_and_past_blocks_are_never_judged(monkeypatch):
    _, plan = await settled(monkeypatch, history()[:16])
    assert plan.block_responses[AFTER.isoformat()]["verdict"] == br.FLOU
    assert (await settled(monkeypatch, history(), today=AFTER + timedelta(days=3), plan=plan))[0]
    assert plan.block_responses[AFTER.isoformat()]["verdict"] == br.STABLE
    changed, late = await settled(monkeypatch, history(), today=AFTER + timedelta(days=8))
    assert not changed and late.block_responses is None
    changed, _ = await settled(monkeypatch, history(), inp=inputs(sport=cp.BIKE))
    assert not changed


def test_the_card():
    reader = br.Reader(br.points(history(during=134.0), REF, AFTER))
    c = br.build_card(reader, inputs(), AFTER, {AFTER.isoformat(): {"verdict": br.PROGRES, "dose": False}})
    assert c["pace"] == "5:30" and c["text"] == br.SAID[br.PROGRES]
    assert [t["name"] for t in c["tiles"]] == ["Avant", "Bloc 1", "Bloc 2"]
    assert [t["bpm"] for t in c["tiles"]] == [140, 134, None]
    assert c["tiles"][1]["change"] == "−6" and c["tiles"][1]["tone"] == "up"
    assert c["tiles"][2]["running"] and c["tiles"][2]["runs"] == 0 and c["need"] == br.MIN_RUNS
    # « Avant » without enough runs has nothing to say: the card starts at the first block measured
    late = br.Reader([p for p in reader.found if p.day >= inputs().start_monday])
    assert [t["name"] for t in br.build_card(late, inputs(), AFTER, None)["tiles"]] == ["Bloc 1", "Bloc 2"]
    assert br.build_card(br.Reader([]), inputs(), AFTER, None) is None


async def test_the_page_shows_it_to_the_athlete_and_the_plan_adds(client, db_session, monkeypatch, same_today):
    """The whole way: 8 weeks of runs at the same heart rate, a plan whose first block just ended."""
    from app.models.coaching import CoachingPlan, CoachingSession
    from app.models.user import User
    from tests.test_coaching import _as, _plan, _run

    monkeypatch.setattr(db_session, "commit", db_session.flush)
    user = User(email="bloc@x.fr", email_verified=True, firstname="Léa", timezone="UTC", max_heart_rate=190)
    db_session.add(user)
    await db_session.flush()
    monday = cp.monday_of(same_today)
    for k in range(28):
        a = _run(user, monday - timedelta(days=2 * k + 1), 50, k)
        a.distance, a.average_speed, a.average_heartrate, a.max_heartrate = 9000, 3.0, 140 + (-1) ** k, 150
        a.splits_metric = [{"distance": 1000, "moving_time": 333, "average_heartrate": 140 + (-1) ** k,
                            "elevation_difference": 0}] * 9
        db_session.add(a)
    await db_session.flush()
    plan: CoachingPlan = await _plan(client, db_session, user)
    plan.start_monday, plan.intent, plan.level = monday - timedelta(weeks=4), cp.PROGRESSER, cp.REGULIER
    for w in range(4):
        db_session.add(CoachingSession(plan_id=plan.id, user_id=user.id, day=plan.start_monday + timedelta(weeks=w),
                                       auto_day=plan.start_monday + timedelta(weeks=w), kind=cp.FOOTING, minutes=150,
                                       structure=cp.steady(150, 2), status="done", ressenti=2))
    await db_session.flush()
    page = await _as(client, user).get("/coaching")
    assert page.status_code == 200 and "progression-blocs" not in page.text  # it is Santé's (owner, 22 Dec 2026)
    assert plan.block_responses == {monday.isoformat(): {"verdict": br.STABLE, "dose": True}}
    sante = (await _as(client, user).get("/sante")).text
    assert 'id="progression-blocs"' in sante and br.STABLE_SAID[None] in sante
