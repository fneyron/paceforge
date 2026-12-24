"""Coaching: the plan's rules (app/services/coaching_plan.py, docs/coaching.md), as properties over many inputs —
every set of available days, bases from 1 h to 10 h, races on every weekday from 1 to 30 weeks away, road and
trail, and no race at all. Each value is pinned here with its mark — a study's, a figure of ours (H), a practical
choice: changing one is a decision, and a rule ships with its study or says it has none (owner, 22 Nov. 2026)."""
import itertools
import re
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.services import coaching_plan as cp
from app.services import coaching_view as cv
from app.services import race_prep as rp

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 11, 21)  # a Saturday
M0 = cp.monday_of(TODAY)

DAY_SETS = [days for n in range(2, 7) for days in itertools.combinations(range(7), n)]
BASES = (60, 95, 150, 180, 240, 300, 420, 600)


def _inputs(days, base, race=None, minutes=300, trail=True, long_day=None, adaptations=None, start=M0):
    goal = cp.Goal(race, minutes, trail, 1, "Trail des Crêtes") if race else cp.Goal()
    return cp.Inputs(tuple(days), cp.default_long_day(days) if long_day is None else long_day, base, start, goal,
                     adaptations or {})


def _cases():
    """A wide sample: every day set with a few bases and goals (≈ 1 500 plans)."""
    races = [None] + [TODAY + timedelta(days=d) for d in (9, 20, 33, 54, 75, 100, 124, 150, 210)]
    for i, days in enumerate(DAY_SETS):
        for j in range(3):
            base = BASES[(i + 3 * j) % len(BASES)]
            race = races[(i + j) % len(races)]
            minutes = (55, 240, 600, 1500)[(i + j) % 4]
            for long_day in {cp.default_long_day(days), days[0]}:
                yield _inputs(days, base, race, minutes, trail=(i + j) % 2 == 0, long_day=long_day)


CASES = list(_cases())


def _training(week):
    return [s for s in week.sessions if s.kind != cp.RACE]


# ── every value, pinned and marked ──────────────────────────────────────────

# a figure of PaceForge's: a study backs the principle, or none does — its line says (H)
FIGURES = {
    "GROWTH": 0.10, "LIGHT_EVERY": 4, "LIGHT_FACTOR": 0.75, "SPECIFIC_WEEKS": (6, 8), "SPECIFIC_LONG_FROM": 16,
    "CEILING": (150, 0.7), "CEILING_RANGE": (180, 720), "FREE_CEILING": (1.5, 180, 480), "LONG_SHARE": 0.35,
    "LONG_RACE_SHARE": 0.55, "LONG_CAP_RANGE": (120, 210), "FREE_LONG_CAP": 150, "NO_LONG_BEFORE_RACE": 3,
    "QUALITY_FROM_DAYS": 2, "QUALITY_MIN_WEEK": 75, "QUALITY_FROM_DAYS_BEFORE": 3, "TWO_QUALITY": (5, 240), "REP_EVERY": 2, "ADAPT_FACTOR": 0.8, "SIGNAL_FROM": 4,
    "SIGNAL_DAYS": 7, "MISSED_FROM": 2, "CLIMB_START": 0.6, "CLIMB_RATE_CAP": 500, "CLIMB_MIN": 100,
    "FORM_FOOTING_SHARE": 0.6, "FORM_FOOTING_CAP": 45, "FORM_LOW_COUNT": 3, "FORM_LOW_DAYS": 5,
    # the profiles (docs/coaching.md › « Les profils »)
    "FORME_FLOOR": 75, "FORME_GROWTH": 0.0, "FORME_LIGHT": None, "FORME_LONG_CAP": 90, "FORME_REPS": "fewest",
    "DOSE_CEILING": 0.10, "DOSE_REPS": 1, "DOSE_MAX": 2, "NOVICE": (8, 75), "TRAINED": (10, 3, 240, 90), "NOVICE_EASY_WEEKS": 8, "NOVICE_MAX_DAYS": 4,
    "TAPER_LAST": (2, 40), "SECOND_DAY": 0.7, "BIKE_SECOND_DAY": 1.0,
}
# not a training decision: how far ahead to write, a rounding, a stable reading — its line says « choix pratique »
PRACTICAL = {
    "STEP": 5, "WEEK_FLOOR": 60, "HORIZON_WEEKS": 24, "BLOCK_WEEKS": 12, "START_CHOICES": (60, 120, 180, 240, 300),
    "BASE_RANGE": (60, 900), "RACE_TIME_STEP": 15, "CLIMB_STEP": 50, "LEVEL_WEEKS": 12, "NOVICE_NO_HISTORY": 120,
    "PEAK_RANGE": (180, 1500), "BIKE_PEAK_RANGE": (180, 2100), "PEAK_STEP": 30, "BIKE_WEEKDAY_MIN": 60,
    "WEEKDAY_CHOICES": (45, 60, 75, 90, 120, 150, 180),
}
# the value is a study's: its line names it, and the study is in the document's sources with its DOI
CITED = {
    "MIN_SESSION": (30, "Garber 2011"), "SPIKE": (0.10, "Frandsen 2025"), "SPIKE_DAYS": (30, "that study"),
    "HARD_SHARE": (0.20, "Muñoz 2014"), "RECUP_CAP": (70, "Haugen 2022"), "LONG_NAMED": ((45, 75), "Haugen 2022"),
    "PEAK_LONG_CAP": (255, "Jaén-Carrillo 2024"), "BIKE_PEAK_LONG_CAP": (360, "Tønnessen 2024"),
    "BIKE_RECUP_CAP": (120, "Tønnessen 2024"), "BIKE_WEEKDAY_AUTO": (120, "Tønnessen 2024"),
}


def _line(name):
    source = (ROOT / "app/services/coaching_plan.py").read_text(encoding="utf-8")
    return next(ln for ln in source.splitlines() if re.match(rf"{name}\s*=", ln))


@pytest.mark.parametrize("name,value", FIGURES.items())
def test_each_figure_of_ours_is_pinned_and_marked_h(name, value):
    assert getattr(cp, name) == value
    assert "(H)" in _line(name), f"{name} is a figure no study fixes: its line says (H)"


@pytest.mark.parametrize("name,value", PRACTICAL.items())
def test_each_practical_choice_is_pinned_and_says_so(name, value):
    assert getattr(cp, name) == value
    assert "choix pratique" in _line(name) and "(H)" not in _line(name)


@pytest.mark.parametrize("name,expected", CITED.items())
def test_each_value_taken_from_a_study_names_it(name, expected):
    value, study = expected
    assert getattr(cp, name) == value
    assert study in _line(name) and "(H)" not in _line(name)


def test_every_study_the_rules_name_is_in_the_sources_with_its_doi():
    """A rule ships with its study: each « Name 2013 » written in the rules' module is a line of the document's
    « Sources », with a DOI or a PubMed link."""
    source = (ROOT / "app/services/coaching_plan.py").read_text(encoding="utf-8")
    doc = (ROOT / "docs/coaching.md").read_text(encoding="utf-8")
    sources = doc[doc.index("## Sources"):]
    named = set(re.findall(r"([A-ZÀ-Ý][\w-]+(?: (?:&|et) [A-ZÀ-Ý][\w-]+)?) ((?:19|20)\d\d)\b", source))
    assert len(named) >= 20, named
    entries = [e for e in re.split(r"\n- ", sources) if re.search(r"\((?:19|20)\d\d\)", e)]
    for name, year in sorted(named):
        first = name.split(" ")[0]
        entry = next((e for e in entries if e.lstrip().startswith(first) and f"({year})" in e), None)
        assert entry, f"{name} {year} is named in the rules and missing from the sources"
        assert "https://doi.org/" in entry or "https://pubmed.ncbi.nlm.nih.gov/" in entry or "sportsci.org" in entry, entry


