"""Coaching is a calendar (owner, 2–4 Dec 2026; docs/coaching.md › « Les écrans »): the plan at a glance with its
legend right under it and one sentence on its volume; the week or the month, each day saying what is planned, what
was done, « pas faite », « Indispo », « hors plan »; the day's « Prévu » (a line per block, its targets labelled),
« Fait » (the run, its laps, the comparison in one sentence) and « Ressenti » (five labelled levels); the actions as
words; a day the athlete is not available moves its session; the address a notification opens
(/coaching?jour=YYYY-MM-DD#ressenti); the follower reads none of the athlete's health, heart rate, agenda or
ressenti buttons; a month draws without a stream and without a query per session."""
import re
from datetime import timedelta

from sqlalchemy import event

from app.models.coaching import CoachingLink, CoachingSession
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_screen as screen
from tests.test_coaching import HTMX, _as, _plan, _rows, _run, people  # noqa: F401
from tests.test_coaching_runs import INTERVALS, _club
from tests.test_coaching_start import MONDAY, _main, clock  # noqa: F401

TUE, WED, THU, FRI, SAT, SUN = (MONDAY + timedelta(days=i) for i in range(1, 7))
STEADY = [{"distance": 1900 + 50 * k, "moving_time": 600} for k in range(4)]  # four 10-min laps, steady


def _detail(page: str) -> str:
    return page.split('<section class="pf-cal-detail" id="jour"')[1].split("</section>")[0]


def _cell(page: str, view: str, day) -> str:
    return re.search(rf'<(?:a|button)[^>]*id="coach-{view}-{day}".*?</(?:a|button)>', page, re.S).group(0)


# ── the pure parts ──────────────────────────────────────────────────────────

def test_the_volume_sentence_says_how_it_evolves_and_why_it_stops():
    """« De … à … par semaine ; une semaine plus légère sur quatre. », and the real reason when it stops rising: the
    ceiling for the race, or — a three-day plan — the running days and the long run's cap (a rule doing its job:
    said, not changed)."""
    race = MONDAY + timedelta(weeks=25, days=5)
    goal = cp.Goal(race, 769, True, 1, "MaaXi", "objectif", 250.0, 80.0)

    def state_of(days, fixed=()):
        inp = cp.Inputs(days, 6, 300, MONDAY, goal, {}, intent=cp.COURSE, level=cp.REGULIER, fixed=fixed)
        weeks = cp.build(inp, MONDAY)
        rows = [CoachingSession(day=s.day, kind=s.kind, minutes=s.minutes, structure=s.structure, status=co.PLANNED)
                for w in weeks for s in w.sessions]
        plan = type("P", (), {"start_monday": MONDAY})()
        return type("S", (), {"rows": rows, "weeks": weeks, "inputs": inp, "plan": plan, "goal": goal})()

    five = screen.volume_line(state_of((1, 2, 3, 5, 6)))
    assert five == "De 5h00 à 11h25 par semaine ; une semaine plus légère sur quatre. Plafonné à 11h25\u00a0: le " \
                   "plafond pour une course de 12h49."
    three = screen.volume_line(state_of((0, 2, 6), (cp.Fixed(2, 95),)))
    assert three.endswith("Plafonné à 8h35\u00a0: trois jours de course, sortie longue de 3h30 au plus.")


