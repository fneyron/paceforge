"""The Garmin contract (« Garmin Connect Developer Program Agreement », accepted 4 Dec 2026; services/garmin_data.py):
data that came through the official Garmin connector says so where it shows, in the « Garmin API Brand Guidelines »'
words (« Garmin [device model] », « Garmin » alone when the model is unknown; a derived value: Garmin listed as a data
source) — Activités (header, each entry, the detail and its laps), Santé (its heading, each panel it feeds),
Coaching (« Fait », the week and the month that draw a Garmin run, the recovery line — never a health word for the
person who follows the plan, but the runs they see attributed), Mes courses and the débrief, the data export, the
public API. The former link's history is not covered and shows as before. The CGU's providers clause (art. 5.3)."""
from datetime import date, datetime, time, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.config import settings
from app.dependencies import get_current_user
from app.models import Activity, HealthMetric, User
from app.models.coaching import CoachingLink, CoachingSession
from app.services import activity_sources, garmin_data
from tests.test_coaching import HTMX, _as, _plan, _rows, beta, people  # noqa: F401
from tests.test_coaching_form import _nights, _wednesday
from tests.test_coaching_goal import clock  # noqa: F401

VIA = "garmin_connect_api"
LINE = "Données fournies par Garmin"
DERIVED = "Calculé à partir de données d’appareils Garmin"
NOW = datetime.now(timezone.utc)


@pytest.fixture
def no_commit(db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)


@pytest.fixture
async def as_user(client: AsyncClient, test_user: User, no_commit):
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user  # type: ignore[attr-defined]
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        yield c


def _act(user, n: int, *, day: date | None = None, **cols) -> Activity:
    day = day or (NOW - timedelta(days=n)).date()
    base = dict(user_id=user.id, sport_type="Run", name=f"Sortie {n}", start_date=datetime.combine(day, time(7),
                timezone.utc), distance=10000.0, moving_time=3600, elapsed_time=3700, total_elevation_gain=100.0,
                average_heartrate=150.0, raw_data={})
    return Activity(**{**base, **cols})


def _garmin(user, n: int, device: str | None = "Forerunner 965", **cols) -> Activity:
    raw = {"source": "garmin", "via": VIA, **({"deviceName": device} if device else {})}
    return _act(user, n, garmin_activity_id=31_000 + n, raw_data=raw, **cols)


async def _to_garmin(db, user) -> None:
    """The athlete's health rows as the official connector writes them (source « Garmin », details.via)."""
    rows = (await db.execute(select(HealthMetric).where(HealthMetric.user_id == user.id))).scalars().all()
    for row in rows:
        row.source, row.details = "Garmin", {**(row.details or {}), "via": VIA}
    await db.flush()


# ── the words ───────────────────────────────────────────────────────────────

def test_the_words_are_the_guidelines_own():
    assert garmin_data.VIA == __import__("app.connectors.garmin_connect", fromlist=["VIA"]).VIA
    assert garmin_data.line("Forerunner 965") == "Données fournies par Garmin Forerunner 965"
    assert garmin_data.line() == LINE  # « If the device model is not provided … list Garmin as the data source »
    assert garmin_data.header_line(["Forerunner 965", None, "Edge 840", "Forerunner 965"]) == \
        "Données fournies par Garmin Edge 840, Garmin Forerunner 965"
    assert garmin_data.header_line([None]) == LINE
    assert garmin_data.derived()["line"] == DERIVED
    # the brand written once, whatever the payload's spelling
    assert garmin_data.device_model({"via": VIA, "deviceName": "Garmin  fēnix 8"}) == "fēnix 8"
    assert garmin_data.device_model({"via": VIA, "deviceName": "  "}) is None
    # the former link's history (no via) and other services' payloads are never attributed
    assert garmin_data.activity_source({"source": "garmin", "deviceName": "Forerunner 965"}) is None
    assert garmin_data.activity_source({"device_name": "Garmin Forerunner 965"}) is None
    assert garmin_data.activity_source(None) is None


async def test_a_row_strava_takes_over_keeps_the_garmin_mark(db_session, test_user):
    watch = _garmin(test_user, 1, laps=[{"moving_time": 600, "distance": 2000}])
    db_session.add(watch)
    await db_session.flush()
    strava = _act(test_user, 1, strava_activity_id=4242, raw_data={"device_name": "Garmin Forerunner 965"})
    row = await activity_sources.adopt_watch_twin(db_session, strava)
    assert row.id == watch.id and row.raw_data["device_name"] == "Garmin Forerunner 965"
    assert garmin_data.activity_source(row.raw_data)["name"] == "Garmin Forerunner 965"
    assert garmin_data.carry({}, {"a": 1}) == {"a": 1}  # nothing from Garmin: nothing added


# ── Activités ───────────────────────────────────────────────────────────────

