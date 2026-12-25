"""Coaching › the athlete's heart rate and recovery shown to a person following the plan (owner, 8 Dec 2026: « Je veux
voir toute ces données en fait »; docs/coaching.md › « Ce que voit la personne qui suit ton plan »).

The athlete decides, per follower, off by default, withdrawable in one tap: « Montrer aussi mon cardio et ma
récupération à <Prénom> ». Off (every existing link): exactly what the follower saw before — no health value on any
of their pages. On: the heart-rate targets, the run's average and its laps' heart rate, the reasons of the automatic
adjustments (never the undo), the low morning's line, the run's readings, and a read-only « Santé de <Prénom> ».
Never, whatever the switch: the agenda, the places of a run, the weight, another follower. The athlete's health
consent is a prerequisite (withdrawn: everything goes, every switch cleared); removing the follower or the follower
leaving clears it; the export says who sees it and since when; the account's deletion takes it."""
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.activity import Activity
from app.models.coaching import CoachingLink
from app.models.health import HealthMetric
from app.services import coaching as co
from app.services import coaching_view as cv
from tests.test_coaching import HTMX, _as, _run, people  # noqa: F401
from tests.test_coaching_form import _wednesday
from tests.test_coaching_goal import clock  # noqa: F401
from tests.test_coaching_runs import INTERVALS, _club

SWITCH_LABEL = "Montrer aussi mon cardio et ma récupération à Florent"
SWITCH_SAID = "Florent verra aussi ton cardio, ta récupération, ta page Santé et la raison des ajustements. Tu peux l’arrêter à tout moment."
LEAD = ("La personne à qui tu donnes le code voit ton plan. Ensuite, ici, tu peux l’autoriser à le modifier. "
        "Tes données de santé&nbsp;: seulement si tu le décides, pour chaque personne.")
QUIET = "ne partage pas"  # the line the owner had removed (8 Dec 2026): never on any screen
# distinctive values seeded for the athlete: none may reach a follower while the switch is off
RUN_HR, LAP_HR, MAX_HR, WEIGHT = 163, 171, 197, 61.7
HEALTH_WORDS = ("bpm", "FC moyenne", "récupération basse", "Récupération basse", "allégée", "VFC", "FC de repos",
                "Santé de", "comptée comme", "/sante", "pf-fitness-only", "Données fournies par COROS",
                "average_heartrate", "battements")


def _main(html: str) -> str:
    """The page's content (the follower's own navigation aside), after the tag that opens it: its data-build is a hash
    of the assets, which may hold any seeded number by chance (« …f163d… », 23 Dec 2026)."""
    return html.split('id="main-content"')[-1].partition(">")[2].split("<footer")[0].split('<nav aria-label="Navigation mobile"')[0]


def _no_health(html: str) -> None:
    """None of the athlete's health words nor seeded values in a follower's page (the values read as text: a number
    inside a drawing's coordinates is not one)."""
    main = _main(html)
    for word in HEALTH_WORDS:
        assert word not in main, word
    text = re.sub(r"<[^>]+>", " ", main)
    for value in (RUN_HR, LAP_HR, MAX_HR, str(WEIGHT), str(WEIGHT).replace(".", ",")):
        assert not re.search(rf"(?<![\d.,]){re.escape(str(value))}(?![\d.,])", text), value


def _switch(html: str, coach_id: int) -> str:
    return re.search(rf'<button[^>]*id="coach-health-{coach_id}"[^>]*>', html).group(0)


async def _scene(client, db, people, clock):
    """Stella's plan read on its Wednesday: her health consent, low nights (her hard session lightened: the form's
    line), her maximum heart rate (the targets in bpm), Tuesday's run with a heart rate and its laps' (the readings),
    a weight; Florent follows the plan (the switch off, as every link made before)."""
    athlete, coach = people.athlete, people.coach
    plan = await _wednesday(client, db, athlete, clock)
    athlete.max_heart_rate = MAX_HR
    tue = clock.day - timedelta(days=1)
    db.add(_club(athlete, tue, 1, minutes=40, laps=[{**lap, "average_heartrate": LAP_HR} for lap in INTERVALS],
                 hr=RUN_HR))
    db.add(_run(athlete, clock.day - timedelta(days=2), 30, 2, name="Footing du lundi"))  # outside the plan: read
    db.add(HealthMetric(user_id=athlete.id, date=clock.day, metric="weight", value=WEIGHT, source="COROS"))
    db.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db.flush()
    await co.sync(db, plan, athlete)
    return plan, tue