def test_planned_lines_label_every_number():
    """« Prévu »: a line per block; the repetitions with their pace and heart rate « en fin d’effort », the
    recoveries « trot », the warm-up and the cool-down; on a hill « à l’effort », never a flat pace."""
    from app.services import coaching_pace as pace

    critical = pace.Critical(cs=4.0, d_prime=150.0, points=(), runs=30)
    row = CoachingSession(kind=cp.QUALITY, minutes=55, structure=cp.quality_session("intervalles", 6)[2])
    out = screen.plan_lines(row, critical=critical, reference=190)
    whats = [(line["what"], line["dur"]) for line in out["lines"]]
    assert whats == [("Échauffement", "15 min"), ("6 × 3\u00a0min", ""), ("Récup", "2\u00a0min"),
                     ("Retour au calme", out["lines"][-1]["dur"])]
    effort = out["lines"][1]["targets"]
    assert re.fullmatch(r"\d:\d\d\u2060–\u2060\d:\d\d\u202f/km", effort[0])
    assert effort[1] == "171\u2060–\u2060181\u202fbpm en fin d’effort"
    assert out["lines"][2]["targets"] == ["trot"] and out["distance"].startswith("≈")
    hills = CoachingSession(kind=cp.HILLS, minutes=50, structure=cp.quality_session("cotes_longues", 4)[2])
    lines = screen.plan_lines(hills, critical=critical, reference=None)["lines"]
    assert lines[1]["targets"][0] == "en côte, à l’effort" and "/km" not in " ".join(lines[1]["targets"])
    assert not any("bpm" in t for line in lines for t in line["targets"]), "no maximum: no heart rate"
    fixed = CoachingSession(kind=cp.QUALITY, minutes=95, structure=cp.fixed_structure(cp.Fixed(2, 95, "VMA club")))
    out = screen.plan_lines(fixed)
    assert out["fixed"] and out["lines"] == [{"what": "VMA club", "dur": "1h35", "targets": ["Son contenu est le tien"]}]


def test_the_laps_draw_the_run_and_a_run_without_laps_is_a_plain_block():
    graph = screen.laps_graph(INTERVALS)
    assert len(graph["blocks"]) == len(INTERVALS) and sum(b["effort"] for b in graph["blocks"]) == 8
    assert screen.laps_graph(None) is None and screen.laps_graph([{"moving_time": 600, "distance": 2000}]) is None
    # under four laps a run draws no shape (owner, 10 Dec 2026: a 9-min run of three laps was one white slab)
    three = [{"moving_time": 120, "distance": 250}, {"moving_time": 300, "distance": 1000},
             {"moving_time": 120, "distance": 260}]
    assert screen.laps_graph(three) is None and screen.laps_graph(three + three[:1]) is not None
    assert screen.block_graph()["plain"]


# ── the page ────────────────────────────────────────────────────────────────

