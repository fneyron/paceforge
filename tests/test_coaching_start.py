"""Coaching, the screens (docs/coaching.md › « Les réponses de départ », « Les écrans »): the onboarding proposes a
plan before the athlete touches anything — the days they usually run (coaching_start, pure), the week these answers
make drawn by the generator itself (GET /coaching/apercu: truthful, writes nothing, answered 200) — and the page
is a calendar (tests/test_coaching_calendar.py) whose day opens with one main action; the tools sit behind « Options
du plan »; nothing the pages say names a « coach »."""
import re
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.models.coaching import CoachingPlan, CoachingSession
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_start as cst
from app.services import coaching_view as cv
from app.services import sante_training
from app.services.viz import hm
from tests.test_coaching import HTMX, _as, _past_session, _plan, _rows, _run, beta, people  # noqa: F401
from tests.test_coaching_goal import _race

MONDAY = date(2026, 11, 16)
NNBSP = "\u202f"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def clock(monkeypatch):
    """A « today » the test moves (the pages and the plan read sante_training.athlete_today)."""
    class Clock:
        day = MONDAY

    async def today(*a, **k):
        return Clock.day
    monkeypatch.setattr(sante_training, "athlete_today", today)
    return Clock


@pytest.fixture(autouse=True)
def no_kept_prediction():
    """The preview keeps a race's times per worker, race and day: each test reads its own."""
    co._PEEKED.clear()
    yield
    co._PEEKED.clear()


def _runs(*spec) -> list:
    """Runs as coaching_start reads them: (weeks ago, weekday, minutes), counted back from MONDAY's week."""
    return [SimpleNamespace(day=MONDAY - timedelta(weeks=w) + timedelta(days=wd), minutes=m) for w, wd, m in spec]


# ── the days the athlete usually runs (pure) ────────────────────────────────

def test_the_habitual_days_are_the_weekdays_run_most_often_and_the_usual_long_run_day():
    # eight weeks on Tuesday, Thursday and Saturday, the long run on Saturday
    steady = _runs(*[(w, wd, m) for w in range(1, 9) for wd, m in ((1, 45), (3, 50), (5, 95))])
    assert cst.habitual_days(steady, MONDAY) == cst.Proposal((1, 3, 5), 5, True)
    # a fourth day now and then does not make four days: the usual week has three
    assert cst.habitual_days(steady + _runs((2, 6, 30), (5, 0, 30)), MONDAY).days == (1, 3, 5)
    # five days a week, the long run on Sunday; a sixth day every other week is left out
    five = _runs(*[(w, wd, 40 + 20 * (wd == 6)) for w in range(1, 9) for wd in (0, 1, 3, 4, 6)])
    assert cst.habitual_days(five, MONDAY) == cst.Proposal((0, 1, 3, 4, 6), 6, True)
    # six or seven days a week: five are proposed (HABIT_DAYS), the ones with the most minutes on a tie
    daily = _runs(*[(w, wd, 30 + wd) for w in range(1, 9) for wd in range(7)])
    assert cst.habitual_days(daily, MONDAY) == cst.Proposal((2, 3, 4, 5, 6), 6, True)
    # twice a week on changing days: three days are proposed, the most run first (the most minutes on a tie)
    loose = _runs((1, 1, 40), (1, 5, 60), (2, 1, 40), (2, 6, 60), (3, 3, 40), (3, 5, 60), (4, 1, 40), (4, 5, 60))
    assert cst.habitual_days(loose, MONDAY) == cst.Proposal((1, 5, 6), 5, True)
    # only ever on two weekdays: those two (a plan takes two days)
    two = _runs(*[(w, wd, 50) for w in range(1, 5) for wd in (2, 6)])
    assert cst.habitual_days(two, MONDAY) == cst.Proposal((2, 6), 6, True)
    # the weekday that most often held the longest run (a Saturday, three weeks out of eight) is not one of the
    # three days proposed: Sunday when it is proposed, else the last day proposed
    def odd(days):
        return _runs(*[(w, wd, 45 if wd == days[w % 3] else 40) for w in range(1, 9) for wd in days],
                     (1, 5, 120), (2, 5, 120), (3, 5, 120))
    assert cst.habitual_days(odd((0, 2, 6)), MONDAY) == cst.Proposal((0, 2, 6), 6, True)
    assert cst.habitual_days(odd((0, 2, 3)), MONDAY) == cst.Proposal((0, 2, 3), 3, True)


def test_no_habit_to_read_gives_the_default_week():
    assert cst.habitual_days([], MONDAY) is None
    assert cst.habitual_days(_runs((1, 1, 40), (2, 3, 40), (3, 5, 40)), MONDAY) is None, "three runs are not a habit"
    assert cst.habitual_days(_runs(*[(w, 6, 60) for w in range(1, 9)]), MONDAY) is None, "one weekday only"
    # only the 8 weeks before today are read: older runs, today's and a run without a duration do not count
    old = _runs(*[(w, wd, 45) for w in range(9, 14) for wd in (0, 2, 4)])
    assert cst.habitual_days(old + _runs((0, 0, 45), (1, 1, 0)), MONDAY) is None
    # two runs the same day are one day of running
    assert cst.habitual_days(_runs((1, 1, 20), (1, 1, 20), (2, 1, 20), (2, 1, 20), (3, 1, 30)), MONDAY) is None
    assert cst.proposal([], MONDAY) == cst.Proposal((1, 3, 6), 6, False)
    assert cst.proposal([], MONDAY).days == cst.DEFAULT_DAYS and 2 <= len(cst.DEFAULT_DAYS) <= 6
    assert cst.DEFAULT_LONG in cst.DEFAULT_DAYS