async def test_the_activities_list_says_it_in_its_header_and_each_entry_names_its_device(as_user, db_session,
                                                                                       test_user):
    db_session.add(_act(test_user, 1, strava_activity_id=901))
    db_session.add(_act(test_user, 2, garmin_activity_id=777, raw_data={"source": "garmin"}))  # the former link's
    await db_session.flush()
    page = (await as_user.get("/activities")).text
    assert LINE not in page and 'data-source="garmin"' not in page
    db_session.add(_garmin(test_user, 3))
    await db_session.flush()
    page = (await as_user.get("/activities")).text
    header = f'data-source="garmin">{LINE}</p>'
    assert page.index('class="pf-h1 ') < page.index(header) < page.index("pf-activity-row")  # under the title
    assert page.count('<span class="pf-source-inline" data-source="garmin">Garmin Forerunner 965</span>') == 1
    more = (await as_user.get("/partials/activities?page=1")).text
    assert "Garmin Forerunner 965" in more


async def test_an_activity_says_it_under_its_date_and_in_its_laps(as_user, db_session, test_user):
    laps = [{"moving_time": 300, "elapsed_time": 300, "distance": 1200, "average_heartrate": 150}] * 4
    named = _garmin(test_user, 1, laps=laps)
    plain = _garmin(test_user, 2, device=None)
    legacy = _act(test_user, 3, garmin_activity_id=778, raw_data={"source": "garmin", "deviceName": "Forerunner 965"})
    db_session.add_all([named, plain, legacy])
    await db_session.flush()
    page = (await as_user.get(f"/activity/{named.id}")).text
    assert page.count(">Données fournies par Garmin Forerunner 965</p>") == 2  # the date's line, the laps' fold
    assert page.index("Données fournies par Garmin Forerunner 965") < page.index("Distance")
    assert f">{LINE}</p>" in (await as_user.get(f"/activity/{plain.id}")).text
    assert LINE not in (await as_user.get(f"/activity/{legacy.id}")).text


# ── Santé ───────────────────────────────────────────────────────────────────

async def test_sante_says_it_under_its_heading_and_each_panel_and_not_for_the_former_history(as_user, db_session,
                                                                                            test_user):
    await _nights(db_session, test_user, NOW.date(), days=30)
    await db_session.execute(update(HealthMetric).where(HealthMetric.user_id == test_user.id).values(source="Garmin"))
    page = (await as_user.get("/sante")).text
    # the former link's nights: no Garmin contract line, only the foot naming every brand (owner, 2026-12-18)
    assert 'data-source="garmin"' not in page and DERIVED not in page
    assert f'pf-source-foot" data-source="all">{LINE}</p>' in page
    await _to_garmin(db_session, test_user)
    # rewritten within the test's second (SQLite) or transaction (PostgreSQL's now()): the kept page
    # (routers.sante.cached_health_page) cannot tell (a real sync always moves updated_at): computed again
    from app.routers import sante
    sante.forget_pages()
    page = (await as_user.get("/sante")).text
    assert page.index(f'pf-source-head" data-source="garmin">{LINE}') < page.index("pf-dials")
    sommeil = page.split('<section id="sommeil"')[1].split("</section>")[0]
    assert LINE in sommeil and DERIVED in page.split('<section id="recuperation"')[1].split("</section>")[0]
    assert "COROS" not in page.split('<section id="sommeil"')[1].split("</header>")[0]


async def test_sante_with_little_data_names_garmin_once_and_draws_no_empty_chart(as_user, db_session, test_user):
    """Owner's captures, 2026-12-25: one Garmin run, a typed weight, no night. The line under the heading and the one
    under Entraînement stay (the guidelines); a card with nothing of Garmin's, and the foot, no longer repeat it."""
    test_user.weight_kg, test_user.birth_date, test_user.max_heart_rate = 64.0, None, None
    db_session.add(_garmin(test_user, 21))
    db_session.add(HealthMetric(user_id=test_user.id, date=NOW.date(), metric="steps", value=6000, source="Garmin",
                                details={"via": VIA}))
    await db_session.flush()
    page = (await as_user.get("/sante")).text
    assert page.count(f">{LINE}</p>") == 1 and page.count(f">{DERIVED}</p>") == 1
    assert page.index(LINE) < page.index("pf-dials") and "pf-source-foot" not in page
    charge = page.split('id="charge-detail"')[1].split("</section>")[0]
    assert "1 semaine sur 8" in charge and charge.count('class="is-on"') == 1 and "data-ec" not in charge
    assert "régulière" not in charge
    assert 'href="/settings#birth-date">Ajouter ma date de naissance</a>' in page
    # a Garmin weigh-in: Corps says it
    db_session.add(HealthMetric(user_id=test_user.id, date=NOW.date(), metric="weight", value=63.5, source="Garmin",
                                details={"via": VIA, "measured_at": NOW.isoformat()}))
    await db_session.flush()
    from app.routers import sante
    sante.forget_pages()
    page = (await as_user.get("/sante")).text
    assert LINE in page.split('<section id="courbes"')[1].split("</section>")[0]


# ── Coaching ────────────────────────────────────────────────────────────────