async def test_the_page_is_the_plan_at_a_glance_and_a_calendar(client, people, db_session, clock):
    athlete = people.athlete
    await _plan(client, db_session, athlete, days=("1", "3", "5", "6"), base="240")
    full = (await client.get("/coaching")).text
    page = _main(full)
    plan = page[:page.index('<div class="pf-cal-layout">')]
    # the strip, its legend directly under it: the phases' names only, on one line (owner, 6 Dec 2026: « Il faut
    # alléger la partie coaching »); no dates and no volume sentence on the page
    assert plan.index('id="coach-road"') < plan.index('class="pf-cal-legend"')
    # the goal's flag stands over its bar: the strip that carries a flag says so and keeps the room over its bars
    # (owner, 26 Dec 2026, « Les petits flag pas terrible »: they were drawn half inside the tall bars)
    assert ('class="pf-cal-strip has-flags"' in plan) == ('class="pf-cal-bar is-race' in plan)
    css = open("app/static/css/interface.css", encoding="utf8").read()
    assert ".pf-cal-strip.has-flags { --pf-cal-room: 15px;" in css and "clip-path: polygon(0 0, 100% 28%" not in css
    # the current week named once under its bar; no figure floating over the bars (owner, 8 Dec 2026)
    assert re.search(r'<p class="pf-cal-nowline" aria-hidden="true"><span style="--pos: [\d.]+">cette semaine</span></p>', plan)
    assert "pf-cal-barlabel" not in plan and "pf-cal-figures" not in plan
    # the week open is outlined: the current one by default, the tapped one after a tap (owner, 17 Dec 2026)
    bars = re.findall(r'<a class="pf-cal-bar ([^"]*)"[^>]*id="coach-bar-([\d-]+)"', plan)
    assert [m for cls, m in bars if "is-selected" in cls] == [m for cls, m in bars if "is-current" in cls]
    other = next(m for cls, m in bars if "is-current" not in cls)
    tapped = (await client.get(f"/coaching/calendar?w={other}", headers=HTMX)).text
    picked = re.findall(r'<a class="pf-cal-bar ([^"]*)"[^>]*id="coach-bar-([\d-]+)"', tapped)
    assert [m for cls, m in picked if "is-selected" in cls] == [other]
    assert f'id="coach-bar-{other}" aria-label="' in tapped and 'aria-current="true"' in tapped
    # … its row tinted in the month, the others not; a bar says its week on hover; a week's line in the month opens
    # that week, the month kept (owner, 19 Dec 2026)
    rows = re.findall(r'<div class="pf-cal-row([^"]*)">\s*'
                      r'<a class="pf-cal-gutter pf-cal-weeklink" id="coach-mweek-([\d-]+)"', tapped)
    in_month = [m for _, m in rows]
    assert rows and [m for cls, m in rows if "is-selected" in cls] == ([other] if other in in_month else [])
    assert re.search(rf'id="coach-bar-{other}"[^>]*>\s*<i></i>'
                     r'<span class="pf-cal-tip[^"]*" aria-hidden="true">\d+[^<]* · [^<]+</span>', tapped)
    # the bubbles stay on the screen (owner, 20 Dec 2026, iPhone, a plan of 28 weeks): the first third of the bars
    # opens to the right, the last third to the left, the middle centred
    tips = re.findall(r'<span class="pf-cal-tip([^"]*)" aria-hidden="true">', tapped)
    n = len(tips)
    assert n >= 3 and tips == [" is-start" if i * 3 < n else (" is-end" if (n - 1 - i) * 3 < n else "")
                                for i in range(n)]
    month = re.search(r'name="m" value="([\d-]+)"', tapped).group(1)
    assert re.search(rf'hx-get="/coaching/calendar\?w={rows[-1][1]}&(amp;)?m={month}', tapped)
    assert plan.index('id="coach-road"') < plan.index('class="pf-cal-nowline"') < plan.index('class="pf-cal-legend"')
    assert '<li class="is-base"><i aria-hidden="true"></i>Progression</li>' in plan
    assert "pf-cal-sentence" not in page and "par semaine" not in plan and "nov." not in plan.split("pf-cal-legend")[1]
    # … they are on « Modifier mon plan » › « Comment mon plan est écrit », with the plan's own numbers
    edit = (await client.get("/coaching?refaire=1")).text
    how = edit[edit.index('id="methode"'):]
    how = how[:how.index("</details>")]
    assert re.search(r'<li class="is-base" aria-current="step"><i aria-hidden="true"></i><b>Progression '
                     r'<small>en ce moment</small></b><span>\d+[^<]*[a-zéû]+\.?</span></li>', how), "the phase of today"
    assert re.search(r"<p class=\"pf-srow-msg\">De \dh\d\d à \dh\d\d par semaine", how), "the volume, in words"
    # « Semaine | Mois » and ‹ › on one row, the week's title under it, short; the week's line in words
    top = page[page.index('class="pf-cal-bar-top"'):page.index('data-view="semaine"')]
    assert 'id="coach-vue-semaine"' in top and 'id="coach-next-w"' in top and 'id="coach-next-m"' in top
    assert re.search(r'id="coach-week-h"><span class="sr-only">Semaine du </span>16\u00a0nov\. – 22\u00a0nov\.</h2>',
                     page)
    assert re.search(r'<p class="pf-cal-weeksum"><b class="is-base">Progression</b> · <span aria-hidden="true">(\dh\d\d|\d+ min) '
                     r'faites · \dh\d\d prévues</span>', page)
    # no key under the calendar (owner, 8 Dec 2026: « pas besoin de tout décrire en texte si l'ux est bien fait »)
    assert "pf-cal-key" not in page and "entouré" not in page and "plein\u00a0: fait" not in page
    # the switch, both views, the day; never a « semaine prochaine » row nor a notice at the top
    assert ">Semaine</a>" in page and ">Mois</a>" in page and 'data-view="semaine"' in page and 'data-view="mois"' in page
    assert "Semaine prochaine" not in page and "pf-coach-runcard" not in page and "⋯" not in page
    assert "Fait autrement" not in page and 'aria-label="Autres actions"' not in page
    # every day says what it is to a screen reader; today's cell carries its date and « aujourd’hui »
    cell = _cell(page, "m", MONDAY)
    assert 'aria-label="lundi 16 novembre (aujourd’hui), ' in cell and 'aria-current="date"' in cell
    tue = _cell(page, "w", TUE)
    assert re.search(r'aria-label="mardi 17 novembre, [a-zé ]+ prévue, \d+ (minutes|heures?)', tue)