async def _follower_pages(client, athlete, coach, wed, tue) -> list[str]:
    _as(client, coach)
    base = f"/coaching/athletes/{athlete.id}"
    return [(await client.get(f"{base}?jour={wed}")).text, (await client.get(f"{base}?jour={tue}")).text,
            (await client.get(f"{base}?jour={wed}&vue=mois")).text,
            (await client.get(f"{base}/calendar?jour={tue}", headers=HTMX)).text,
            (await client.get("/coaching/athletes")).text]


# ── off: the default, exactly what the follower saw before ─────────────────

async def test_off_by_default_no_health_value_reaches_any_follower_page(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    _plan, tue = await _scene(client, db_session, people, clock)
    wed = clock.day
    link = await co.link_of(db_session, athlete.id, coach.id)
    assert link.health_shared_at is None, "off by default"
    # the athlete reads them (the scene is real)
    mine = (await _as(client, athlete).get(f"/coaching?jour={tue}")).text
    run_id = re.search(r'id="ressenti" href="/activity/(\d+)', mine).group(1)
    run_page = (await client.get(f"/activity/{run_id}")).text
    assert f">{RUN_HR}<small> bpm" in run_page and "FC moyenne" in run_page
    assert "récupération basse" in (await client.get(f"/coaching?jour={wed}")).text
    pages = await _follower_pages(client, athlete, coach, wed, tue)
    for html in pages:
        _no_health(html)
    head = pages[0].split('id="coach-main"')[0]
    assert QUIET not in pages[0], "no line saying what is not shared: the reader can do nothing with it"
    assert "coach-health-link" not in head and "<form" not in head.split("</h1>")[1], "nothing that asks"
    assert (await client.get(f"/coaching/athletes/{athlete.id}/sante")).status_code == 404


# ── the switch: the athlete's, per person ──────────────────────────────────

async def test_the_athlete_turns_it_on_and_off_per_person_with_its_date(client, people, db_session, clock):
    athlete, coach, other = people.athlete, people.coach, people.outsider
    await _scene(client, db_session, people, clock)
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=other.id))
    await db_session.flush()
    page = (await _as(client, athlete).get("/coaching?refaire=1&outil=partage")).text
    panel = page.split('id="partage"')[1].split("</details>")[0]
    assert LEAD in panel and "jamais tes données de santé" not in panel
    assert SWITCH_LABEL in panel and SWITCH_SAID in panel and "Montrer aussi mon cardio et ma récupération à Autre" in panel
    assert 'aria-checked="false"' in _switch(panel, coach.id) and 'value="on"' in _switch(panel, coach.id)
    r = await client.post(f"/coaching/coaches/{coach.id}/sante", data={"value": "on"})
    assert r.status_code == 303 and r.headers["location"] == "/coaching?refaire=1&outil=partage#partage"
    page = (await client.get(r.headers["location"])).text
    assert 'aria-checked="true"' in _switch(page, coach.id)
    assert 'aria-checked="false"' in _switch(page, other.id), "per person"
    link = await co.link_of(db_session, athlete.id, coach.id)
    await db_session.refresh(link)
    assert link.health_shared_at is not None, "the consent's date"
    assert (await co.link_of(db_session, athlete.id, other.id)).health_shared_at is None
    # « Comment ça marche » no longer says « ne voit jamais pourquoi »
    how = (await client.get("/coaching?refaire=1")).text.split('id="methode"')[1]
    assert cv.NEVER_WHY not in how and cv.SHARED_WHY in how
    # off in one tap, without JavaScript too
    r = await client.post(f"/coaching/coaches/{coach.id}/sante", data={"value": "off"})
    assert r.status_code == 303 and r.headers["location"] == "/coaching?refaire=1&outil=partage#partage"
    await db_session.refresh(link)
    assert link.health_shared_at is None
    how = (await client.get("/coaching?refaire=1")).text.split('id="methode"')[1]
    assert cv.NEVER_WHY in how