# ── the week the onboarding draws (pure): the generator's own ───────────────

def _bars(pv) -> list[tuple[int, str, str]]:
    return [(i, b["cls"], b["duration"]) for i, c in enumerate(pv["cols"]) for b in c["bars"]]


def _as_bars(sessions) -> list[tuple[int, str, str]]:
    return [(s.day.weekday(), cv.KIND_CLASS[s.kind], "" if s.kind == cp.RACE else hm(s.minutes).replace(" min", NNBSP + "min"))
            for s in sorted(sessions, key=lambda s: s.day)]


@pytest.mark.parametrize("today", [MONDAY, MONDAY + timedelta(days=3), MONDAY + timedelta(days=6)])
@pytest.mark.parametrize("days,long_day,base", [((1, 3, 6), 6, 120), ((0, 1, 3, 4, 6), 6, 300), ((2, 5), 5, 60)])
def test_the_first_week_is_the_generators_own(today, days, long_day, base):
    pv = cv.first_week(days, long_day, base, cp.Goal(), today)
    weeks = cp.build(cp.Inputs(days, long_day, base, cp.monday_of(today), cp.Goal(), {}), today)
    week = weeks[0] if today.weekday() == 0 else weeks[1]  # the first complete week
    assert pv["label"] == cv.week_label(week.monday) and _bars(pv) == _as_bars(week.sessions)
    assert [c["wd"] for c in pv["cols"]] == ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
    assert all(cv.BAR_MIN <= b["h"] <= 100 for c in pv["cols"] for b in c["bars"])
    longest = max(week.sessions, key=lambda s: s.minutes)
    tall = [b for c in pv["cols"] for b in c["bars"] if b["h"] == max(x["h"] for k in pv["cols"] for x in k["bars"])]
    assert tall[0]["duration"] == hm(longest.minutes).replace(" min", NNBSP + "min"), "the tallest bar is the longest"
    # the first session to come is this week's, from today on (never a day already behind)
    ahead = [s for w in weeks for s in w.sessions if s.day >= today]
    when = "aujourd’hui" if ahead[0].day == today else "demain" if ahead[0].day == today + timedelta(days=1) else None
    assert pv["first"]["what"] == f"{cv.session_name(ahead[0])} {hm(ahead[0].minutes)}", "the calendar's own name"
    assert when is None or pv["first"]["when"] == when
    assert f"{len(week.sessions)} séance" in pv["aria"] and pv["legend"] and pv["empty"] is None


def test_a_day_chosen_that_holds_no_session_is_not_said():
    # 2 h on four days: a day stays free — the drawing shows it, no sentence says it (owner, 8 Dec 2026)
    pv = cv.first_week((1, 3, 5, 6), 6, 120, cp.Goal(), MONDAY)
    held = {i for i, c in enumerate(pv["cols"]) if c["bars"]}
    assert len({1, 3, 5, 6} - held) == 1 and "note" not in pv


def test_a_race_this_week_previews_the_week_that_is_left():
    race = cp.Goal(MONDAY + timedelta(days=6), 300, True, 7, "Trail des Crêtes", co.OBJECTIVE, None)
    pv = cv.first_week((1, 3, 5), 5, 180, race, MONDAY + timedelta(days=2))
    assert pv["label"] == cv.week_label(MONDAY), "the only week of the plan"
    assert not pv["cols"][1]["bars"], "Tuesday is behind: never drawn"
    assert pv["cols"][6]["bars"] == [{"cls": "race", "h": 100, "duration": ""}]
    assert ("race", "Course") in pv["legend"]


# ── the onboarding: a plan already proposed ─────────────────────────────────

def _checked(page: str, name: str) -> list[str]:
    return re.findall(rf'<input type="(?:checkbox|radio)" name="{name}" value="(\w+)"[^>]*? checked>', page)


async def test_a_new_account_gets_a_plan_proposed_with_nothing_to_fill(client, people, db_session, clock):
    athlete = people.athlete
    clock.day = MONDAY + timedelta(days=3)  # a Thursday
    page = (await _as(client, athlete).get("/coaching")).text
    assert _checked(page, "days") == ["1", "3", "6"], "the default week: Tuesday, Thursday, Sunday"
    assert '<option value="6" selected>dimanche</option>' in page and page.count('name="long_day"') == 1
    assert _checked(page, "base") == ["120"] and page.count('type="radio" name="base"') == 5
    assert _checked(page, "intent") == ["progresser"] and _checked(page, "goal") == [], "no race: « Progresser »"
    assert "Ajouter une course" in page, "a race without a file can be added from here"
    assert 'name="moments"' not in page and "Quand peux-tu courir" not in page, "asked in « Mon agenda », not here"
    # the week these answers make, drawn at once: the first complete week, one bar per session
    preview = page.split('id="coach-preview"')[1].split("</div>")[0]
    pv = cv.first_week((1, 3, 6), 6, 120, cp.Goal(), clock.day, intent=cp.PROGRESSER)
    assert preview.count("pf-coach-bar-s") == 3 == len(_bars(pv)) and "23–29\u00a0nov." in page
    for _i, _cls, duration in _bars(pv):
        assert f"<small>{duration}</small>" in preview
    assert f"Première séance {pv['first']['when']}" in page and pv["first"]["what"] in page
    assert "Créer mon plan" in page and "disabled" not in page.split('id="coach-go"')[1].split(">")[0]
    assert (await db_session.execute(select(func.count(CoachingPlan.id)))).scalar() == 0, "nothing exists yet"
    # the proposal posted as it is makes that plan
    r = await client.post("/coaching/plan", data={"intent": "progresser", "goal": "none", "days": ["1", "3", "6"],
                                                  "long_day": "6", "base": "120"})
    assert r.status_code == 303
    rows = await _rows(db_session, athlete)
    week = [r for r in rows if MONDAY + timedelta(days=7) <= r.day < MONDAY + timedelta(days=14)]
    assert _as_bars(week) == _bars(pv), "the week drawn is the week made"
    assert f"{cv.session_name(rows[0])} {hm(rows[0].minutes)}" == pv["first"]["what"] and rows[0].day == clock.day