async def test_a_done_session_says_planned_and_done_with_its_laps_and_five_labelled_levels(client, people, db_session,
                                                                                            clock):
    athlete = people.athlete
    athlete.max_heart_rate = 190
    await _plan(client, db_session, athlete, days=("1", "2", "4", "5", "6"), base="300")
    clock.day = TUE
    db_session.add(_club(athlete, TUE, 1, minutes=40, laps=STEADY))
    await db_session.flush()
    page = _main((await client.get(f"/coaching?jour={TUE}")).text)
    tue = next(r for r in await _rows(db_session, athlete) if r.day == TUE)
    cell = _cell(page, "w", TUE)
    assert "is-done" in cell and 'class="pf-cal-graph is-done"' in cell and cell.count("<rect ") == 4, "its laps"
    assert "prévu 55′" in cell and ">40′<" in cell
    # planned against done: shortened (73 % of it run), its gauge; the week's bar shows the time run inside the plan
    assert "is-raccourcie" in cell and "--r: 73" in cell and 'class="pf-cal-ratio"' in cell
    bar = page.split(f'id="coach-bar-{MONDAY}"')[0].rsplit("<a ", 1)[1]
    assert "is-ran" in bar and "; --d: " in bar
    assert "40 minutes faites, 3 heures 55 prévues" in page.split(f'id="coach-bar-{MONDAY}"')[1].split("</a>")[0]
    detail = _detail(page)
    assert "Raccourcie · 40 min sur 55 min prévues (73\u00a0%)" in detail
    # the card opens the run's page, the one page of a session done (owner, 23 Dec 2026): planned, done, ressenti, laps
    assert f'id="ressenti" href="/activity/{tue.activity_id}#ressenti"' in detail and "data-feel" not in detail
    assert f'data-href="/activity/{tue.activity_id}#ressenti"' in cell and "Dis ton ressenti" in cell
    page = (await client.get(f"/activity/{tue.activity_id}")).text
    detail = page.split('id="seance"')[1].split("</section>")[0]
    assert re.search(r"<b>Prévu</b> 55.min", detail), detail[:900]
    assert "15 min de moins que prévu." in detail
    assert page.index('id="seance"') < page.index('data-viz-key="intervalles"') < page.index("Distance</p>")
    # the ressenti: five buttons, each with its word; #ressenti on it (no sentence saying what it is for: removed on
    # 8 Dec 2026, owner: texte inutile)
    assert "Ton ressenti ajuste les semaines suivantes." not in detail and 'id="ressenti"' in detail
    words = re.findall(r'id="seance-r-\d" data-feel aria-pressed="false"><i aria-hidden="true">'
                       r'\d</i><span>([^<]+)</span>', detail)
    assert words == ["Très facile", "Facile", "Bien", "Dur", "Très dur"]
    # the actions that apply, as words
    assert "Ce n’est pas cette séance" not in page and ">Ajouter une note</summary>" in detail


async def test_the_address_a_notification_opens(client, people, db_session, clock):
    """/coaching?jour=YYYY-MM-DD#ressenti: that day open, its week and its month shown, the ressenti's anchor on it
    (`d=` stays the same address of before); a day with nothing to rate keeps the anchor on the day."""
    athlete = people.athlete
    await _plan(client, db_session, athlete, days=("1", "3", "6"), base="180")
    clock.day = THU
    db_session.add(_run(athlete, TUE, 45, 1, name="Footing"))
    await db_session.flush()
    page = (await client.get(f"/coaching?jour={TUE}")).text
    detail = _detail(page)
    assert "Mardi 17 novembre" in detail and detail.count('id="ressenti"') == 1
    assert re.search(r'<a class="pf-cal-sopen is-link" id="ressenti" href="/activity/\d+#ressenti">', detail), \
        "a notification of before: the script follows it to the run's page"
    assert '<h2 class="pf-cal-title" id="coach-month-h">Novembre 2026</h2>' in page
    assert page == (await client.get(f"/coaching?d={TUE}")).text, "the address of before"
    rest = _detail((await client.get(f"/coaching?jour={MONDAY}")).text)
    assert '<span id="ressenti" class="pf-cal-anchor"></span>' in rest
    other = (await client.get("/coaching?jour=2026-12-24")).text
    assert '<h2 class="pf-cal-title" id="coach-month-h">Décembre 2026</h2>' in other