async def test_a_garmin_run_is_attributed_in_fait_and_the_calendar_for_both_readers(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    await _plan(client, db_session, athlete)
    row = (await _rows(db_session, athlete))[0]
    clock.day = row.day
    db_session.add(_garmin(athlete, 0, day=row.day, moving_time=row.minutes * 60))
    await db_session.flush()
    page = (await _as(client, athlete).get(f"/coaching?jour={row.day}")).text
    linked = (await db_session.execute(select(CoachingSession.activity_id).where(CoachingSession.id == row.id))).scalar()
    assert linked is not None
    card = page.split('id="ressenti" href="/activity/')[1].split("</article>")[0]
    assert "Données fournies par Garmin Forerunner 965</p>" in card  # right under the card's figures
    week = page.split('data-view="semaine"')[1].split('class="pf-cal-week"')[0]
    assert "Données fournies par Garmin Forerunner 965" in week  # the week draws its laps: its header says it
    # the person who follows the plan sees the run (name, time, distance): attributed, never a health word
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db_session.flush()
    theirs = (await _as(client, coach).get(f"/coaching/athletes/{athlete.id}?jour={row.day}")).text
    assert "Données fournies par Garmin Forerunner 965" in theirs and DERIVED not in theirs


async def test_the_low_recovery_read_from_garmin_nights_says_so_for_the_athlete_only(client, people, db_session,
                                                                                   clock):
    athlete, coach = people.athlete, people.coach
    await _wednesday(client, db_session, athlete, clock)
    await _to_garmin(db_session, athlete)
    page = (await _as(client, athlete).get("/coaching")).text
    assert "récupération basse" in page and page.count(DERIVED) == 1
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db_session.flush()
    theirs = (await _as(client, coach).get(f"/coaching/athletes/{athlete.id}?d={clock.day}")).text
    assert DERIVED not in theirs and "récupération basse" not in theirs


# ── exports ─────────────────────────────────────────────────────────────────

async def test_the_data_export_puts_the_attribution_beside_each_garmin_row(db_session, test_user):
    import io
    import json
    import zipfile

    from app.services import data_export

    db_session.add_all([_garmin(test_user, 1), _act(test_user, 2, strava_activity_id=55)])
    db_session.add(HealthMetric(user_id=test_user.id, date=NOW.date(), metric="sleep", value=420, source="Garmin",
                                details={"via": VIA}))
    db_session.add(HealthMetric(user_id=test_user.id, date=NOW.date(), metric="hrv", value=60, source="Garmin"))
    await db_session.flush()
    blob = b"".join([chunk async for chunk in data_export.export_zip(db_session, test_user)])
    zf = zipfile.ZipFile(io.BytesIO(blob))
    acts = {a["name"]: a for a in json.loads(zf.read("activites.json"))}
    assert acts["Sortie 1"]["source_des_donnees"] == "Garmin Forerunner 965"
    assert "source_des_donnees" not in acts["Sortie 2"]
    health = {h["metric"]: h for h in json.loads(zf.read("sante_mesures.json"))}
    assert health["sleep"]["source_des_donnees"] == "Garmin" and "source_des_donnees" not in health["hrv"]
    assert "source_des_donnees" in zf.read("LISEZMOI.txt").decode()


async def test_without_garmin_data_the_export_says_nothing_of_it(db_session, test_user):
    import io
    import zipfile

    from app.services import data_export

    blob = b"".join([chunk async for chunk in data_export.export_zip(db_session, test_user)])
    assert "source_des_donnees" not in zipfile.ZipFile(io.BytesIO(blob)).read("LISEZMOI.txt").decode()


# ── the CGU ─────────────────────────────────────────────────────────────────

async def test_the_terms_protect_the_providers_and_say_how_to_report_an_abuse(client, monkeypatch):
    page = (await client.get("/cgu")).text
    for words in ("Version du 26 décembre 2026", "Les données de tes montres et services", "sans garantie de leur part",
                  "ne sont responsables d’aucun dommage lié à PaceForge", "qui peuvent s’en prévaloir",
                  "indirect, accessoire, spécial, punitif ou consécutif", "expresse ou implicite",
                  "ne sont pas un avis médical", "Leurs noms et leurs marques restent les leurs",
                  "ni qu’ils en sont partenaires", "Signaler un abus", "mailto:contact@paceforge.fr"):
        assert words in page, words
    assert "Garmin" not in page  # no public page names Garmin while its connection is closed
    monkeypatch.setattr(settings, "GARMIN_CONNECT_ENABLED", True)
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_ID", "garmin-client")
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_SECRET", "garmin-secret")
    page = (await client.get("/cgu")).text
    # 26 Dec 2026, owner: the terms name no brand; « les fournisseurs » are listed in the privacy policy, Garmin among them
    assert "Garmin" not in page and 'href="/privacy#fabricants">Mentions par fabricant</a>' in page
    assert "<strong>Garmin</strong> (Garmin Ltd." in (await client.get("/privacy")).text
    for word in ("partenaire officiel", "certifié", "compatible Garmin"):
        assert word not in page