async def test_the_onboarding_ticks_the_days_the_athlete_runs_and_their_next_race(client, people, db_session, clock):
    athlete = people.athlete
    n = 0
    for week in range(1, 7):  # Monday, Wednesday, Saturday; the longest on Saturday
        for wd, minutes in ((0, 40), (2, 50), (5, 90)):
            n += 1
            db_session.add(_run(athlete, MONDAY - timedelta(weeks=week) + timedelta(days=wd), minutes, n))
    later = await _race(db_session, athlete, MONDAY + timedelta(days=120), course=False, name="Marathon du Lac")
    soon = await _race(db_session, athlete, MONDAY + timedelta(days=60), course=False, target=4 * 3600)
    page = (await _as(client, athlete).get("/coaching")).text
    assert _checked(page, "days") == ["0", "2", "5"]
    assert '<option value="5" selected>samedi</option>' in page
    assert _checked(page, "goal") == [str(soon.id)], "the next race"
    assert '<option value="180" selected>3h00</option>' in page and "Calculé sur" not in page  # « Comment ça marche »
    # opened from a race's page: that race
    assert _checked((await client.get(f"/coaching?course={later.id}")).text, "goal") == [str(later.id)]
    # « Refaire le plan » keeps the plan's own answers, never the habit's
    await _plan(client, db_session, athlete, days=("1", "4"), long_day="4", base="120", goal=str(later.id))
    page = (await client.get("/coaching?refaire=1&objectif=1")).text
    assert 'name="days"' not in page, "the days: « Mes disponibilités »"
    assert _checked(page, "goal") == [str(later.id)] and "Refaire mon plan" in page


async def test_a_refused_form_keeps_the_answers_and_answers_200(client, people, db_session, clock):
    """The app's shell replaces any document answered 4xx by « Écran indisponible »: the message is shown in place."""
    _as(client, people.athlete)
    r = await client.post("/coaching/plan", data={"goal": "none", "days": ["2"], "long_day": "2", "base": "240"})
    assert r.status_code == 200 and "Choisis entre 2 et 6 jours." in r.text
    assert _checked(r.text, "days") == ["2"] and _checked(r.text, "base") == ["240"]
    assert "pf-coach-bar-s" not in r.text.split('id="coach-preview"')[1].split("</div>")[0], "no week to draw"
    assert await co.get_plan(db_session, people.athlete.id) is None


# ── GET /coaching/apercu: the week drawn again as a chip changes ────────────

async def _counts(db) -> tuple[int, int]:
    return ((await db.execute(select(func.count(CoachingPlan.id)))).scalar(),
            (await db.execute(select(func.count(CoachingSession.id)))).scalar())


async def test_the_preview_is_truthful_writes_nothing_and_answers_200(client, people, db_session, clock):
    athlete = people.athlete
    _as(client, athlete)
    clock.day = MONDAY + timedelta(days=1)
    query = "/coaching/apercu?goal=none&days=0&days=2&days=3&days=5&long_day=5&base=240"
    r = await client.get(query, headers=HTMX)
    assert r.status_code == 200 and "<html" not in r.text, "a partial"
    pv = cv.first_week((0, 2, 3, 5), 5, 240, cp.Goal(), clock.day)
    chart = r.text.split('id="coach-preview"')[1].split("</div>")[0]
    assert [d for d in re.findall(r"<small>(.*?)</small>", chart)] == [d for _i, _c, d in _bars(pv)]
    assert re.findall(r'pf-coach-bar-s is-(\w+)" style="--h: (\d+)"', chart) == [
        (b["cls"], str(b["h"])) for c in pv["cols"] for b in c["bars"]]
    # the two other parts follow out of band: the long run's day among the days chosen, the first session
    more = r.text.split('id="coach-preview-more"')[1]
    assert 'hx-swap-oob="true"' in more.split(">")[0]
    assert re.findall(r'<option value="(\d)"( selected)?>', more) == [("0", ""), ("2", ""), ("3", ""), ("5", " selected")]
    assert 'id="coach-preview-first"' in r.text and pv["first"]["what"] in r.text
    assert await _counts(db_session) == (0, 0), "nothing is written"
    # a long-run day that is not among the days: the plan's own default, as the saved plan would take
    r = await client.get("/coaching/apercu?goal=none&days=1&days=3&long_day=6&base=180", headers=HTMX)
    assert '<option value="3" selected>jeudi</option>' in r.text
    # answers that cannot make a plan: 200, said in the drawing's place (the days: by the line under them)
    for bad, said in (("days=1&base=180", None), ("days=0&days=1&days=2&days=3&days=4&days=5&days=6&base=180", None),
                      ("days=1&days=3&base=", "Indique ton volume de départ."),
                      ("goal=999999&days=1&days=3&base=180", "Cette course n’est plus disponible.")):
        r = await client.get(f"/coaching/apercu?{bad}", headers=HTMX)
        chart = r.text.split('id="coach-preview"')[1].split("</div>")[0]
        assert r.status_code == 200 and "pf-coach-bar-s" not in chart
        assert ("pf-coach-pv-msg" in chart) is (said is not None) and (said is None or said in chart)
    assert await _counts(db_session) == (0, 0)
    # an address opened by itself: the screen
    r = await client.get(query)
    assert r.status_code == 303 and r.headers["location"] == "/coaching"