async def test_a_day_off_moves_its_session_and_back(client, people, db_session, clock):
    """« Je suis indisponible »: kept with the plan, its session moved as a full agenda day's is (the
    week's free day), the cell « Indispo » and where it went; « Je suis disponible » brings it back."""
    athlete = people.athlete
    plan = await _plan(client, db_session, athlete, days=("1", "2", "3", "4", "5", "6"), base="150")
    rows = [r for r in await _rows(db_session, athlete) if MONDAY < r.day <= SUN]
    taken = {r.day for r in rows}
    assert len(taken) < 6, "a free available day this week"
    thu = next(r for r in rows if r.kind in (cp.FOOTING, cp.RECUP) and r.day > TUE)
    WED_ = thu.day
    r = await client.post(f"/coaching/days/{WED_}/indispo", data={"value": "on", "w": str(MONDAY)}, headers=HTMX)
    assert r.status_code == 200
    await db_session.refresh(plan)
    assert co.off_days(plan) == {WED_} and plan.fixed == {"off": [WED_.isoformat()]}
    moved = await db_session.get(CoachingSession, thu.id)
    assert moved.day != WED_ and moved.auto_day == WED_ and moved.day.weekday() in plan.weekdays
    cell = _cell(r.text, "w", WED_)
    assert "is-off" in cell and '<span class="pf-cal-off">Indispo</span>' in cell and "→" in cell
    assert "indisponible" in cell
    detail = _detail(r.text)
    assert '<p class="pf-cal-offline is-off"><b>Indispo</b></p>' in detail and "tu as dit ne pas pouvoir courir" not in detail
    # « + » names the day shown after the swap, and gives it back
    assert 'id="coach-menu-day" hx-swap-oob="true"' in r.text
    menu = r.text.split('id="coach-menu-day"')[1]
    assert "<span>Je suis disponible</span></button>" in menu and '<input type="hidden" name="value" value="off">' in menu
    assert "séance déplacée à" not in r.text, "the week says nothing of an automatic change (owner, 9 Dec 2026): the cell's arrow and the day say it"
    # idempotent
    state = await co.sync(db_session, plan, athlete)
    assert next(x for x in state.rows if x.id == thu.id).day == moved.day
    # back
    r = await client.post(f"/coaching/days/{WED_}/indispo", data={"value": "off"}, headers=HTMX)
    await db_session.refresh(plan)
    assert not co.off_days(plan) and (await db_session.get(CoachingSession, thu.id)).day == WED_
    # today and the days behind: « Déplacer » instead; a follower: never
    r = await client.post(f"/coaching/days/{MONDAY}/indispo", data={"value": "on"}, headers=HTMX)
    assert "Choisis un jour à venir" in r.text
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=people.coach.id))
    await db_session.flush()
    assert (await _as(client, people.coach).post(f"/coaching/athletes/{athlete.id}/days/{WED_}/indispo",
                                                 data={"value": "on"})).status_code == 404


async def test_moving_by_keyboard_turns_the_days_into_buttons(client, people, db_session, clock):
    athlete = people.athlete
    await _plan(client, db_session, athlete, days=("1", "3", "6"), base="180")
    thu = next(r for r in await _rows(db_session, athlete) if r.day == THU)
    page = _main((await client.get(f"/coaching?jour={THU}")).text)
    assert f'id="coach-move-{thu.id}" class="pf-btn pf-btn-secondary pf-btn-sm"' in page
    moving = (await client.get(f"/coaching/calendar?jour={THU}&move={thu.id}", headers=HTMX)).text
    assert "Choisis un jour." in moving and f'action="/coaching/sessions/{thu.id}/move"' in moving
    sat = _cell(moving, "w", SAT)
    assert sat.startswith('<button type="submit" name="to" value="2026-11-21"') and 'aria-label="Déplacer au ' in sat
    assert "2 jours durs" in sat, "next to Sunday's long run: said in words, never refused"
    r = await client.post(f"/coaching/sessions/{thu.id}/move", data={"to": str(FRI), "w": str(MONDAY)}, headers=HTMX)
    assert (await db_session.get(CoachingSession, thu.id)).day == FRI and "Vendredi 20 novembre" in _detail(r.text)