async def test_only_the_athlete_sets_it(client, people, db_session, clock):
    athlete, coach, other = people.athlete, people.coach, people.outsider
    await _scene(client, db_session, people, clock)
    # the follower: no route of theirs sets it (they have no plan shared to the athlete)
    assert (await _as(client, coach).post(f"/coaching/coaches/{athlete.id}/sante",
                                          data={"value": "on"})).status_code == 404
    assert (await client.post(f"/coaching/athletes/{athlete.id}/sante", data={"value": "on"})).status_code == 405
    # someone who follows nothing of hers, nor anyone she shares with
    assert (await _as(client, athlete).post(f"/coaching/coaches/{other.id}/sante",
                                            data={"value": "on"})).status_code == 404
    assert (await co.link_of(db_session, athlete.id, coach.id)).health_shared_at is None
    # from another site: refused as every form
    r = await _as(client, athlete).post(f"/coaching/coaches/{coach.id}/sante", data={"value": "on"},
                                         headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert (await co.link_of(db_session, athlete.id, coach.id)).health_shared_at is None


async def test_without_the_athletes_health_consent_there_is_no_switch(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    await _scene(client, db_session, people, clock)
    athlete.health_consent_at = athlete.health_consent_version = None
    await db_session.flush()
    page = (await _as(client, athlete).get("/coaching?refaire=1&outil=partage")).text
    panel = page.split('id="partage"')[1].split("</details>")[0]
    assert f'id="coach-health-{coach.id}"' not in panel and "donne d’abord ton accord" in panel and LEAD in panel
    r = await client.post(f"/coaching/coaches/{coach.id}/sante", data={"value": "on"})
    assert r.status_code == 200 and co.HEALTH_REFUSED in r.text
    assert (await co.link_of(db_session, athlete.id, coach.id)).health_shared_at is None


# ── on: what the follower then reads ───────────────────────────────────────

async def _on(client, db, athlete, coach):
    r = await _as(client, athlete).post(f"/coaching/coaches/{coach.id}/sante", data={"value": "on"})
    assert r.status_code == 303


async def test_on_the_follower_reads_the_heart_rate_the_recovery_and_the_readings(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    _plan, tue = await _scene(client, db_session, people, clock)
    wed = clock.day
    await _on(client, db_session, athlete, coach)
    base = f"/coaching/athletes/{athlete.id}"
    page = (await _as(client, coach).get(f"{base}?jour={wed}")).text
    assert f'<a class="pf-coach-health" id="coach-health-link" href="{base}/sante">' in page and QUIET not in page
    detail = page.split('<section class="pf-cal-detail" id="jour"')[1].split("</section>\n    </div>")[0]
    # the low morning: the form's reason, the way to « Santé de Stella », where it was read, « pas un avis médical »
    assert f'<a href="{base}/sante">Séance allégée\u00a0: récupération basse ce matin</a>' in detail
    assert "Données fournies par COROS" in detail and "ce n’est pas un avis médical" in page
    # « Prévu »: the heart-rate targets in bpm (from her maximum)
    week = page.split('data-view="semaine"')[1].split('data-view="mois"')[0]
    assert "bpm" in week
    # « Fait »: the average and the laps' heart rate; the readings; never her controls nor the activity's page
    done = (await client.get(f"{base}?jour={tue}")).text
    tue_detail = done.split('<section class="pf-cal-detail" id="jour"')[1].split("</section>\n    </div>")[0]
    assert f">{RUN_HR}<small> bpm" in tue_detail and "FC moyenne" in tue_detail
    assert f'{LAP_HR}' in tue_detail, "the laps chart's heart rate"
    assert "/activity/" not in tue_detail and "/runs/" not in tue_detail and "data-feel" not in tue_detail
    # nothing of the agenda, the weight, another follower — whatever the switch
    for html in (page, done):
        main = _main(html)
        assert "Indispo" not in main and "agenda" not in main.lower().replace("coaching-agenda", "")
        assert str(WEIGHT).replace(".", ",") not in main and "Poids" not in main
        assert "Annuler cet ajustement" not in main and "/lighten" not in main and "Alléger aujourd" not in main


async def test_turned_off_it_is_gone_at_the_next_page_load(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    _plan, tue = await _scene(client, db_session, people, clock)
    await _on(client, db_session, athlete, coach)
    base = f"/coaching/athletes/{athlete.id}"
    assert "FC moyenne" in (await _as(client, coach).get(f"{base}?jour={tue}")).text
    shared = await client.get(f"{base}/sante")
    assert shared.status_code == 200
    for js in ("/static/js/pf-viz.js", "/static/js/sante-charts.js"):  # the same charts as /sante, drawn here too
        assert shared.text.count(f'<script defer src="{js}?v=') == 1, js
    await _as(client, athlete).post(f"/coaching/coaches/{coach.id}/sante", data={"value": "off"})
    for html in await _follower_pages(client, athlete, coach, clock.day, tue):
        _no_health(html)
    assert (await client.get(f"{base}/sante")).status_code == 404
    assert (await client.get(f"{base}/calendar?jour={tue}", headers=HTMX)).status_code == 200


# ── « Santé de <Prénom> » ──────────────────────────────────────────────────

async def test_the_health_page_is_hers_read_only_and_only_for_the_person_she_chose(client, people, db_session, clock):
    athlete, coach, other = people.athlete, people.coach, people.outsider
    await _scene(client, db_session, people, clock)
    url = f"/coaching/athletes/{athlete.id}/sante"
    assert (await _as(client, coach).get(url)).status_code == 404, "the switch off"
    assert (await _as(client, other).get(url)).status_code == 404, "someone who does not follow the plan"
    await _on(client, db_session, athlete, coach)
    r = await _as(client, coach).get(url)
    assert r.status_code == 200
    page = _main(r.text)
    assert "Santé de Stella" in page and f'href="/coaching/athletes/{athlete.id}"' in page
    assert 'class="pf-dials"' in page and 'id="sommeil"' in page and "VFC" in page
    assert "Données fournies par COROS" in page and page.count("ce n’est pas un avis médical") == 1
    # read-only: no source to connect, no activity, no Réglages, no export; never the weight
    for word in ("/activity/", "/settings", "Connecter", "/export", "hx-post", "<form", "Poids", "masse grasse",
                 str(WEIGHT).replace(".", ",")):
        assert word not in page, word
    assert (await _as(client, other).get(url)).status_code == 404, "still not for another account"
    # a former follower
    await _as(client, athlete).post(f"/coaching/coaches/{coach.id}/revoke")
    assert (await _as(client, coach).get(url)).status_code == 404


async def test_the_athletes_health_consent_withdrawn_takes_it_all_and_clears_the_switch(client, people, db_session,
                                                                                         clock):
    athlete, coach = people.athlete, people.coach
    _plan, tue = await _scene(client, db_session, people, clock)
    await _on(client, db_session, athlete, coach)
    # the consent withdrawn without the erasure (a new text to accept): nothing shown meanwhile
    athlete.health_consent_version = "old"
    await db_session.flush()
    assert (await _as(client, coach).get(f"/coaching/athletes/{athlete.id}/sante")).status_code == 404
    assert "FC moyenne" not in (await client.get(f"/coaching/athletes/{athlete.id}?jour={tue}")).text
    from app.services import health_consent

    health_consent.record(athlete)  # given again: an older choice does not come back by itself
    await db_session.flush()
    link = await co.link_of(db_session, athlete.id, coach.id)
    assert not co.health_shared(link, athlete)
    assert (await client.get(f"/coaching/athletes/{athlete.id}/sante")).status_code == 404
    # the withdrawal (Réglages): the switch is cleared
    await _on(client, db_session, athlete, coach)
    await health_consent.erase_health_data(db_session, athlete.id)
    await db_session.refresh(link)
    assert link.health_shared_at is None
    assert (await _as(client, coach).get(f"/coaching/athletes/{athlete.id}/sante")).status_code == 404


async def test_removing_the_follower_or_the_follower_leaving_clears_it(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    plan, _tue = await _scene(client, db_session, people, clock)
    await _on(client, db_session, athlete, coach)
    await _as(client, coach).post(f"/coaching/athletes/{athlete.id}/leave")
    assert await co.link_of(db_session, athlete.id, coach.id) is None
    # back with a new code: off again
    now = datetime.now(timezone.utc)
    code = await co.new_invite(db_session, athlete.id, now)
    await co.accept_invite(db_session, coach, code, now)
    link = await co.link_of(db_session, athlete.id, coach.id)
    assert link is not None and link.health_shared_at is None
    await _on(client, db_session, athlete, coach)
    await _as(client, athlete).post(f"/coaching/coaches/{coach.id}/revoke")
    assert await co.link_of(db_session, athlete.id, coach.id) is None
    assert (await _as(client, coach).get(f"/coaching/athletes/{athlete.id}/sante")).status_code == 404


# ── the export, the deletion ───────────────────────────────────────────────

async def test_the_export_says_who_sees_it_and_since_when(client, people, db_session, clock):
    from app.services import data_export

    athlete, coach = people.athlete, people.coach
    await _scene(client, db_session, people, clock)
    out = await data_export.coaching(db_session, athlete)
    assert out["coachs"] == [{"prenom": "Florent", "depuis": out["coachs"][0]["depuis"], "voit_sante_depuis": None,
                             "peut_modifier": True}]
    await _on(client, db_session, athlete, coach)
    out = await data_export.coaching(db_session, athlete)
    assert out["coachs"][0]["voit_sante_depuis"], "since when"
    theirs = await data_export.coaching(db_session, coach)
    assert theirs["athletes_suivis"] == [{"prenom": "Stella", "depuis": theirs["athletes_suivis"][0]["depuis"],
                                          "peut_modifier": True}], \
        "the athlete's choice is in the athlete's export"


async def test_the_link_and_its_choice_go_with_the_athletes_plan(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    await _scene(client, db_session, people, clock)
    await _on(client, db_session, athlete, coach)
    await co.delete_plan(db_session, athlete.id)
    assert (await db_session.execute(select(CoachingLink))).scalars().all() == []


def test_the_column_is_a_nullable_date_off_by_default():
    column = CoachingLink.__table__.c.health_shared_at
    assert column.nullable and column.server_default is None and column.default is None



async def test_the_runs_readings_follow_the_switch_never_their_corrections(client, people, db_session, clock):
    """Tuesday's 1 h 35 club run instead of the footing (tests/test_coaching_runs._owner): what it
    changed is said to the follower, never as an action (her taps)."""
    from app.services import health_consent
    from tests.test_coaching_runs import TUE, _owner
    from tests.test_coaching_start import MONDAY

    athlete, coach = people.athlete, people.coach
    clock.day = MONDAY
    await _owner(client, db_session, people, clock)
    health_consent.record(athlete)
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db_session.flush()
    mine = (await _as(client, athlete).get(f"/coaching?jour={TUE}")).text
    assert "comptée comme" not in mine and "Corriger" not in mine and "Remplacée" in mine
    url = f"/coaching/athletes/{athlete.id}?jour={TUE}"
    off = _main((await _as(client, coach).get(url)).text)
    assert "comptée comme" not in off and "/runs/" not in off
    await _on(client, db_session, athlete, coach)
    on = _main((await _as(client, coach).get(url)).text)
    assert "Mercredi devient une récup." in on
    assert "/runs/" not in on and "Corriger" not in on and "Pas tous les" not in on


def test_the_migration_is_in_the_chain_and_round_trips():
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from tests.test_sleep_need_migrations import _load
    from tests.test_sleep_need_migrations import _run as run_migration

    root = Path(__file__).resolve().parents[1]
    mig = _load("d5e6f7a8b9c1_follower_health")
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    assert mig.down_revision == "c4d5e6f7a8b9" and mig.revision in {r.revision for r in script.walk_revisions()}
    eng = sa.create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(sa.text("CREATE TABLE coaching_links (id INTEGER PRIMARY KEY, athlete_id INTEGER, coach_id INTEGER)"))
        c.execute(sa.text("INSERT INTO coaching_links (athlete_id, coach_id) VALUES (1, 2)"))
        run_migration(c, mig.upgrade)
        assert c.execute(sa.text("SELECT health_shared_at FROM coaching_links")).scalar() is None, "existing: off"
        run_migration(c, mig.downgrade)
        assert "health_shared_at" not in {x["name"] for x in sa.inspect(c).get_columns("coaching_links")}


async def test_the_privacy_policy_says_what_may_be_shown_and_how_to_stop(client):
    page = (await client.get("/privacy")).text
    row = page.split("Coaching (bêta) · ton cardio et ta récupération montrés")[1].split("</tr>")[0]
    assert "Montrer aussi mon cardio et ma récupération à …" in row and "ta page Santé (sommeil, VFC, FC de repos)" in row
    assert "Tu l’arrêtes à tout moment en touchant le même interrupteur." in row
    assert "Jamais ton agenda, le lieu de tes sorties, ton poids" in row
    assert "jamais la raison d’un ajustement" not in page and "jamais pourquoi" not in page, "no longer true for all"


async def test_the_followed_plans_are_one_touch_away_at_the_top_of_coaching(client, people, db_session, clock):
    """« Mon plan » and each plan followed under the title, on the follower's own page and on the followed one
    (owner, 8 Dec 2026: « Pourquoi je vois pas son plan ? », then « on ne peut pas … la simplifier ? »: the one way
    between the plans, no list to go through); nothing for who follows nobody."""
    athlete, coach = people.athlete, people.coach
    await _scene(client, db_session, people, clock)
    page = (await _as(client, coach).get(f"/coaching/athletes/{athlete.id}")).text
    nav = re.search(r'<nav class="pf-coach-plans" aria-label="Plans">(.*?)</nav>', page, re.S).group(1)
    assert '<a href="/coaching?refaire=1">Mon plan</a>' in nav, "the follower has no plan: « Mon plan » makes one"
    assert nav.count("<a ") == 2, "the plans alone (owner, 23 Dec 2026: « encombré »)"
    assert page.count('href="/coaching/athletes"') == 1, "one more code: under the followed plan"
    assert "Plans suivis" not in page and '<h1 class="pf-h1">Coaching</h1>' in page
    assert f'<a href="/coaching/athletes/{athlete.id}" aria-current="page">Stella</a>' in nav
    # the athlete follows nobody: no row on her own page
    assert "pf-coach-plans" not in (await _as(client, athlete).get("/coaching")).text


async def test_a_run_s_automatic_kilometre_laps_are_kilometres_never_intervals(client, people, db_session, clock):
    """Owner, 22 Dec 2026: « Je n'ai jamais appuyé sur lap et pourtant tu as split par km »."""
    _plan, tue = await _scene(client, db_session, people, clock)
    url = f"/coaching?jour={tue}"
    page = (await _as(client, people.athlete).get(url)).text
    cell = page.split(f'id="coach-w-{tue}"')[1].split("</a>")[0]
    assert cell.count("<rect ") > 4 and "is-plain" not in cell  # pressed laps: drawn
    run_url = f"/activity/{re.search(r'id=.ressenti. href=./activity/([0-9]+)', page).group(1)}"
    assert "pf-laps-chart" in (await client.get(run_url)).text
    run = (await db_session.execute(select(Activity).where(Activity.user_id == people.athlete.id,
                                                           Activity.average_heartrate == RUN_HR))).scalars().one()
    run.laps = [{"distance": 1000, "moving_time": 282 + 30 * (i % 3)} for i in range(8)] + [
        {"distance": 499.11, "moving_time": 173}]
    await db_session.flush()
    page = (await client.get(url)).text
    cell = page.split(f'id="coach-w-{tue}"')[1].split("</a>")[0]
    assert cell.count("<rect ") == 1 and "is-plain" in cell, "one block in the calendar too (owner, 23 Dec 2026)"
    page = (await client.get(run_url)).text
    assert 'data-viz-key="kilometres"' in page and "Par kilomètre" in page and "Intervalles <span" not in page