async def test_the_preview_runs_on_the_race_as_the_plan_will(client, people, db_session, clock, monkeypatch):
    """The same race, the same times as the plan made a moment later (one source: the race page's reading), read
    once per race and day — and an existing plan is never touched."""
    from app.routers import simulator

    athlete = people.athlete
    _as(client, athlete)
    route = await _race(db_session, athlete, MONDAY + timedelta(days=75))
    calls = []
    real = simulator.race_times

    async def counted(*a, **k):
        calls.append(1)
        return await real(*a, **k)
    monkeypatch.setattr(simulator, "race_times", counted)
    query = f"/coaching/apercu?goal={route.id}&days=1&days=3&days=5&days=6&long_day=6&base=300"
    first = (await client.get(query, headers=HTMX)).text
    assert (await client.get(query, headers=HTMX)).text == first and len(calls) == 1, "read once"
    assert await _counts(db_session) == (0, 0)
    plan = await _plan(client, db_session, athlete, goal=str(route.id), days=("1", "3", "5", "6"), base="300")
    state = await co.sync(db_session, plan, athlete)
    assert state.goal.time_kind == co.ESTIMATE
    week = [r for r in state.rows if MONDAY <= r.day < MONDAY + timedelta(days=7)]
    chart = first.split('id="coach-preview"')[1].split("</div>")[0]
    assert re.findall(r"<small>(.*?)</small>", chart) == [d for _i, _c, d in _as_bars(week)]
    # « Refaire le plan »: the preview reads what the plan kept for the day, and leaves the plan as it is
    snap = (plan.days, plan.long_day, plan.base_minutes, dict(plan.goal_state), plan.generated_at)
    rows = [(r.id, r.day, r.kind, r.minutes, r.seq) for r in await _rows(db_session, athlete)]
    seen = len(calls)
    r = await client.get(f"/coaching/apercu?goal={route.id}&days=0&days=2&long_day=2&base=120", headers=HTMX)
    assert r.status_code == 200 and len(calls) == seen
    await db_session.refresh(plan)
    assert (plan.days, plan.long_day, plan.base_minutes, dict(plan.goal_state), plan.generated_at) == snap
    assert [(r.id, r.day, r.kind, r.minutes, r.seq) for r in await _rows(db_session, athlete)] == rows


async def test_the_preview_is_the_account_s_own_and_needs_coaching(client, people, db_session, clock, monkeypatch):
    from app.config import settings

    theirs = await _race(db_session, people.coach, MONDAY + timedelta(days=75), course=False)
    r = await _as(client, people.athlete).get(f"/coaching/apercu?goal={theirs.id}&days=1&days=3&base=180",
                                              headers=HTMX)
    assert r.status_code == 200 and "plus disponible" in r.text and "Trail des Crêtes" not in r.text
    monkeypatch.setattr(settings, "COACHING_BETA_USERS", "off")
    assert (await client.get("/coaching/apercu?days=1&days=3&base=180", headers=HTMX)).status_code == 404


# ── the day opened in the calendar (the calendar itself: tests/test_coaching_calendar.py) ──

def _main(page: str) -> str:
    return page[page.index('id="coach-main"'):]


async def test_a_session_is_drawn_by_its_structure_and_detailed_block_by_block(client, people, db_session, clock):
    """A steady session: one block in its cell, one line in « Prévu » (the feel only when no number exists); a
    structured one: its blocks drawn (warm-up, efforts, recoveries, cool-down), one line each in « Prévu »."""
    athlete = people.athlete
    await _plan(client, db_session, athlete, days=("1", "3", "5", "6"), base="240")
    rows = await _rows(db_session, athlete)
    easy = next(r for r in rows if r.kind == cp.FOOTING)
    hard = next(r for r in rows if r.kind in (cp.QUALITY, cp.HILLS))
    page = _main((await client.get(f"/coaching?jour={easy.day}")).text)
    cell = re.search(rf'<a href="[^"]*" id="coach-w-{easy.day}".*?</a>', page, re.S).group(0)
    assert cell.count("<rect ") == 1 and 'class="pf-cal-graph"' in cell, "a steady session: one block"
    detail = page.split('id="jour"')[1]
    assert detail.count('<p class="pf-cal-one">') == 1 and "Facile\u00a0: tu peux tenir une conversation." in detail
    page = _main((await client.get(f"/coaching?jour={hard.day}")).text)
    cell = re.search(rf'<a href="[^"]*" id="coach-w-{hard.day}".*?</a>', page, re.S).group(0)
    assert cell.count("<rect ") > 3, "its structure drawn"
    detail = page.split('id="jour"')[1]
    assert "Échauffement" in detail and "Retour au calme" in detail and " × " in detail