async def test_the_follower_reads_the_calendar_and_none_of_the_athletes_private_data(client, people, db_session,
                                                                                    clock):
    athlete = people.athlete
    athlete.max_heart_rate = 190
    plan = await _plan(client, db_session, athlete, days=("1", "2", "4", "5", "6"), base="300")
    clock.day = TUE
    run = _club(athlete, TUE, 1, minutes=40, laps=[{**lap, "average_heartrate": 150} for lap in INTERVALS], hr=150)
    db_session.add(run)
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=people.coach.id))
    await db_session.flush()
    co.set_off(plan, THU, True, TUE)
    page = (await _as(client, people.coach).get(f"/coaching/athletes/{athlete.id}?jour={TUE}")).text
    main = page.split('id="coach-main"')[1].split('<nav aria-label="Navigation mobile"')[0]
    assert "Remplacée · 40 min" in main and 'data-viz-key="intervalles"' in main, "what was done (in place of the footing), its laps"
    for word in ("bpm", "Cardio", "Indispo", "indisponible", "Ton ressenti", "data-feel aria-pressed", "/activity/",
                 "Je ne suis pas disponible", "comptée comme", "Récupération", "/sante"):
        assert word not in main, word


async def test_without_javascript_every_part_is_a_link_or_a_form(client, people, db_session, clock):
    athlete = people.athlete
    await _plan(client, db_session, athlete, days=("1", "3", "6"), base="180")
    page = (await client.get("/coaching?vue=mois")).text
    assert 'class="pf-coach-main pf-cal-page" data-vue="mois"' in page and 'id="coach-vue-mois" data-vue-link="mois"' \
        in page and 'aria-current="true">Mois</a>' in page
    assert f'href="/coaching?jour={TUE}&amp;m=2026-11&amp;vue=mois#jour"' in page, "a day is its address"
    assert 'href="/coaching?m=2026-12&amp;vue=mois"' in page, "the next month"
    thu = next(r for r in await _rows(db_session, athlete) if r.day == THU)
    r = await client.post(f"/coaching/sessions/{thu.id}/status", data={"value": "missed", "back": str(THU),
                                                                         "m": "2026-11", "vue": "mois"})
    assert r.status_code == 303 and r.headers["location"] == f"/coaching?jour={THU}&m=2026-11-01&vue=mois#jour" \
        or r.headers["location"].startswith(f"/coaching?jour={THU}")


async def test_a_month_draws_without_a_stream_and_without_a_query_per_session(client, people, db_session, clock):
    """The month's runs and laps in one query; the query count does not grow with the sessions shown."""
    athlete = people.athlete
    athlete.max_heart_rate = 190
    await _plan(client, db_session, athlete, days=("0", "1", "2", "3", "5", "6"), base="360")
    clock.day = MONDAY + timedelta(days=13)
    for k in range(13):
        db_session.add(_club(athlete, MONDAY + timedelta(days=k), 10 + k, minutes=50, laps=INTERVALS))
    await db_session.flush()
    await client.get("/coaching")  # the plan read once (the matching writes)
    seen: list[str] = []
    engine = db_session.bind.sync_engine if hasattr(db_session.bind, "sync_engine") else db_session.bind

    def count(conn, cursor, statement, *a):
        seen.append(statement)
    event.listen(engine, "before_cursor_execute", count)
    try:
        page = (await client.get("/coaching?vue=mois")).text
    finally:
        event.remove(engine, "before_cursor_execute", count)
    sessions = page.count('class="pf-cal-item ')
    assert sessions >= 25, sessions
    assert not [s for s in seen if "streams_data" in s and "IS NOT NULL" not in s], "no stream read"
    laps = [s for s in seen if s.startswith("SELECT activities.id, activities.laps")]
    assert len(laps) == 1, laps
    assert len(seen) < 60, len(seen)
    print(f"queries for a month of {sessions} sessions: {len(seen)}")