def test_the_cited_rules_are_the_race_pages():
    """The taper is race_prep's (Bosquet 2007; Mujika 2003), not a copy; the hard share is Seiler's 20 %, counted in
    time as Muñoz 2014 did."""
    assert (rp.TAPER_SHARE_EARLY, rp.TAPER_SHARE_LATE, rp.TAPER_DAYS) == ((0.55, 0.70), (0.35, 0.50), 14)
    assert cp.HARD_SHARE == 0.20
    doc = (ROOT / "docs/coaching.md").read_text(encoding="utf-8")
    for source in ("Bosquet", "Mujika", "Seiler", "Muñoz", "(H)", "choix pratique"):
        assert source in doc


# ── properties over many inputs ─────────────────────────────────────────────

def test_the_sample_is_wide():
    assert len(CASES) > 250 and {len(c.days) for c in CASES} == {2, 3, 4, 5, 6}


@pytest.mark.parametrize("inp", CASES[::1])
def test_every_plan_keeps_the_rules(inp):
    weeks = cp.build(inp, TODAY)
    rd = inp.goal.race_day
    assert weeks, "a plan always has weeks while the race is ahead"
    assert weeks[0].monday == M0 and all(b.monday - a.monday == timedelta(weeks=1) for a, b in zip(weeks, weeks[1:]))
    assert len(weeks) == (cp.BLOCK_WEEKS if rd is None else min(cp.HORIZON_WEEKS, (cp.monday_of(rd) - M0).days // 7 + 1))
    sessions = [s for w in weeks for s in w.sessions]
    # one session a day at most, every duration a multiple of 5
    assert len({s.day for s in sessions}) == len(sessions)
    for w in weeks:
        for s in _training(w):
            assert s.day.weekday() in inp.days, "only on the available days"
            assert s.minutes >= cp.MIN_SESSION and s.minutes % cp.STEP == 0, "never under 30 min, to 5 min"
            assert cp.monday_of(s.day) == w.monday
            assert sum(step.get("min", 0) or step["reps"] * step["effort"] + (step["reps"] - 1) * step["recup"]
                       for step in s.structure["steps"]) == s.minutes, "the structure adds up to the duration"
        easy = [s for s in _training(w) if s.kind in (cp.FOOTING, cp.RECUP, cp.LONG)]
        # the week's sessions add up to its target (nothing lost in the rounding) — or every easy session is as long
        # as the single-session rule lets it be, and the week asks for less than its target
        if _training(w):
            assert w.minutes == w.target or (
                w.limit and w.minutes < w.target and all(s.minutes == w.limit for s in easy)), (w.index, w.limit)
        # no session more than 10 % longer than the longest of the 30 days before the week (Frandsen 2025)
        before = [x.minutes for x in sessions if x.kind != cp.RACE
                  and w.monday - timedelta(days=cp.SPIKE_DAYS) <= x.day < w.monday]
        assert w.limit == cp.session_limit(max(before, default=None), taper=w.phase == "affutage")
        if w.limit:
            assert all(s.minutes <= w.limit for s in _training(w)), (w.index, w.limit)
        # at most 20 % of the week in hard efforts
        hard = sum(cp.hard_minutes(s.structure) for s in _training(w))
        assert hard <= cp.HARD_SHARE * w.minutes + 1e-9
        # the long run on its day, never longer than its cap
        longs = [s for s in _training(w) if s.kind == cp.LONG]
        assert len(longs) <= 1
        for s in longs:
            assert s.day.weekday() == inp.long_day and s.minutes <= cp.long_cap(inp.goal)
            assert s.minutes >= max((x.minutes for x in _training(w) if x.kind in (cp.FOOTING, cp.RECUP)), default=0) or (
                s.minutes == cp.long_cap(inp.goal)), "the long run is the longest easy session, unless capped"
        # quality: none under 3 available days, one from 3, two only from 5 days and a 4-h base
        quality = [s for s in _training(w) if s.kind in (cp.QUALITY, cp.HILLS)]
        most = 0 if len(inp.days) < 3 else 2 if len(inp.days) >= 5 and inp.base >= 240 else 1
        assert len(quality) <= most
    # never two hard days in a row (quality, long run, race), across the weeks too
    hard_days = sorted(s.day for s in sessions if s.kind in cp.HARD)
    assert all((b - a).days >= 2 for a, b in zip(hard_days, hard_days[1:])), hard_days
    # the race day is a « Course » session, the last one
    if rd is not None and cp.monday_of(rd) <= weeks[-1].monday:
        race = [s for s in sessions if s.kind == cp.RACE]
        assert [s.day for s in race] == [rd] and race[0].minutes == round(inp.goal.race_minutes)
        assert max(s.day for s in sessions) == rd, "nothing after the race"
        assert not [s for s in sessions if s.kind == cp.LONG and 0 < (rd - s.day).days <= cp.NO_LONG_BEFORE_RACE]
    else:
        assert not [s for s in sessions if s.kind == cp.RACE]


@pytest.mark.parametrize("inp", CASES[::2])
def test_weekly_volume_grows_within_the_cap_with_a_lighter_fourth_week(inp):
    rd = inp.goal.race_day
    until = (cp.taper_start(rd) - timedelta(weeks=1)) if rd else M0 + timedelta(weeks=30)
    targets = cp.week_targets(inp, M0 + timedelta(weeks=30))
    weeks = [(m, t) for m, t in sorted(targets.items()) if m <= until]
    top = cp.ceiling(inp.goal, inp.base)
    assert top >= inp.base
    best = None  # the highest loading week so far
    for k, (m, info) in enumerate(weeks):
        target = info["target"]
        assert target >= cp.WEEK_FLOOR and target % 5 == 0 and target <= top + 2.5
        assert info["light"] == (k % 4 == 3)
        if k == 0:
            assert target == cp.round5(max(inp.base, cp.WEEK_FLOOR)), "the plan starts at the athlete's base"
        if info["light"]:
            assert target <= max(cp.round5(best * cp.LIGHT_FACTOR) + 5, cp.WEEK_FLOOR), "the 4th week is lighter"
            assert target < best or best <= cp.WEEK_FLOOR
        else:
            if best is not None:
                assert target <= best * (1 + cp.GROWTH) + 5, "never more than +10 % over the last loading week"
                assert target >= best - 5, "a loading week never goes down"
            best = target


@pytest.mark.parametrize("weekday", range(7))
@pytest.mark.parametrize("base", (120, 200, 330))
def test_the_taper_follows_the_race_pages_bands(weekday, base):
    race = M0 + timedelta(weeks=10, days=weekday)
    inp = _inputs((1, 3, 5, 6), base, race)
    targets = cp.week_targets(inp, cp.monday_of(race))
    first = cp.taper_start(race)
    before = [targets[m]["target"] for m in sorted(targets) if m < first][-4:]
    reference = sorted(before)[1:3]
    reference = sum(reference) / 2  # the median of the 4 weeks before the taper
    for m in sorted(targets):
        band = rp.week_target(reference, m, race)
        if m < first:
            assert band is None
            continue
        if band is None:  # a race on a Monday: its week has no day before it
            assert m == cp.monday_of(race) and targets[m]["target"] == 0
            continue
        lo, hi = band
        assert lo - 2.5 <= targets[m]["target"] <= hi + 2.5, (m, targets[m], band)
        assert not targets[m]["light"]
    weeks = {w.monday: w for w in cp.build(inp, TODAY)}
    for m in sorted(weeks):
        if m >= first:
            assert weeks[m].phase == "affutage"
            quality = [s for s in weeks[m].sessions if s.kind in (cp.QUALITY, cp.HILLS)]
            assert all(s.structure["key"] == "rappels" for s in quality), "intensity kept: short reminders"
    # with enough volume, each taper week keeps its reminder
    if base >= 200:
        assert any(s.kind == cp.QUALITY for s in weeks[first + timedelta(weeks=1)].sessions)


def test_the_phases_run_base_specific_taper_then_the_race():
    race = M0 + timedelta(weeks=20, days=6)
    inp = _inputs((1, 3, 5, 6), 200, race)
    phases = [w.phase for w in cp.build(inp, TODAY)]
    assert phases == ["base"] * 10 + ["specifique"] * 8 + ["affutage"] * 3
    short = [w.phase for w in cp.build(_inputs((1, 3, 5, 6), 200, M0 + timedelta(weeks=9, days=6)), TODAY)]
    assert short == ["base"] + ["specifique"] * 6 + ["affutage"] * 3
    # a race further than 24 weeks away: 24 weeks generated, base first
    far = cp.build(_inputs((1, 3, 5, 6), 200, M0 + timedelta(weeks=40, days=6)), TODAY)
    assert len(far) == 24 and {w.phase for w in far[:10]} == {"base"}
    # no race: 12 weeks of « Progression », extended as the weeks pass
    free = cp.build(_inputs((1, 3, 5, 6), 200), TODAY)
    assert [w.phase for w in free] == ["progression"] * 12
    later = cp.build(_inputs((1, 3, 5, 6), 200), TODAY + timedelta(weeks=5))
    assert later[0].monday == M0 + timedelta(weeks=5) and later[-1].monday == M0 + timedelta(weeks=16)
    assert later[0].index == 5, "the progression still counts from week 0"
    # once the race is behind: nothing
    assert cp.build(_inputs((1, 3, 5, 6), 200, TODAY - timedelta(days=1), start=M0 - timedelta(weeks=8)), TODAY) == []


def test_the_quality_session_follows_its_phase_and_says_its_structure():
    trail = cp.build(_inputs((1, 3, 5, 6), 240, M0 + timedelta(weeks=14, days=6)), TODAY)
    by_phase = {}
    for w in trail:
        for s in w.sessions:
            if s.kind in (cp.QUALITY, cp.HILLS):
                by_phase.setdefault(w.phase, set()).add(s.structure["key"])
    assert by_phase == {"base": {"cotes_courtes", "fartlek"}, "specifique": {"seuil", "cotes_longues"},
                        "affutage": {"rappels"}}
    road = cp.build(_inputs((1, 3, 5, 6), 240, M0 + timedelta(weeks=14, days=6), trail=False), TODAY)
    assert {s.structure["key"] for w in road if w.phase == "specifique" for s in w.sessions
            if s.kind in (cp.QUALITY, cp.HILLS)} == {"seuil", "intervalles"}
    kind, minutes, structure = cp.quality_session("intervalles", 6)
    assert (kind, minutes, structure["text"]) == (cp.QUALITY, 55, "6 × 3 min vite, récup 2 min")
    assert [s["t"] for s in structure["steps"]] == ["echauffement", "bloc", "retour"]
    assert cp.hard_minutes(structure) == 18 and cp.main_level(kind, structure) == 4
    # the repetitions grow through a phase, from the fewest
    seuil = [s.structure["steps"][1]["reps"] for w in trail if w.phase == "specifique" for s in w.sessions
             if s.structure.get("key") == "seuil" and not w.light]
    assert seuil[0] == 2 and seuil == sorted(seuil) and seuil[-1] > seuil[0]


def test_two_quality_sessions_need_five_days_and_a_four_hour_base():
    def count(days, base):
        return max(len([s for s in w.sessions if s.kind in (cp.QUALITY, cp.HILLS)])
                   for w in cp.build(_inputs(days, base), TODAY))
    assert count((1, 2, 3, 4, 6), 240) == 2
    assert count((1, 2, 3, 4, 6), 235) == 1
    assert count((0, 2, 3, 5, 6), 240) == 1, "Wednesday and Thursday are neighbours: no room for two"
    assert count((1, 3, 5, 6), 400) == 1
    assert count((2, 6), 400) == 0 and count((1, 3, 6), 150) == 1


def test_the_same_inputs_give_the_same_plan_whatever_the_day_it_is_asked():
    inp = _inputs((1, 3, 5, 6), 180, M0 + timedelta(weeks=12, days=6))
    first = {s.day: (s.kind, s.minutes, s.structure) for w in cp.build(inp, TODAY) for s in w.sessions}
    for later in (3, 10, 31):
        again = {s.day: (s.kind, s.minutes, s.structure) for w in cp.build(inp, TODAY + timedelta(days=later))
                 for s in w.sessions}
        assert again and all(first[d] == v for d, v in again.items())


# ── one session against the longest run of the last 30 days (Frandsen 2025) ─

def test_a_session_is_held_to_ten_percent_over_the_longest_run_of_the_last_thirty_days():
    assert (cp.SPIKE, cp.SPIKE_DAYS) == (0.10, 30), "the study's threshold and its window"
    assert cp.session_limit(None) is None and cp.session_limit(0) is None, "no run to compare with: no limit"
    # 10 % more, to 5 min, rounded DOWN: 100 → 110, 131 → 144.1 → 140, 60 → 66 → 65
    assert [cp.session_limit(m) for m in (100, 131, 60, 200)] == [110, 140, 65, 220]
    # one step of 5 min is always left (a plan in 5-min steps could not grow under 50 min), never under 30 min
    assert [cp.session_limit(m) for m in (20, 30, 44, 45, 50, 59)] == [30, 35, 45, 50, 55, 60]
    for m in range(50, 400):
        assert m <= cp.session_limit(m) <= m * (1 + cp.SPIKE) + 1e-9, "from 50 min on: never more than 10 %"
    # a week of Affûtage: nothing longer than the longest run before it (its volume comes down: Bosquet 2007)
    assert [cp.session_limit(m, taper=True) for m in (20, 62, 100, 125)] == [30, 60, 100, 125]
    assert cp.session_limit(None, taper=True) is None


def test_a_week_past_its_long_runs_cap_keeps_its_footings():
    """A three-day trail plan (two days and a fixed session on Wednesday) for a race of 12 h 49: once the long run is
    at its cap (3 h 30) and the other run would pass the single-session limit, the week asks for less — it never drops
    that run (it used to: 11 h 25 aimed at, 5 h 05 planned, less than its own lighter weeks). It then holds at the
    fixed session and two runs of the long run's length: 8 h 35 a week, which the calendar explains."""
    race = M0 + timedelta(weeks=25, days=5)
    goal = cp.Goal(race, 769, True, 1, "MaaXi", "objectif", 250.0, 80.0)
    inp = cp.Inputs((0, 2, 6), 6, 300, M0, goal, {}, intent=cp.COURSE, level=cp.REGULIER, fixed=(cp.Fixed(2, 95),))
    weeks = [w for w in cp.build(inp, M0) if w.phase != "affutage"]
    for w in weeks:
        assert len([s for s in w.sessions if s.kind != cp.RACE]) == 3, (w.monday, w.sessions)
        longest = max(s.minutes for s in w.sessions if s.kind == cp.LONG)
        assert all(s.minutes <= longest for s in w.sessions if s.kind in (cp.FOOTING, cp.RECUP)), w.sessions
    for before, w in zip(weeks, weeks[1:], strict=False):
        assert w.light or w.minutes >= before.minutes, [x.minutes for x in weeks]  # never below the week before
    assert max(w.minutes for w in weeks) == 95 + 2 * cp.long_cap_of(inp) == 515


def _sessions(inp, today=TODAY):
    return {s.day: s for w in cp.build(inp, today) for s in w.sessions}


def test_the_real_runs_of_the_last_thirty_days_hold_the_first_week_and_the_plan_grows_from_there():
    """She ran 40 min at most this month and asks for 3 h on three days: no session of 70 min the first week."""
    days, base = (1, 3, 6), 180
    free = _inputs(days, base)
    runs = tuple((TODAY - timedelta(days=d), m) for d, m in ((3, 40), (9, 35), (20, 38), (45, 120)))
    held = cp.Inputs(free.days, free.long_day, free.base, free.start_monday, free.goal, {}, runs)
    was, now = cp.build(free, TODAY), cp.build(held, TODAY)
    assert was[0].limit is None and max(s.minutes for s in was[0].sessions) == 70
    assert now[0].limit == 45 == cp.session_limit(40), "the run of 45 days ago is outside the window"
    assert [s.minutes for s in now[0].sessions] == [45, 45, 45] and now[0].minutes == 135 < now[0].target == 180
    assert [s.kind for s in now[0].sessions] == [cp.FOOTING, was[0].sessions[1].kind, cp.FOOTING], "its quality session stays"
    assert was[0].sessions[2].kind == cp.LONG, "45 min like the other run is no long run (is_long)"
    # then each week reads the sessions the plan wrote before it: 10 % at most, week after week, up to the plan's own
    longest = [max(s.minutes for s in w.sessions) for w in now]
    assert longest[:6] == [45, 50, 55, 60, 65, 70] == [w.limit for w in now[:6]], "5 min a week, here"
    for i, w in enumerate(now[1:], 1):
        before = [s.minutes for x in now[:i] for s in x.sessions if (w.monday - s.day).days <= cp.SPIKE_DAYS]
        assert max(s.minutes for s in w.sessions) <= cp.session_limit(max(before))
    assert all(a.target == b.target for a, b in zip(was, now)), "the weeks' targets are the plan's, untouched"
    # a long run in the window: nothing to hold, the plan is the one without any run recorded
    long = cp.Inputs(free.days, free.long_day, free.base, free.start_monday, free.goal, {},
                     ((TODAY - timedelta(days=6), 95),))
    assert [(s.kind, s.minutes) for s in cp.build(long, TODAY)[0].sessions] == [(s.kind, s.minutes) for s in was[0].sessions]
    # a run dated after today is not a run yet
    ahead = cp.Inputs(free.days, free.long_day, free.base, free.start_monday, free.goal, {},
                      ((TODAY + timedelta(days=1), 20),))
    assert cp.build(ahead, TODAY)[0].limit is None


def test_mid_week_the_days_behind_are_the_real_runs_and_the_days_ahead_the_plans():
    inp = _inputs((1, 3, 5, 6), 240, start=M0 - timedelta(weeks=3))
    wednesday = M0 + timedelta(weeks=1, days=2)
    runs = ((wednesday - timedelta(days=1), 50), (wednesday - timedelta(days=8), 62))
    held = cp.Inputs(inp.days, inp.long_day, inp.base, inp.start_monday, inp.goal, {}, runs)
    this, nxt = cp.build(held, wednesday)[:2]
    assert this.limit == 65 == cp.session_limit(62)
    left = [s for s in this.sessions if s.day >= wednesday]
    assert left and max(s.minutes for s in left) == 65
    assert nxt.limit == cp.session_limit(65) == 70, "next week reads what this week still plans"


def test_the_starting_volume_is_the_median_of_the_complete_weeks():
    assert cp.starting_minutes([120, 200, 0, 180]) == 150  # the median, to 5 min
    assert cp.starting_minutes([122, 148, 151, 175]) == 150
    assert cp.starting_minutes([0, 0, 0, 0]) is None and cp.starting_minutes([]) is None
    assert cp.starting_minutes([10, 0, 0, 20]) == 60  # held to the floor
    assert cp.default_long_day((0, 2, 6)) == 6 and cp.default_long_day((0, 2, 4)) == 4


def test_the_ceiling_and_the_long_run_scale_with_the_race():
    ten_k, marathon, ultra = (cp.Goal(TODAY, m) for m in (60, 240, 1800))
    assert [cp.ceiling(g, 100) for g in (ten_k, marathon, ultra)] == [190, 320, 720]
    assert cp.ceiling(ten_k, 400) == 400, "never under the athlete's base"
    assert cp.ceiling(cp.Goal(), 200) == 300 and cp.ceiling(cp.Goal(), 100) == 180 and cp.ceiling(cp.Goal(), 400) == 480
    assert [cp.long_cap(g) for g in (ten_k, marathon, ultra)] == [120, 130, 210] and cp.long_cap(cp.Goal()) == 150


def test_the_rules_read_the_race_time_to_the_quarter_hour():
    """An estimate that moves by a minute from one day to the next leaves the weeks as they are; the race's own
    session keeps the exact time."""
    assert [cp.rule_minutes(cp.Goal(TODAY, m)) for m in (422, 427, 428, 437, 5)] == [420, 420, 435, 435, 15]
    a, b = (_inputs((1, 3, 5, 6), 240, TODAY + timedelta(days=75), minutes) for minutes in (422, 427))
    plain = lambda inp: [(s.day, s.kind, s.minutes) for w in cp.build(inp, TODAY) for s in w.sessions if s.kind != cp.RACE]  # noqa: E731
    assert plain(a) == plain(b)
    race = [s.minutes for inp in (a, b) for w in cp.build(inp, TODAY) for s in w.sessions if s.kind == cp.RACE]
    assert race == [422, 427]


# ── a trail race's climb ────────────────────────────────────────────────────

def _trail(rate, race=TODAY + timedelta(days=75), minutes=360, trail=True, days=(1, 3, 5, 6), base=300):
    goal = cp.Goal(race, minutes, trail, 1, "Trail des Crêtes", "objectif", rate)
    return cp.Inputs(tuple(days), 6, base, M0, goal, {})


def test_the_climb_target_follows_the_races_dplus_per_hour_capped_and_rounded():
    goal = cp.Goal(TODAY, 360, True, climb_rate=400)
    assert cp.climb_target(goal, 120) == 800 and cp.climb_target(goal, 120, 0.6) == 500, "rate × share × hours"
    assert cp.climb_target(goal, 100, 0.6) == 400 and cp.climb_target(goal, 95, 0.6) == 400, "to 50 m"
    steep = cp.Goal(TODAY, 60, True, climb_rate=1000)  # a vertical kilometre: held to 500 m an hour
    assert cp.climb_target(steep, 120) == 1000 == cp.CLIMB_RATE_CAP * 2
    assert cp.climb_target(cp.Goal(TODAY, 360, True, climb_rate=40), 90) is None, "under 100 m: no target"
    assert cp.climb_target(cp.Goal(TODAY, 240, False, climb_rate=400), 120) is None, "a road race: none"
    assert cp.climb_target(cp.Goal(None, None, True, climb_rate=400), 120) is None, "no race: none"
    assert cp.climb_target(cp.Goal(TODAY, 360, True), 120) is None


def test_the_climb_grows_week_by_week_to_the_whole_before_the_taper():
    inp = _trail(400)
    first_taper = cp.taper_start(inp.goal.race_day)
    mondays = cp.horizon(inp, TODAY)
    shares = [cp.climb_share(m, inp) for m in mondays]
    before = [s for m, s in zip(mondays, shares) if m < first_taper]
    assert before[0] == cp.CLIMB_START and before[-1] == 1.0 and before == sorted(before)
    assert len(set(round(b - a, 9) for a, b in zip(before, before[1:]))) == 1, "equal steps"
    assert all(s == 1.0 for m, s in zip(mondays, shares) if m >= first_taper)
    assert cp.climb_share(M0, cp.Inputs((1, 3, 6), 6, 200, M0, cp.Goal(), {})) == 1.0


@pytest.mark.parametrize("rate", (150, 400, 900))
def test_only_the_long_run_and_the_long_hills_carry_a_climb(rate):
    seen = set()
    for days in ((1, 3, 6), (0, 1, 3, 5, 6), (1, 2, 3, 4, 5, 6)):
        inp = _trail(rate, days=days)
        for w in cp.build(inp, TODAY):
            share = cp.climb_share(w.monday, inp)
            for s in w.sessions:
                carries = s.kind == cp.LONG or s.structure.get("key") in cp.CLIMB_KEYS
                want = cp.climb_target(inp.goal, s.minutes, share) if carries else None
                assert s.structure.get("climb") == want, (s.day, s.kind)
                if want:
                    assert want % cp.CLIMB_STEP == 0 and want >= cp.CLIMB_MIN
                    assert want <= cp.CLIMB_RATE_CAP * s.minutes / 60 + cp.CLIMB_STEP / 2
                    seen.add(s.structure.get("key") or s.kind)
    assert seen == {cp.LONG, "cotes_longues"}
    for inp in (_trail(rate, trail=False), _trail(None)):
        assert not [s for w in cp.build(inp, TODAY) for s in w.sessions if "climb" in s.structure]


def test_a_trail_sessions_descents():
    """A climbing session says to run its descents (prior downhill running protects the thighs: Bontemps 2020), and
    to take them easy from DESCENT_EASE_DAYS before the race (the force lost comes back in 4 to 5 days)."""
    inp = _trail(400, days=(0, 1, 2, 3, 4, 5, 6))
    climbing = [s for w in cp.build(inp, TODAY) for s in w.sessions if s.structure.get("climb")]
    assert climbing
    for s in climbing:
        close = (inp.goal.race_day - s.day).days <= cp.DESCENT_EASE_DAYS
        assert s.structure["descent"] == (cp.DESCENT_EASY if close else cp.DESCENT_RUN), s.day
    goal = inp.goal
    near = cp.with_climb(cp.Planned(goal.race_day - timedelta(days=4), cp.LONG, 120, {}), goal, 1.0)
    far = cp.with_climb(cp.Planned(goal.race_day - timedelta(days=6), cp.LONG, 120, {}), goal, 1.0)
    assert (near.structure["descent"], far.structure["descent"]) == (cp.DESCENT_EASY, cp.DESCENT_RUN)
    row = type("Row", (), {"structure": {"climb": 800, "descent": cp.DESCENT_RUN}})()
    assert cv.climb_line(row).startswith("vise ") and cv.climb_line(row).endswith(", descentes courues")
    row.structure = {"climb": 800, "descent": cp.DESCENT_EASY}
    assert cv.climb_line(row).endswith(", descentes en souplesse")
    row.structure = {"climb": 800}  # a plan written before: as it was
    assert "descente" not in cv.climb_line(row)
    assert not [s for w in cp.build(_trail(400, trail=False), TODAY) for s in w.sessions if "descent" in s.structure]


# ── the ressenti's adaptation ───────────────────────────────────────────────

W1 = M0 - timedelta(weeks=1)  # the week before « this week »


def _facts(*rows):
    return [cp.Fact(W1 + timedelta(days=d), kind, status, feel) for d, kind, status, feel in rows]


def test_one_very_hard_easy_session_or_two_hard_ones_lighten_the_next_week():
    done = {W1: 150.0}
    one = _facts((1, cp.FOOTING, "done", 5), (3, cp.QUALITY, "done", 3), (6, cp.LONG, "done", 3))
    assert cp.adaptation(one, M0, done, 150) == {"reason": "ressenti", "factor": 0.8}
    two = _facts((1, cp.FOOTING, "done", 4), (6, cp.LONG, "done", 4))
    assert cp.adaptation(two, M0, done, 150) == {"reason": "ressenti", "factor": 0.8}
    # a single « Dur », or a hard quality session: the progression goes on
    assert cp.adaptation(_facts((1, cp.FOOTING, "done", 4), (6, cp.LONG, "done", 3)), M0, done, 150) is None
    assert cp.adaptation(_facts((3, cp.QUALITY, "done", 5), (4, cp.HILLS, "done", 5)), M0, done, 150) is None
    # two signals more than 7 days apart: nothing; within 7 days across two weeks: the later one's week counts
    apart = [cp.Fact(W1 - timedelta(days=6), cp.FOOTING, "done", 4), cp.Fact(W1 + timedelta(days=5), cp.RECUP, "done", 4)]
    assert cp.adaptation(apart, M0, done, 150) is None
    near = [cp.Fact(W1 - timedelta(days=1), cp.LONG, "done", 4), cp.Fact(W1 + timedelta(days=1), cp.FOOTING, "done", 4)]
    assert cp.adaptation(near, M0, done, 150) == {"reason": "ressenti", "factor": 0.8}
    assert cp.adaptation(near, W1, done, 150) is None, "the week of the first signal alone is not lightened"


def test_missed_sessions_lighten_repeat_or_restart():
    some = _facts((1, cp.FOOTING, "missed", None), (3, cp.QUALITY, "missed", None), (6, cp.LONG, "done", 3))
    assert cp.adaptation(some, M0, {W1: 70.0}, 150) == {"reason": "manquees", "factor": 0.8}
    assert cp.adaptation(_facts((1, cp.FOOTING, "missed", None), (6, cp.LONG, "done", 3)), M0, {W1: 70.0}, 150) is None
    whole = _facts((1, cp.FOOTING, "missed", None), (3, cp.QUALITY, "missed", None), (6, cp.LONG, "missed", None))
    assert cp.adaptation(whole, M0, {}, 150) == {"reason": "semaine_manquee"}
    # she ran outside the plan that week: not a week missed, « several sessions missed »
    assert cp.adaptation(whole, M0, {W1: 45.0}, 150) == {"reason": "manquees", "factor": 0.8}
    # a week still running can only lighten the next one
    assert cp.adaptation(whole, M0, {}, 150, closed=False) == {"reason": "manquees", "factor": 0.8}
    two = whole + [cp.Fact(W1 - timedelta(days=5), cp.FOOTING, "missed", None)]
    assert cp.adaptation(two, M0, {}, 95) == {"reason": "reprise", "base": 95}
    assert cp.adaptation(two, M0, {}, None) == {"reason": "reprise", "base": 60}, "no run at all: the floor"


def test_an_adaptation_changes_the_weeks_volume_and_its_quality_session():
    days, base = (1, 3, 5, 6), 200
    plain = cp.week_targets(_inputs(days, base), M0 + timedelta(weeks=8))
    key = (M0 + timedelta(weeks=2)).isoformat()
    for reason in ("ressenti", "manquees"):
        inp = _inputs(days, base, adaptations={key: {"reason": reason, "factor": 0.8}})
        light = cp.week_targets(inp, M0 + timedelta(weeks=8))
        m = M0 + timedelta(weeks=2)
        assert abs(light[m]["target"] - plain[m]["target"] * 0.8) <= 5 and light[m]["reason"] == reason
        assert {x: light[x]["target"] for x in light if x != m} == {x: plain[x]["target"] for x in plain if x != m}, \
            "the planned progression goes on after it"
        week = next(w for w in cp.build(inp, TODAY) if w.monday == m)
        assert not [s for s in week.sessions if s.kind in (cp.QUALITY, cp.HILLS)], "its quality session is a footing"
        assert week.reason == reason and cp.REASONS[reason].startswith("Semaine allégée")
    repeat = cp.week_targets(_inputs(days, base, adaptations={key: {"reason": "semaine_manquee"}}),
                             M0 + timedelta(weeks=8))
    assert repeat[M0 + timedelta(weeks=2)]["target"] == plain[M0 + timedelta(weeks=1)]["target"], "the same volume"
    assert repeat[M0 + timedelta(weeks=4)]["target"] == plain[M0 + timedelta(weeks=2)]["target"], "shifted by a week"
    restart = cp.week_targets(_inputs(days, base, adaptations={key: {"reason": "reprise", "base": 120}}),
                              M0 + timedelta(weeks=8))
    assert [restart[M0 + timedelta(weeks=i)]["target"] for i in (2, 3, 4, 5)] == [120, 130, 145, 110]


def test_a_week_run_well_under_its_plan_starts_the_next_one_from_what_was_run():
    """Planned against done (owner, 20 Dec 2026): under 80 % of the minutes planned, the next week holds what was run
    +10 %, and the climb back goes on +10 % a week from what was run until the plan is met again."""
    w1 = M0 + timedelta(weeks=1)
    planned = {M0: 300}
    assert cp.under_done(w1, {M0: 250}, planned, 330) is None, "83 %: the plan goes on"
    assert cp.under_done(w1, {M0: 180}, planned, 330) == 200, "60 %: 180 min run, +10 %"
    assert cp.under_done(w1, {M0: 0}, planned, 330) is None, "nothing run: the whole week missed is another rule"
    assert cp.under_done(w1, {M0: 30}, planned, 330) == cp.WEEK_FLOOR, "never under the floor"
    assert cp.under_done(w1, {M0: 180}, {}, 330) is None, "nothing planned, nothing to compare"
    assert cp.under_done(w1, {M0: 300}, planned, 330, capped_before=True) is None, "the plan met again: no cap"
    assert cp.under_done(w1, {M0: 250}, planned, 330, capped_before=True) == 275, "the climb back goes on"
    facts = [cp.Fact(M0 + timedelta(days=1), cp.FOOTING, "done", 3)]
    assert cp.adaptation(facts, w1, {M0: 180}, 150, planned=planned, target=330) == {"reason": cp.REALISE, "cap": 200}
    assert cp.adaptation(facts, w1, {M0: 180}, 150, closed=False, planned=planned, target=330) is None, \
        "a week still running is not read against its plan"
    two = facts + [cp.Fact(M0 + timedelta(days=d), cp.FOOTING, "missed") for d in (2, 4)]
    assert cp.adaptation(two, w1, {M0: 180}, 150, planned=planned, target=330) == {
        "reason": "manquees", "factor": 0.8, "cap": 200}, "both: the smaller volume wins"
    assert cp.with_form({"reason": cp.REALISE, "cap": 200}) == {"reason": cp.FORM, "factor": 0.8, "cap": 200}


def test_a_capped_week_holds_what_was_run_and_the_plan_goes_on_after():
    days, base = (1, 3, 5, 6), 200
    until = M0 + timedelta(weeks=8)
    plain = cp.week_targets(_inputs(days, base), until)
    m = M0 + timedelta(weeks=2)
    capped = cp.week_targets(_inputs(days, base, adaptations={m.isoformat(): {"reason": cp.REALISE, "cap": 150}}),
                             until)
    assert capped[m]["target"] == 150 and capped[m]["capped"] and capped[m]["reason"] == cp.REALISE
    assert capped[m]["planned"] == plain[m]["target"], "the plan's own volume kept beside it"
    assert {x: capped[x]["target"] for x in capped if x != m} == {x: plain[x]["target"] for x in plain if x != m}
    loose = cp.week_targets(_inputs(days, base, adaptations={m.isoformat(): {"reason": cp.REALISE, "cap": 900}}),
                            until)
    assert loose[m]["target"] == plain[m]["target"] and not loose[m]["capped"] and loose[m]["reason"] is None
    week = next(w for w in cp.build(_inputs(days, base, adaptations={m.isoformat(): {"reason": cp.REALISE,
                                                                                         "cap": 150}}), TODAY)
                if w.monday == m)
    assert abs(sum(s.minutes for s in week.sessions) - 150) <= 15


def test_the_ressenti_never_cuts_a_taper_further():
    race = M0 + timedelta(weeks=6, days=6)
    key = (cp.monday_of(race) - timedelta(weeks=1)).isoformat()
    plain = cp.build(_inputs((1, 3, 5, 6), 240, race), TODAY)
    light = cp.build(_inputs((1, 3, 5, 6), 240, race, adaptations={key: {"reason": "ressenti", "factor": 0.8}}), TODAY)
    a, b = plain[-2], light[-2]
    assert a.target == b.target and b.reason == "ressenti"
    assert [s for s in a.sessions if s.kind == cp.QUALITY] and not [s for s in b.sessions if s.kind == cp.QUALITY]


def test_a_person_s_session_gets_a_structure_that_fits_its_duration():
    for kind in cp.EDITABLE:
        for minutes in (20, 30, 45, 60, 90, 180):
            structure = cp.default_structure(kind, minutes)
            total = sum(s.get("min", 0) or s["reps"] * s["effort"] + (s["reps"] - 1) * s["recup"]
                        for s in structure["steps"])
            assert total == minutes, (kind, minutes, structure)
    assert cp.default_structure(cp.QUALITY, 55)["text"] == "3 × 8 min soutenu, récup 2 min"
    assert cp.describe(cp.FOOTING, cp.default_structure(cp.FOOTING, 45)) == ""
    assert cp.main_level(cp.RECUP, cp.default_structure(cp.RECUP, 30)) == 1


# ── the form: a low morning ─────────────────────────────────────────────────

def test_the_form_cites_the_hrv_guided_studies_and_marks_the_rest_h():
    doc = (ROOT / "docs/coaching.md").read_text(encoding="utf-8")
    for source in ("Kiviniemi", "Vesterinen", "Javaloyes", "10.1007/s00421-007-0552-2", "10.1249/MSS.0000000000000910",
                   "10.1123/ijspp.2018-0122"):
        assert source in doc, source


def test_the_footing_of_a_low_morning_is_shorter_and_capped_but_keeps_a_tapers_duration():
    assert [cp.form_footing(m) for m in (35, 45, 55, 70, 90, 150, 210)] == [30, 30, 35, 40, 45, 45, 45]
    assert all(cp.MIN_SESSION <= cp.form_footing(m) <= min(m, cp.FORM_FOOTING_CAP) for m in range(30, 400, 5))
    assert [cp.form_footing(m, taper=True) for m in (35, 60)] == [35, 60], "a taper's volume is never cut"


def test_three_low_mornings_within_five_days_lighten_the_week_after_the_last_of_them():
    d = lambda k: M0 + timedelta(days=k)  # noqa: E731
    nxt = M0 + timedelta(weeks=1)
    assert cp.form_week([d(0), d(2), d(4)], nxt), "Monday, Wednesday, Friday: three within five days"
    assert not cp.form_week([d(0), d(2), d(5)], nxt), "the third is the sixth day"
    assert not cp.form_week([d(0), d(1)], nxt) and not cp.form_week([], nxt)
    assert cp.form_week([d(-2), d(-1), d(1)], nxt), "across two weeks, the last of them this week"
    assert not cp.form_week([d(0), d(1), d(2)], nxt + timedelta(weeks=1)), "only the week right after"
    assert cp.form_week([d(-3), d(-2), d(-1)], M0) and not cp.form_week([d(-3), d(-2), d(-1)], nxt)


def test_the_form_and_the_ressenti_never_stack():
    assert cp.with_form(None) == {"reason": "forme", "factor": cp.ADAPT_FACTOR}
    ressenti = {"reason": "ressenti", "factor": cp.ADAPT_FACTOR}
    assert cp.with_form(ressenti) is ressenti, "the same reduction: one, under the ressenti's name"
    assert cp.with_form({"reason": "manquees", "factor": 0.9}) == {"reason": "forme", "factor": cp.ADAPT_FACTOR}
    assert cp.with_form({"reason": "ressenti", "factor": 0.7})["factor"] == 0.7, "the larger reduction wins"
    for other in ({"reason": "semaine_manquee"}, {"reason": "reprise", "base": 90}):
        assert cp.with_form(other) is other
    plain = _inputs((1, 3, 5, 6), 240, start=M0 - timedelta(weeks=1))
    nxt = (M0 + timedelta(weeks=1)).isoformat()
    form = cp.Inputs(plain.days, plain.long_day, plain.base, plain.start_monday, plain.goal,
                     {nxt: {"reason": "forme", "factor": 0.8}})
    a, b = (cp.week_targets(i, M0 + timedelta(weeks=1))[M0 + timedelta(weeks=1)] for i in (plain, form))
    assert b["target"] == cp.round5(a["target"] * 0.8) and b["easy"] and b["reason"] == "forme"


@pytest.mark.parametrize("inp", CASES[::3])
def test_a_moved_hard_session_never_makes_two_hard_days_in_a_row(inp):
    """On every day of the first weeks that holds a hard session: where it would go on a low morning keeps the rule
    (today is a footing by then), is an available day of the same week, later than today, free or holding one easy
    session, and never puts a long run within three days of the race."""
    weeks = cp.build(inp, TODAY)[:4]
    sessions = [s for w in weeks for s in w.sessions]
    rd = inp.goal.race_day
    for s in sessions:
        if s.kind not in (cp.LONG, cp.QUALITY, cp.HILLS):
            continue
        slots = [cp.Slot(x.day, x.kind) for x in sessions if s.day <= x.day <= cp.monday_of(s.day) + timedelta(days=7)]
        to = cp.move_day(s.day, inp.days, slots, s.kind, rd)
        if to is None:
            continue
        assert s.day < to <= cp.monday_of(s.day) + timedelta(days=6) and to.weekday() in inp.days
        there = [x for x in sessions if x.day == to]
        assert len(there) <= 1 and all(x.kind in (cp.FOOTING, cp.RECUP) for x in there)
        hard = {x.day for x in sessions if x.kind in cp.HARD and x.day != s.day} | {to}
        ordered = sorted(hard)
        assert all((b - a).days >= 2 for a, b in zip(ordered, ordered[1:])), (s.day, to)
        if s.kind == cp.LONG and rd is not None:
            assert not 0 < (rd - to).days <= cp.NO_LONG_BEFORE_RACE


def test_a_session_a_person_holds_is_never_the_target_of_a_move():
    mon = M0
    slots = [cp.Slot(mon + timedelta(days=1), cp.QUALITY), cp.Slot(mon + timedelta(days=3), cp.FOOTING, free=False),
             cp.Slot(mon + timedelta(days=5), cp.FOOTING), cp.Slot(mon + timedelta(days=6), cp.LONG)]
    days = (1, 3, 4, 5, 6)
    assert cp.move_day(mon + timedelta(days=1), days, slots, cp.QUALITY) == mon + timedelta(days=4), \
        "Thursday is pinned, Friday is free and empty"
    assert cp.move_day(mon + timedelta(days=1), (1, 3, 5, 6), slots, cp.QUALITY) is None, \
        "Thursday pinned, Saturday the eve of the long run: dropped"


def test_the_plan_reads_the_week_behind_against_its_sessions():
    """coaching.read_adaptations: the week behind's sessions (planned minutes, the race left out) against every run
    of that week; the cap kept on this week, the next week left to be read once this one is over."""
    from types import SimpleNamespace

    from app.services import coaching as co

    w1 = M0 + timedelta(weeks=1)
    plan = SimpleNamespace(adaptations=None, start_monday=M0, fixed=None)
    rows = [SimpleNamespace(day=M0 + timedelta(days=d), kind=cp.FOOTING, status=st, ressenti=None, minutes=m, structure=None)
            for d, st, m in ((1, "done", 60), (3, "done", 60), (5, "done", 120), (6, "cancelled", 60))]
    targets = {M0: {"planned": 240, "capped": False}, w1: {"planned": 270, "capped": False}}
    assert co.read_adaptations(plan, rows, {M0: 150}, w1 + timedelta(days=2), 150, None, targets)
    assert plan.adaptations == {w1.isoformat(): {"reason": cp.REALISE, "cap": 165}}, "150 of 240 run: 150 + 10 %"
    plan.adaptations = None
    assert not co.read_adaptations(plan, rows, {M0: 200}, w1 + timedelta(days=2), 150, None, targets), "83 %"
    assert plan.adaptations is None


# ── the time each day leaves (owner, 23 Dec 2026: « J’ai pas autant de dispo en semaine il faut pouvoir ajuster ») ──

def _big(**kw):
    goal = cp.Goal(M0 + timedelta(weeks=28, days=5), 769, True, time_kind="objectif")
    return cp.Inputs((1, 2, 3, 4, 5, 6), 5, 430, M0, goal, intent=cp.COURSE, level=cp.ENTRAINE,
                     fixed=(cp.Fixed(2, 95),), **kw)


@pytest.mark.parametrize("peak", (1200, 1500))
def test_a_big_peak_makes_no_weekday_run_longer_to_reach_it(peak):
    """The owner's weeks on 23 Dec 2026: at 20 h « Récup 3h45 » twice; at 25 h « Footing 4h10 » on three weekdays."""
    inp = _big(peak=peak)
    assert cp.weekday_of(inp) == cp.RECUP_CAP
    weeks = cp.build(inp, M0)
    for w in weeks:
        longest = max((s.minutes for s in w.sessions if s.kind == cp.LONG), default=None)
        for s in w.sessions:
            weekly = s.day.weekday() == 2  # the athlete's own, at its length
            assert s.day.weekday() >= 5 or weekly or s.minutes <= cp.RECUP_CAP, (w.monday, s)
            assert s.kind != cp.LONG or s.minutes <= cp.PEAK_LONG_CAP
            assert s.kind not in cp.EASY or longest is None or s.minutes <= longest
    assert max(w.minutes for w in weeks) == cp.week_holds(inp) < 900, "what the days hold, not what was asked"


def test_auto_never_takes_from_what_the_athlete_runs_today():
    inp = replace(_big(peak=1200), base=900)
    assert cp.weekday_of(inp) > cp.RECUP_CAP and cp.week_holds(inp) >= 900
    assert cp.weekday_of(replace(inp, weekday=60)) == 60, "a limit the athlete set stands"


@pytest.mark.parametrize("sport", (cp.RUN, cp.BIKE))
@pytest.mark.parametrize("weekday", (60, 90))
@pytest.mark.parametrize("peak", (None, 1200))
def test_a_weekday_limit_holds_every_week_and_the_weekend_takes_the_rest(sport, weekday, peak):
    inp = replace(_big(peak=peak, weekday=weekday), sport=sport)
    weeks = cp.build(inp, M0)
    for w in weeks:
        for s in w.sessions:
            assert s.day.weekday() >= 5 or cp.is_weekly(s.structure) or s.minutes <= weekday, (w.monday, s)
        hard = sum(cp.hard_minutes(s.structure) for s in w.sessions)
        assert w.phase == "affutage" or hard <= cp.HARD_SHARE * w.minutes + 1e-6
    top = max(weeks, key=lambda w: w.minutes)
    assert top.minutes <= cp.week_holds(inp)
    assert sum(s.minutes for s in top.sessions if s.day.weekday() >= 5) >= 0.45 * top.minutes
    loads = {w.monday: w for w in weeks}
    for w in weeks:  # a lighter week stays lighter than the one before, though the days hold less than the peak
        before = loads.get(w.monday - timedelta(weeks=1))
        assert not w.light or before is None or w.minutes < before.minutes


def test_without_a_peak_nor_a_weekday_limit_the_plan_is_not_touched():
    assert not cp.within_days(_big()) and cp.week_holds(_big()) is None
    hold = replace(_big(weekday=60), intent=cp.ENTRETIEN)
    assert not cp.within_days(hold), "« Garder la forme » holds its volume"


def test_share_out_gives_what_a_day_cannot_take_to_the_others():
    assert cp.share_out(200, {1: 60, 3: None}) == {1: 60, 3: 140}
    assert cp.share_out(200, {1: 60, 3: 60}) == {1: 60, 3: 60}, "what no day can take is left out"
    assert cp.share_out(65, {1: None, 3: None}) == {1: 35, 3: 30}


def test_a_run_as_short_as_the_others_is_not_called_long():
    """« C’est normal sortie longue 30’ » (owner, 23 Dec 2026, on a week of 1 h: Thursday 30 min, Sunday 30 min)."""
    inp = cp.Inputs((3, 6), 6, 60, M0, cp.Goal(), intent=cp.PROGRESSER, level=cp.DEBUTANT)
    weeks = cp.build(inp, M0)
    assert [(s.kind, s.minutes) for s in weeks[0].sessions] == [(cp.FOOTING, 30), (cp.FOOTING, 30)]
    for w in weeks:
        for s in w.sessions:
            if s.kind == cp.LONG:
                assert s.minutes >= 45 and (s.minutes >= 75 or all(
                    s.minutes > o.minutes for o in w.sessions if o.kind in (cp.FOOTING, cp.RECUP)))
    assert any(s.kind == cp.LONG for w in weeks for s in w.sessions), "it comes back once it is longer"
    assert not cp.is_long(40, [30]) and cp.is_long(50, [45]) and not cp.is_long(60, [60]) and cp.is_long(75, [75])


@pytest.mark.parametrize("peak,weekday", ((None, None), (900, 90), (1500, None)))
@pytest.mark.parametrize("race_weekday", (0, 2, 5, 6))
def test_a_taper_gets_shorter_sessions_up_to_the_race(peak, weekday, race_weekday):
    """The owner's plan, on the 23rd of December: with a peak at 25 h, easy runs of 5 h 20 at J-18 and J-15, longer
    than at the peak, then 2 h 40 at J-2 and 2 h 35 at J-1."""
    race = M0 + timedelta(weeks=22, days=race_weekday)
    inp = replace(_inputs((1, 2, 3, 4, 5, 6), 420, race, minutes=769, long_day=5), intent=cp.COURSE,
                  level=cp.REGULIER, peak=peak, weekday=weekday, fixed=(cp.Fixed(2, 95),))
    weeks = cp.build(inp, M0)
    first = cp.taper_start(race)
    before = [s for w in weeks if w.monday < first for s in w.sessions][-24:]
    taper = [s for w in weeks if w.monday >= first for s in w.sessions if s.kind != cp.RACE]
    assert len(taper) >= 10, "the sessions stay: only their length comes down"
    for s in taper:
        left = (race - s.day).days
        if left <= 2 and s.kind in cp.EASY:
            assert s.minutes <= 40, (left, s)
        if peak and s.kind in cp.EASY:
            easy = [b for b in before if b.kind in cp.EASY]
            same = max((b.minutes for b in easy if b.day.weekday() == s.day.weekday()), default=max(b.minutes for b in easy))
            kept = 1 if left > 14 else 0.7 if left > 7 else 0.5
            assert s.minutes <= max(cp.MIN_SESSION, kept * same), (left, s, same)


def test_the_taper_of_a_plan_made_before_the_profiles_is_as_it_was():
    race = M0 + timedelta(weeks=10, days=5)
    inp = _inputs((1, 3, 5, 6), 330, race)
    sessions = [cp.Planned(race - timedelta(days=1), cp.FOOTING, 90, cp.steady(90, 2))]
    assert cp.ease_taper(sessions, inp, {}, 1.0) == sessions