async def test_a_day_without_a_session_names_the_next_one(client, people, db_session, clock):
    athlete = people.athlete
    await _plan(client, db_session, athlete, days=("3", "6"), long_day="6", base="120")
    nxt = next(r for r in await _rows(db_session, athlete))
    page = _main((await client.get("/coaching?jour=2026-11-16")).text)  # today, a Monday without a session
    detail = page.split('id="jour"')[1]
    assert "Rien de prévu ce jour. Prochaine séance : " in detail
    link = re.search(r'<a id="coach-next-session"[^>]*>([^<]*)</a>', detail)
    assert link and link.group(1).startswith(cp.KINDS[nxt.kind]) and "jeudi 19 novembre" in link.group(1)
    assert f'href="/coaching?jour={nxt.day}#jour"' in link.group(0)
    # a rest day already behind says nothing of what comes next; another week has the way back to today
    clock.day = MONDAY + timedelta(days=2)
    page = _main((await client.get("/coaching?jour=2026-11-16")).text)
    assert "Rien de prévu ce jour." in page and "Prochaine séance" not in page
    assert 'id="coach-today-w"' not in page, "the week shown holds today"
    away = _main((await client.get("/coaching?jour=2026-11-24")).text)
    assert re.search(r'<a id="coach-today-w"[^>]*hx-get="/coaching/calendar\?jour=2026-11-18"[^>]*>Aujourd’hui</a>', away)


async def test_the_plans_settings_are_in_coaching_and_open_where_a_link_lands(client, people, db_session, clock):
    """Everything that drives the plan is one page of Coaching, « Modifier » on the plan's line (owner, 24 Dec. 2026:
    « toute la partie entrainement en fait irait dans coaching ? »); Réglages has none of it. Every former
    ?outil=…#… address, Coaching's and Réglages', lands on its row there, open."""
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    page = (await client.get("/coaching")).text
    menu = page[page.index('id="coach-addmenu"'):page.index("</details>", page.index('id="coach-tests-link"'))]
    assert 'id="coach-tests-link" href="/coaching/tests"' in menu and "<span>Mes tests</span></a>" in menu
    assert menu.count('id="coach-follow-add" href="/coaching/athletes"') == 1, "following a plan: an action, here"
    for gone in ("coach-options", "Options du plan", "coaching-sheet.js", "coach-tool-", "Refaire le plan",
                 "Arrêter le coaching", "Partager mon plan", "Comment ça marche"):
        assert gone not in page, gone
    settings = (await client.get("/settings")).text
    edit = (await client.get("/coaching?refaire=1")).text
    group = edit[edit.index('id="entrainement"'):]
    rows = re.findall(r'<details class="pf-srow-d[^"]*" id="([\w-]+)"', group)
    assert rows == ["dispos", "agenda", "calendrier", "partage", "methode", "arreter"], rows
    labels = re.findall(r'<span class="pf-srow-label">([^<]+)', group)
    assert labels == ["Objectif et volume", "Mes disponibilités", "Éviter mes rendez-vous",
                      "Voir mes séances dans mon agenda", "Partager mon plan", "Comment mon plan est écrit",
                      "Arrêter le coaching"], labels
    # the days and the time are set right here, apart from the goal (owner, 24 Dec 2026)
    assert '<details class="pf-srow-d" id="dispos" open>' in group and 'action="/coaching/dispos"' in group
    assert 'id="coach-goal-edit" href="/coaching?refaire=1&amp;objectif=1"' in group
    goal = (await client.get("/coaching?refaire=1&objectif=1")).text
    assert 'id="coach-onb"' in goal and 'id="coach-onb"' not in edit and 'id="dispos"' not in goal
    assert '<a href="/coaching?refaire=1" class="pf-back">' in goal, "back to the plan's page"
    assert "de la semaine au moins en aisance" in edit
    for gone in ('id="arreter"', 'action="/coaching/stop"', 'id="methode"', "Suivre un plan", "refaire=1", "Entraînement",
                 'id="dispos"', 'id="agenda"', 'id="calendrier"', 'id="partage"', 'id="plan-ia"', 'action="/coaching'):
        assert gone not in settings, gone
    for once in ('id="arreter"', 'action="/coaching/stop"', 'id="methode"'):
        assert edit.count(once) == 1, once
    assert 'id="coach-plan-edit" href="/coaching?refaire=1"' in (await client.get("/coaching")).text
    # a form, or a former address of the options, comes back on its row, open
    for outil, row in (("agenda", "agenda"), ("agenda-lu", "agenda"), ("calendrier", "calendrier"),
                       ("partage", "partage")):
        page = (await client.get(f"/coaching?refaire=1&outil={outil}")).text
        assert re.search(rf'<details class="pf-srow-d[^"]*" id="{row}" open>', page), outil
        assert page.replace('id="dispos" open>', "").count(" open>") == 1, outil
        r = await client.get(f"/coaching?outil={outil}")
        assert r.status_code == 303 and r.headers["location"].startswith(f"/coaching?refaire=1&outil={outil}"), outil
        assert r.headers["location"].endswith(f"#{row}"), outil
        r = await client.get(f"/settings?outil={outil}")
        assert r.status_code == 303 and r.headers["location"] == f"/coaching?refaire=1&outil={outil}#{row}", outil
    r = await client.get("/settings?outil=agenda&connexion=google&resultat=ok")  # an installed app, after its sign-in
    assert r.headers["location"] == "/coaching?refaire=1&outil=agenda&connexion=google&resultat=ok#agenda"
    for outil, there in (("methode", "/coaching?refaire=1#methode"), ("suivre", "/coaching/athletes")):
        assert (await client.get(f"/coaching?outil={outil}")).headers["location"] == there, outil
    for outil in ("forme", "options", "nimporte"):
        assert (await client.get(f"/coaching?refaire=1&outil={outil}")).text.count(" open>") == 1, outil  # « Mes disponibilités » alone
    assert (await client.get("/coaching?outil=options")).headers["location"] == "/coaching?refaire=1&outil=options#entrainement"
    assert (await client.get("/coaching?outil=nimporte")).status_code == 200, "an unknown tool: the calendar"
    # a coach's page has none of it, and their Réglages no row of a plan they do not have
    db_session.add(co.CoachingLink(athlete_id=athlete.id, coach_id=people.coach.id))
    await db_session.flush()
    theirs = (await _as(client, people.coach).get(f"/coaching/athletes/{athlete.id}")).text
    assert "coach-tests-link" not in theirs and "C’est fait" not in theirs
    assert 'id="jour"' in theirs and "pf-cal-month-view" in theirs
    mine = (await client.get("/settings")).text
    assert 'id="entrainement"' not in mine and 'id="partage"' not in mine and "Suivre un plan" not in mine
    assert 'id="coach-follow-add" href="/coaching/athletes"' in theirs