async def test_the_day_panel_holds_the_day_and_what_can_be_done_with_it(client, people, db_session, clock):
    """Owner, 23 Dec 2026 (« Quand on clique sur un jour on l’ouvre dans une nouvelle fenêtre ? […] faut peut être jour
    puis séance ? »): « + » and the day tapped share one block; a plan only looked at keeps the day, without « + »."""
    athlete = people.athlete
    await _plan(client, db_session, athlete, days=("1", "3", "6"), base="180")
    thu = next(r for r in await _rows(db_session, athlete) if r.day == THU)

    def menu(html):
        return html.split('id="coach-menu-day"')[1].split('<div class="pf-coach-menu-all')[0]
    day = menu((await client.get(f"/coaching?jour={THU}")).text)
    assert f'data-psession="s{thu.id}"' in day and "data-add-session" in day and "Je suis indisponible" in day
    assert f'href="/coaching/evenements/nouveau?jour={THU}"' in day and "Rien de prévu" not in day
    free = menu((await client.get(f"/coaching?jour={THU + timedelta(days=1)}")).text)
    assert "Rien de prévu ce jour." in free and "data-psession" not in free
    # a day gone by: its panel says what it held, « + » is about today
    clock.day = TUE
    past = menu((await client.get(f"/coaching?jour={MONDAY}")).text)
    assert 'class="pf-coach-menu-acts is-plusonly"' in past and "data-add-session" not in past
    assert '<span class="is-plusonly">Aujourd’hui</span>' in past
    link = CoachingLink(athlete_id=athlete.id, coach_id=people.coach.id)
    db_session.add(link)
    await db_session.flush()
    _as(client, people.coach)
    seen = (await client.get(f"/coaching/athletes/{athlete.id}?jour={THU}")).text
    looked = seen.split('id="coach-menu-day"')[1].split("</details>")[0]
    assert f'data-psession="s{thu.id}"' in looked and "/indispo" not in looked and "/evenements" not in looked
    assert ("coach-add-session" in looked) == ('class="pf-coach-headbtns"' in seen)


async def test_a_session_never_says_changed_by_you(client, people, db_session, clock):
    """Owner, 23 Dec 2026, on « Modifiée par toi » (a weekly session, moved from a Wednesday marked « Indispo »): « Ça
    dit modifié par moi mais je n’ai rien créé ». One's own change is not told back; the day it came from is."""
    athlete = people.athlete
    _as(client, athlete)
    plan = await _plan(client, db_session, athlete, days=("1", "2", "4", "5", "6"), base="300")
    co.put_fixed(plan, (cp.Fixed(2, 95, cp.FIXED_NAME),))
    await co.sync(db_session, plan, athlete)
    wednesday, friday = MONDAY + timedelta(days=2), MONDAY + timedelta(days=4)
    row = next(r for r in await _rows(db_session, athlete) if r.day == wednesday)
    assert cp.is_weekly(row.structure)
    co.set_off(plan, wednesday, True, MONDAY)
    await co.sync(db_session, plan, athlete)
    await db_session.refresh(row)
    assert (row.day, row.origin) == (wednesday, "auto"), "the plan never moves a weekly session by itself"
    r = await client.post(f"/coaching/sessions/{row.id}/move", data={"to": friday.isoformat()}, headers=HTMX)
    await db_session.refresh(row)
    assert (row.day, row.origin) == (friday, "athlete")
    for page in (r.text, (await client.get(f"/coaching?d={friday}")).text):
        assert "Déplacée de mercredi" in page and "Modifiée par" not in page
    # moved while it still had no content (before the plan wrote it): the blocks come, the day chosen stays
    row.kind, row.structure = cp.QUALITY, cp.fixed_structure(cp.Fixed(2, 95))
    await co.sync(db_session, plan, athlete)
    assert row.day == friday and row.structure["weekly"] and row.structure["text"] and not cp.is_fixed(row.structure)
    r = await client.post(f"/coaching/sessions/{row.id}/weekly/content", data={"value": "free"}, headers=HTMX)
    await db_session.refresh(row)
    assert row.day == friday and cp.title(row.kind, row.structure) == cp.FREE_NAME