# ── the words: the plan is automatic, nobody needs a coach to have one ───────

def _read(page: str) -> str:
    """What a person reads of a page: its text, the labels a screen reader says, the placeholders, the questions a
    button asks before it acts — never a class, an id or an address."""
    body = page[page.index('id="main-content"'):]
    said = re.findall(r'(?:aria-label|placeholder|title|hx-confirm)="([^"]*)"', body)
    said += re.findall(r"var msg = '([^']*)'", body)
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", body, flags=re.S)
    return " ".join([re.sub(r"<[^>]+>", " ", body), *said])


async def test_the_pages_never_say_coach(client, people, db_session, clock):
    """Owner, 2026-11-22 (« décide ce qui est le mieux »): the feature stays « Coaching »; inside it, the word
    « coach » made a human coach look required. The person who follows a plan is named by what they do, or by their
    first name."""
    athlete, follower = people.athlete, people.coach
    _as(client, athlete)
    pages = [(await client.get("/coaching")).text]  # the onboarding
    plan = await _plan(client, db_session, athlete, days=("0", "3", "6"))
    today = next(r for r in await _rows(db_session, athlete) if r.day == MONDAY)
    today.coach_comment, today.origin, today.pinned = "Bien joué", "coach", True
    db_session.add(co.CoachingLink(athlete_id=athlete.id, coach_id=follower.id))
    await db_session.flush()
    page = (await client.get("/coaching")).text + (await client.get("/coaching?refaire=1")).text
    assert "Partager mon plan" in page and "Suivre un plan" in page
    assert "La personne à qui tu donnes le code voit ton plan. Tu choisis si elle peut aussi le modifier" in page
    assert "<b>Florent</b> suit ton plan" in page
    # one person follows the plan: a comment and a change are signed with that first name
    assert '<p class="pf-coach-said"><b>Florent</b> Bien joué</p>' in page
    assert '<p class="pf-cal-change">Modifiée par Florent</p>' in page
    pages += [page, (await client.post("/coaching/share")).text]  # the code, on its row
    # two people follow it: the author of a comment is not kept, no name is guessed
    db_session.add(co.CoachingLink(athlete_id=athlete.id, coach_id=people.outsider.id))
    await db_session.flush()
    page = (await client.get("/coaching")).text
    assert '<p class="pf-coach-said"><b>Commentaire</b> Bien joué</p>' in page
    assert '<p class="pf-cal-change">Modifiée par la personne qui suit ton plan</p>' in page
    pages.append(page)
    # the follower's side: « Suivre un plan » (the code), the athlete by her first name in the row of plans
    _as(client, follower)
    listing = (await client.get("/coaching/athletes")).text
    assert '<h1 class="pf-h1 pf-h1-sub">Suivre un plan</h1>' in listing and "Plans suivis" not in listing
    r = await client.post(f"/coaching/athletes/{athlete.id}/sessions/{today.id}/edit",
                          data={"kind": "footing", "minutes": "40"}, headers=HTMX)
    assert r.status_code == 200 and "Modifiée par" not in r.text, "one's own change is known"
    await _as(client, athlete).post(f"/coaching/sessions/{today.id}/edit", data={"kind": "footing", "minutes": "45"},
                                    headers=HTMX)
    theirs = (await _as(client, follower).get(f"/coaching/athletes/{athlete.id}")).text
    assert '<p class="pf-cal-change">Modifiée par Stella</p>' in theirs and 'aria-current="page">Stella</a>' in theirs
    assert "Ton commentaire" in theirs
    pages += [listing, theirs, (await client.post("/coaching/athletes/join", data={"code": "ZZZZ-ZZZZ"})).text]
    for html in pages:
        read = _read(html)
        assert not re.search(r"\bcoachs?\b", read, re.I), re.search(r".{40}\bcoachs?\b.{40}", read, re.I | re.S).group(0)
        assert "athlète" not in read.replace("Athlète", ""), "the follower's pages name the person, not a role"
    assert plan.id and "Coaching" in _read(pages[1]), "the feature keeps its name"


# ── « Semaines de pic » (owner, 19 Dec 2026: « On choisi la durée sur les semaines de pic ») ──────────────────────

ULTRA = cp.Goal(MONDAY + timedelta(days=161), 769, True)  # a trail of 12 h 49 in 23 weeks


def test_the_peak_chosen_replaces_the_ceiling_and_the_climb_to_it_stays_ten_percent():
    days = (1, 2, 3, 4, 5, 6)
    auto = cp.Inputs(days, 5, 430, MONDAY, ULTRA, intent=cp.COURSE)
    high = cp.Inputs(days, 5, 430, MONDAY, ULTRA, intent=cp.COURSE, peak=900, weekday=120)
    a, h = cp.week_targets(auto, ULTRA.race_day), cp.week_targets(high, ULTRA.race_day)
    assert max(w["target"] for w in a.values()) == cp.ceiling(ULTRA, 430) == 685, "Auto: 150 min + 70 % of the race"
    assert max(w["target"] for w in h.values()) > 685, "the peak chosen lifts the ceiling"
    assert list(h.values())[0]["target"] == 430, "week 0 is still the starting volume"
    loading = [w["target"] for w in h.values() if not w["light"]]  # a lighter week: the next builds on the one before
    for before, after in zip(loading, loading[1:], strict=False):
        assert after <= cp.round5(before * (1 + cp.GROWTH)) + cp.STEP, "never more than +10 % a loading week"
    # never under the starting volume, held to PEAK_RANGE; empty: the plan's own
    assert co.clean_peak("300", 430) == 430 and co.clean_peak("5000", 430) == cp.PEAK_RANGE[1]
    assert co.clean_peak("", 430) is None and co.clean_peak(None, 430) is None


def test_the_start_screen_says_where_the_weeks_climb_to_or_that_the_peak_is_out_of_reach():
    today = MONDAY + timedelta(days=5)
    pv = cv.first_week((1, 2, 3, 4, 5, 6), 5, 430, ULTRA, today, intent=cp.COURSE)
    assert pv["peaks"][0] == ("", "Auto\u00a0· 11h25") and pv["peak"] == ""
    assert all(int(m) >= 450 for m, _ in pv["peaks"][1:]), "no peak under the starting volume"
    assert pv["peak_line"].startswith("Tes semaines monteront de 7h10 à 11h25 (pic atteint la semaine du")
    assert pv["peak_line"].endswith("puis baisseront avant ta course.")
    soon = cp.Goal(MONDAY + timedelta(weeks=9), 769, True)  # nine weeks: 20 h is out of reach at +10 % a week
    far = cv.first_week((1, 2, 3, 4, 5, 6), 5, 430, soon, today, intent=cp.COURSE, peak=1200)
    assert far["peak"] == "1200" and far["peak_line"].startswith("Ton pic de 20h00 ne sera pas atteint avant ta course")
    # no race: 12 weeks written, a peak beyond them is said as still to come, never as reached
    free = cv.first_week((1, 2, 3, 4, 5, 6), 5, 120, cp.Goal(), today, intent=cp.PROGRESSER, peak=1200)
    assert free["peak_line"] == (
        "Tes semaines monteront de 2h00 vers 11h25, +10\u00a0% par semaine : c’est ce que tiennent 6 jours par semaine "
        "et 1h10 au plus du lundi au vendredi, pas 20h00. Plus de temps en semaine les ferait monter.")
    hold = cv.first_week((1, 3, 6), 6, 120, cp.Goal(), today, intent=cp.ENTRETIEN)
    assert hold["peaks"] == [] and hold["peak_line"] is None, "« Garder la forme » holds its volume"


async def test_the_peak_is_offered_kept_with_the_plan_and_made_again(client, people, db_session, clock):
    athlete = people.athlete
    clock.day = MONDAY + timedelta(days=3)
    page = (await _as(client, athlete).get("/coaching")).text
    assert 'name="peak"' in page and '<option value="" selected>Auto' in page and "Tes semaines monteront" in page
    r = await client.post("/coaching/plan", data={"intent": "progresser", "goal": "none", "days": ["1", "3", "6"],
                                                  "long_day": "6", "base": "120", "peak": "300"})
    assert r.status_code == 303
    plan = (await db_session.execute(select(CoachingPlan))).scalar_one()
    assert plan.peak_minutes == 300 and co.inputs(plan, cp.Goal()).peak == 300
    page = (await client.get("/coaching?refaire=1&objectif=1")).text
    assert '<option value="300" selected>5h00</option>' in page and "Tu cours aujourd’hui" in page
    # the preview follows the peak as it changes
    pv = (await client.get("/coaching/apercu", params={"intent": "progresser", "goal": "none", "days": ["1", "3", "6"],
                                                        "long_day": "6", "base": "120", "peak": "240"},
                           headers=HTMX)).text
    assert 'id="coach-preview-peak" hx-swap-oob="true"' in pv and '<option value="240" selected>4h00</option>' in pv
    # a screen opened before « Semaines de pic » leaves it as it was; « Auto » clears it
    await client.post("/coaching/plan", data={"intent": "progresser", "goal": "none", "days": ["1", "3", "6"],
                                              "long_day": "6", "base": "120"})
    await db_session.refresh(plan)
    assert plan.peak_minutes == 300
    await client.post("/coaching/plan", data={"intent": "progresser", "goal": "none", "days": ["1", "3", "6"],
                                              "long_day": "6", "base": "120", "peak": ""})
    await db_session.refresh(plan)
    assert plan.peak_minutes is None


# ── « En semaine, par jour » (owner, 23 Dec 2026) ───────────────────────────

def test_the_choices_stop_at_what_the_sport_and_the_days_hold():
    today, days = MONDAY + timedelta(days=5), (1, 2, 3, 4, 5, 6)
    run = cv.first_week(days, 5, 430, ULTRA, today, intent=cp.COURSE)
    assert 600 < int(run["peaks"][-1][0]) < 1000 and run["weekday"] == ""
    assert run["weekdays"][:2] == [("", "Auto"), ("45", "45 min au plus")]
    held = cv.first_week(days, 5, 430, ULTRA, today, intent=cp.COURSE, peak=1200, weekday=60)
    assert held["weekday"] == "60" and held["peak_line"].startswith("Tes semaines iront jusqu’à ")
    assert "1h00 au plus du lundi au vendredi, pas 20h00." in held["peak_line"]
    assert int(cv.first_week(days, 5, 430, ULTRA, today, intent=cp.COURSE, weekday=60)["peaks"][-1][0]) < 1000
    assert co.clean_peak("3000", 430, cp.BIKE) == 2100
    assert co.clean_weekday("") is None and co.clean_weekday("70") == 60 and co.clean_weekday("5") == 45
    assert co.clean_weekday("45", cp.BIKE) == 60, "a quality ride lasts 50 min at least"


async def test_the_weekday_limit_is_kept_with_the_plan(client, people, db_session, clock):
    clock.day = MONDAY + timedelta(days=3)
    page = (await _as(client, people.athlete).get("/coaching")).text
    assert "En semaine, par jour" in page and 'name="weekday"' in page
    data = {"intent": "progresser", "goal": "none", "days": ["1", "3", "6"], "long_day": "6", "base": "240", "peak": ""}
    await client.post("/coaching/plan", data={**data, "weekday": "60"})
    plan = (await db_session.execute(select(CoachingPlan))).scalar_one()
    assert plan.weekday_minutes == 60 and co.inputs(plan, cp.Goal()).weekday == 60
    assert 'name="weekday"' not in (await client.get("/coaching?refaire=1&objectif=1")).text
    settings = (await client.get("/coaching?refaire=1")).text  # its one place: « Mes disponibilités »
    assert re.search(r'name="weekday".*?<option value="60" selected>1h00 au plus', settings, re.S)
    await client.post("/coaching/plan", data=data)  # a screen opened before it: left as it was
    await db_session.refresh(plan)
    assert plan.weekday_minutes == 60
    await client.post("/coaching/plan", data={**data, "weekday": ""})
    await db_session.refresh(plan)
    assert plan.weekday_minutes is None


# ── « Mes disponibilités » (owner, 24 Dec 2026) ─────────────────────────────

async def test_the_availability_is_set_in_place_without_touching_the_goal(client, people, db_session, clock):
    athlete = people.athlete
    clock.day = MONDAY + timedelta(days=3)
    data = {"intent": "progresser", "goal": "none", "days": ["1", "3", "6"], "long_day": "6", "base": "240", "peak": "300"}
    await _as(client, athlete).post("/coaching/plan", data=data)
    plan = (await db_session.execute(select(CoachingPlan))).scalar_one()
    clock.day = MONDAY + timedelta(days=17)  # two weeks on: the plan keeps its progress
    kept = (plan.start_monday, plan.intent, plan.base_minutes, plan.peak_minutes)
    r = await client.post("/coaching/dispos", data={"days": ["0", "2", "5"], "long_day": "5", "weekday": "60"})
    assert r.status_code == 303 and r.headers["location"] == "/coaching?refaire=1&outil=dispos#dispos"
    await db_session.refresh(plan)
    assert (plan.weekdays, plan.long_day, plan.weekday_minutes) == ((0, 2, 5), 5, 60)
    assert (plan.start_monday, plan.intent, plan.base_minutes, plan.peak_minutes) == kept
    ahead = [s for s in await _rows(db_session, athlete) if s.day > clock.day and s.status == co.PLANNED]
    assert ahead and {s.day.weekday() for s in ahead} <= {0, 2, 5}
    # refused: said in place, nothing written; a long run's day no longer available: the plan's own rule
    r = await client.post("/coaching/dispos", data={"days": ["2"], "long_day": "2", "weekday": "60"})
    assert r.status_code == 200 and "Choisis entre 2 et 6 jours." in r.text
    await db_session.refresh(plan)
    assert plan.weekdays == (0, 2, 5)
    # « Objectif et volume » keeps them, whatever the form sends, and draws its week on them
    await client.post("/coaching/plan", data={"intent": "progresser", "goal": "none", "base": "200", "peak": "", "kept": "1"})
    await db_session.refresh(plan)
    assert (plan.weekdays, plan.long_day, plan.weekday_minutes, plan.base_minutes) == ((0, 2, 5), 5, 60, 200)
    pv = (await client.get("/coaching/apercu", params={"intent": "progresser", "goal": "none", "base": "200", "kept": "1"},
                           headers=HTMX)).text
    assert "Choisis" not in pv and 'name="long_day"' not in pv and 'name="weekday"' not in pv and 'name="peak"' in pv


async def test_no_plan_no_availability(client, people, db_session, clock):
    assert 'id="dispos"' not in (await _as(client, people.athlete).get("/coaching?refaire=1")).text
    assert (await client.post("/coaching/dispos", data={"days": ["1", "3"]})).status_code == 404
