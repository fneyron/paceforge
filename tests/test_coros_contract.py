"""The COROS contract (« COROS API and Data Sharing Agreement », accepted 1 Dec 2026; services/coros_data.py), on both
COROS paths (the MCP link and the official connection): disconnecting deletes the COROS data (art. 9.5), the hourly
sweep catches what a request left, a row another source owns keeps only that source's values, the plan stays
consistent, COROS's deauthorization push lets the link go; « Données fournies par COROS » where its data shows (art.
14.5, the watch only when the data names it), the fitness-only sentence once per screen (art. 7.5), the notice before
access (art. 9.1), the support page, and nothing COROS-derived for the person who follows a plan."""
import json
from datetime import date, datetime, time, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.config import settings
from app.connectors import coros_partner
from app.crypto import encrypt_secret
from app.dependencies import get_current_user
from app.models import Activity, CorosConnection, HealthMetric, OfficialConnection, User
from app.models.coaching import CoachingLink, CoachingSession
from app.models.route import Route
from app.services import coros_data
from tests.test_coaching import HTMX, _as, _plan, _rows, beta, people  # noqa: F401
from tests.test_coaching_form import _nights, _wednesday
from tests.test_coaching_goal import clock  # noqa: F401

LINE = "Données fournies par COROS"
FITNESS = "Pour la forme et la performance uniquement : ce n’est pas un avis médical."
OPEN_ID = "coros-open-1"
NOW = datetime.now(timezone.utc)


@pytest.fixture
def no_commit(db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)


@pytest.fixture
async def as_user(client: AsyncClient, test_user: User, no_commit):
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user  # type: ignore[attr-defined]
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        yield c


@pytest.fixture
def coros_on(monkeypatch):
    monkeypatch.setattr(settings, "COROS_PARTNER_ENABLED", True)
    monkeypatch.setattr(settings, "COROS_PARTNER_CLIENT_ID", "coros-client")
    monkeypatch.setattr(settings, "COROS_PARTNER_CLIENT_SECRET", "coros-secret")


async def _mcp(db, user, **extra) -> CorosConnection:
    """The MCP link, without a revocation endpoint (no call out on disconnect)."""
    conn = CorosConnection(user_id=user.id, issuer="https://mcp.coros.com", client_id="cid",
                           access_token_encrypted=encrypt_secret("at"), refresh_token_encrypted=encrypt_secret("rt"),
                           expires_at=NOW + timedelta(days=20), resource_url="https://mcp.coros.com/mcp",
                           token_endpoint="https://mcp.coros.com/token", revocation_endpoint=None, **extra)
    db.add(conn)
    await db.flush()
    return conn


async def _official(db, user, status="reauth", **extra) -> OfficialConnection:
    """The official link; « reauth » by default: disconnecting it then calls nothing out."""
    conn = OfficialConnection(user_id=user.id, provider="coros", provider_user_id=OPEN_ID, status=status,
                              access_token_encrypted=encrypt_secret("at"), refresh_token_encrypted=encrypt_secret("rt"),
                              expires_at=NOW + timedelta(days=20), **extra)
    db.add(conn)
    await db.flush()
    return conn


def _act(user, n: int, *, day: date | None = None, **cols) -> Activity:
    day = day or (NOW - timedelta(days=n)).date()
    base = dict(user_id=user.id, sport_type="Run", name=f"Sortie {n}", start_date=datetime.combine(day, time(7),
                timezone.utc), distance=10000.0, moving_time=3600, elapsed_time=3700, total_elevation_gain=100.0,
                average_heartrate=150.0, raw_data={})
    return Activity(**{**base, **cols})


async def _world(db, user, k: int = 0) -> dict:
    """COROS's nights and sessions as each path stores them, beside other sources' data."""
    for i in range(3):
        day = (NOW - timedelta(days=i)).date()
        db.add(HealthMetric(user_id=user.id, date=day, metric="sleep", value=420, source="COROS"))
        db.add(HealthMetric(user_id=user.id, date=day, metric="steps", value=9000, source="COROS",
                            details={"via": "coros_partner_api"}))
        db.add(HealthMetric(user_id=user.id, date=day, metric="sleep", value=400, source="Apple Santé"))
    rows = {
        # only COROS has it (the MCP link's own row, its detail and laps)
        "coros_only": _act(user, 1, coros_activity_id=9001 + k, raw_data={"source": "coros", "detail": {"dplus": 100},
                           "lap_data": {"hr_max": 170}}, laps=[{"moving_time": 600, "average_heartrate": 150.0}]),
        # Strava's row of an outing COROS also sent: Strava had no heart rate, COROS filled it in, with its laps
        "strava": _act(user, 2, strava_activity_id=777 + k, coros_activity_id=9002 + k, average_heartrate=151.0,
                       max_heartrate=178.0, laps=[{"moving_time": 600, "average_heartrate": 150.0}],
                       computed_metrics={"x": 1},
                       raw_data={"id": 777, "distance": 10050.0, "moving_time": 3590, "elapsed_time": 3700,
                                 "total_elevation_gain": 95.0, "average_speed": 2.8, "resource_state": 2}),
        # Garmin's row that COROS only linked its id to
        "garmin_owned": _act(user, 3, garmin_activity_id=555 + k, coros_activity_id=9003 + k, raw_data={"source": "garmin"}),
        # COROS's row that Garmin only linked to: its values are COROS's
        "coros_owned": _act(user, 4, garmin_activity_id=556 + k, coros_activity_id=9004 + k, raw_data={"source": "coros"}),
        # nothing to do with COROS
        "strava_only": _act(user, 5, strava_activity_id=778 + k, raw_data={"id": 778}),
    }
    db.add_all(rows.values())
    await db.flush()
    return rows


async def _count(db, model, *where) -> int:
    return (await db.execute(select(func.count()).select_from(model).where(*where))).scalar()


async def _assert_erased(db, user, rows: dict) -> None:
    assert await _count(db, HealthMetric, HealthMetric.user_id == user.id, HealthMetric.source == "COROS") == 0
    assert await _count(db, HealthMetric, HealthMetric.user_id == user.id, HealthMetric.source == "Apple Santé") == 3
    left = {a.id: a for a in (await db.execute(select(Activity).where(Activity.user_id == user.id)
                                               .execution_options(populate_existing=True))).scalars()}
    assert rows["coros_only"].id not in left and rows["coros_owned"].id not in left
    strava, garmin = left[rows["strava"].id], left[rows["garmin_owned"].id]
    assert strava.coros_activity_id is None and strava.strava_activity_id == 777
    assert strava.average_heartrate is None and strava.max_heartrate is None  # COROS's fill-in gone
    assert (strava.distance, strava.moving_time, strava.total_elevation_gain) == (10050.0, 3590, 95.0)  # Strava's own
    assert strava.laps is None and strava.computed_metrics is None
    assert garmin.coros_activity_id is None and garmin.garmin_activity_id == 555
    assert rows["strava_only"].id in left
    assert await _count(db, Activity, Activity.user_id == user.id, Activity.coros_activity_id.is_not(None)) == 0


# ── deletion on disconnect, both paths ──────────────────────────────────────

async def test_disconnecting_the_mcp_link_deletes_the_coros_data_in_the_request(as_user, db_session, test_user):
    await _mcp(db_session, test_user)
    rows = await _world(db_session, test_user)
    r = await as_user.post("/settings/coros/disconnect")
    assert r.status_code == 303 and r.headers["location"] == "/settings#coros"
    assert await _count(db_session, CorosConnection) == 0
    await _assert_erased(db_session, test_user, rows)
    assert "COROS déconnecté. Tes données COROS sont supprimées de PaceForge." in (await as_user.get("/settings")).text


async def test_disconnecting_the_official_link_deletes_the_coros_data(as_user, db_session, test_user, coros_on):
    await _official(db_session, test_user)
    rows = await _world(db_session, test_user)
    r = await as_user.post("/connect/coros/disconnect")
    assert r.status_code == 303
    assert await _count(db_session, OfficialConnection) == 0
    await _assert_erased(db_session, test_user, rows)


async def test_the_apps_disconnect_deletes_too_and_its_card_says_so_first(as_user, db_session, test_user):
    from app.routers import mobile

    await _mcp(db_session, test_user, last_sync_at=NOW)
    rows = await _world(db_session, test_user)
    status = await mobile._connections(db_session, test_user, "0" * 64)
    assert status["details"]["coros"]["notice"] == "Déconnecter supprime tes données COROS de PaceForge."
    r = await as_user.post(f"/mobile/connections?nonce={'a' * 64}&provider=coros&action=disconnect")
    assert r.status_code == 200 and r.json()["result"] == "COROS déconnecté. Tes données COROS sont supprimées de PaceForge."
    await _assert_erased(db_session, test_user, rows)


async def test_withdrawing_the_health_consent_deletes_coros_activities_too(as_user, db_session, test_user):
    await _mcp(db_session, test_user)
    rows = await _world(db_session, test_user)
    assert (await as_user.post("/settings/health-consent/withdraw")).status_code == 303
    left = set((await db_session.execute(select(Activity.id).where(Activity.user_id == test_user.id))).scalars())
    assert rows["coros_only"].id not in left and rows["strava_only"].id in left
    assert await _count(db_session, Activity, Activity.coros_activity_id.is_not(None)) == 0


async def test_other_services_keep_what_they_sent(as_user, db_session, test_user):
    """Strava, Garmin, Wahoo and Polar keep their behaviour: only COROS's data goes."""
    test_user.strava_athlete_id = None
    rows = await _world(db_session, test_user)
    r = await as_user.post("/settings/strava/disconnect")
    assert r.status_code == 303
    assert await _count(db_session, Activity, Activity.user_id == test_user.id) == len(rows)


async def test_nothing_goes_while_a_coros_link_remains(db_session, test_user):
    await _official(db_session, test_user, status="active")
    rows = await _world(db_session, test_user)
    assert await coros_data.erase(db_session, test_user.id) is None
    assert await _count(db_session, Activity, Activity.user_id == test_user.id) == len(rows)
    assert await _count(db_session, HealthMetric, HealthMetric.source == "COROS") == 6


async def test_replacing_the_mcp_link_by_the_official_one_keeps_the_data(db_session, test_user):
    from app.connectors import base

    await _mcp(db_session, test_user)
    await _official(db_session, test_user, status="active")
    rows = await _world(db_session, test_user)
    assert await base.replace_legacy(db_session, test_user.id, "coros")
    assert await _count(db_session, CorosConnection) == 0
    assert await _count(db_session, Activity, Activity.user_id == test_user.id) == len(rows)


# ── the plan stays consistent ───────────────────────────────────────────────

async def test_a_session_done_with_a_deleted_run_is_undone_and_the_plan_still_reads(client, people, db_session, clock):
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    rows = await _rows(db_session, athlete)
    first, second = rows[0], rows[1]
    run = _act(athlete, 0, day=first.day, coros_activity_id=9100, raw_data={"source": "coros"},
               moving_time=first.minutes * 60)
    kept = _act(athlete, 0, day=second.day, coros_activity_id=9101, raw_data={"source": "coros"})
    db_session.add_all([run, kept])
    await db_session.flush()
    first.status, first.activity_id, first.done_minutes = "done", run.id, first.minutes
    second.status, second.activity_id, second.done_minutes, second.manual = "done", kept.id, 50, True
    route = Route(user_id=athlete.id, name="Course", total_distance_km=10.0, result_activity_id=run.id, result_json={"activity_id": run.id})
    db_session.add(route)
    await db_session.flush()
    await coros_data.erase(db_session, athlete.id)
    for row in (first, second, route):
        await db_session.refresh(row)
    assert (first.status, first.activity_id, first.done_minutes) == ("planned", None, None)
    assert (second.status, second.activity_id, second.manual) == ("done", None, True)  # ticked by hand: stays
    assert route.result_activity_id is None and route.result_json is None
    clock.day = first.day + timedelta(days=1)
    page = await _as(client, athlete).get("/coaching")
    assert page.status_code == 200
    rows = {r.id: r for r in await _rows(db_session, athlete)}
    assert rows[first.id].status == "missed" and rows[first.id].activity_id is None  # never counted as done


async def test_the_form_s_low_mornings_go_with_the_coros_nights_the_option_stays(client, people, db_session, clock):
    athlete = people.athlete
    plan = await _wednesday(client, db_session, athlete, clock)
    assert plan.form_on_at is not None and plan.form_state
    await coros_data.erase(db_session, athlete.id)
    await db_session.refresh(plan)
    assert plan.form_on_at is not None and plan.form_state is None
    assert all(r.form is None for r in await _rows(db_session, athlete))


# ── the hourly sweep ────────────────────────────────────────────────────────

async def test_the_sweep_deletes_coros_data_left_without_a_link_and_spares_linked_athletes(db_session, test_user,
                                                                                         no_commit):
    other = User(email="linked@example.com", email_verified=True)
    db_session.add(other)
    await db_session.flush()
    await _mcp(db_session, other)
    rows = await _world(db_session, test_user)  # no link: a sync that finished after the disconnect
    theirs = await _world(db_session, other, 100)
    out = await coros_data.sweep(db_session)
    assert out == {"erased": 1, "released": 0}
    await _assert_erased(db_session, test_user, rows)
    assert await _count(db_session, Activity, Activity.user_id == other.id) == len(theirs)
    assert await _count(db_session, HealthMetric, HealthMetric.user_id == other.id, HealthMetric.source == "COROS") == 6


async def test_the_sweep_lets_a_link_to_reconnect_go_after_60_days(db_session, test_user, no_commit):
    await _mcp(db_session, test_user, needs_reauth=True, last_sync_at=NOW - timedelta(days=61))
    rows = await _world(db_session, test_user)
    assert (await coros_data.sweep(db_session))["released"] == 1
    assert await _count(db_session, CorosConnection) == 0
    await _assert_erased(db_session, test_user, rows)


async def test_the_sweep_keeps_a_recent_link_to_reconnect(db_session, test_user, no_commit):
    await _mcp(db_session, test_user, needs_reauth=True, last_sync_at=NOW - timedelta(days=10))
    await _official(db_session, test_user, last_sync_at=NOW - timedelta(days=10))
    rows = await _world(db_session, test_user)
    assert await coros_data.sweep(db_session) == {"erased": 0, "released": 0}
    assert await _count(db_session, Activity, Activity.user_id == test_user.id) == len(rows)


def test_the_sweep_runs_every_hour():
    from app.celery_app import celery_app
    from app.tasks import coros_sync

    entry = celery_app.conf.beat_schedule["coros-retention"]
    assert entry["task"] == coros_sync.coros_retention.name == "paceforge.coros_retention"
    assert str(entry["schedule"]._orig_minute) == "52" and entry["schedule"]._orig_hour == "*"


# ── COROS's deauthorization push (official path) ────────────────────────────

HEADERS = {"client": "coros-client", "secret": "coros-secret"}


async def test_a_deauthorization_push_lets_the_link_and_its_data_go(as_user, db_session, test_user, coros_on):
    await _official(db_session, test_user, status="active")
    rows = await _world(db_session, test_user)
    body = json.dumps({"openId": OPEN_ID, "type": "deauthorize"}).encode()
    assert (await as_user.post("/webhook/coros", content=body)).status_code == 401  # still authenticated
    r = await as_user.post("/webhook/coros", content=body, headers=HEADERS)
    assert r.status_code == 200 and r.json()["result"] == "0000"
    assert await _count(db_session, OfficialConnection) == 0
    await _assert_erased(db_session, test_user, rows)


async def test_a_deauthorization_of_an_unknown_athlete_changes_nothing(as_user, db_session, test_user, coros_on):
    await _official(db_session, test_user, status="active")
    rows = await _world(db_session, test_user)
    body = json.dumps([{"openId": "stranger", "event": "unbind"}]).encode()
    assert (await as_user.post("/webhook/coros", content=body, headers=HEADERS)).status_code == 200
    assert await _count(db_session, OfficialConnection) == 1
    assert await _count(db_session, Activity, Activity.user_id == test_user.id) == len(rows)


def test_only_a_deauthorization_notice_reads_as_one():
    assert coros_partner.parse_deauth({"openId": "a", "status": "REVOKED"}) == {"a"}
    assert coros_partner.parse_deauth([{"openId": "a", "type": "deauthorize"}, {"openId": "b", "action": "x"}]) == {"a"}
    assert coros_partner.parse_deauth({"sportDataList": [{"openId": "a", "labelId": 1}]}) == set()
    assert coros_partner.parse_deauth({"openId": "a", "labelId": 1, "status": "deleted"}) == set()  # a workout
    assert coros_partner.parse_deauth(None) == set() and coros_partner.parse_deauth([1]) == set()


# ── attribution and the fitness-only sentence ───────────────────────────────

def test_the_watch_is_named_only_when_the_data_names_it():
    assert coros_data.device_model({"source": "coros", "deviceName": " COROS  PACE 3 "}) == "COROS PACE 3"
    assert coros_data.device_model({"source": "coros", "productName": "VERTIX 2S"}) == "VERTIX 2S"
    assert coros_data.device_model({"device_name": "COROS APEX 2 Pro"}) == "COROS APEX 2 Pro"  # Strava's detail
    assert coros_data.device_model({"device_name": "Garmin Forerunner 965"}) is None  # never another brand's
    assert coros_data.device_model({"source": "coros"}) is None and coros_data.device_model(None) is None


async def test_a_coros_activity_says_where_it_comes_from(as_user, db_session, test_user):
    plain = _act(test_user, 1, coros_activity_id=9200, raw_data={"source": "coros"})
    named = _act(test_user, 2, coros_activity_id=9201, raw_data={"source": "coros", "deviceName": "COROS PACE 3"})
    strava = _act(test_user, 3, strava_activity_id=900, raw_data={"device_name": "COROS PACE 3"})
    db_session.add_all([plain, named, strava])
    await db_session.flush()
    page = (await as_user.get(f"/activity/{plain.id}")).text
    assert page.count(LINE) == 1 and f"{LINE} ·" not in page
    assert f"{LINE} · COROS PACE 3" in (await as_user.get(f"/activity/{named.id}")).text
    assert LINE not in (await as_user.get(f"/activity/{strava.id}")).text  # no COROS id: no COROS line


async def test_the_activities_list_says_it_once_when_a_session_came_from_coros(as_user, db_session, test_user):
    db_session.add(_act(test_user, 1, strava_activity_id=901, raw_data={}))
    await db_session.flush()
    assert LINE not in (await as_user.get("/activities")).text
    db_session.add(_act(test_user, 2, coros_activity_id=9300, raw_data={"source": "coros"}))
    await db_session.flush()
    page = (await as_user.get("/activities")).text
    assert page.count(LINE) == 1 and page.count(FITNESS) <= 1


async def test_sante_says_coros_and_fitness_only_once_and_nothing_without_coros(as_user, db_session, test_user):
    today = NOW.date()
    await _nights(db_session, test_user, today, days=30)
    page = (await as_user.get("/sante")).text
    assert page.count(LINE) >= 1 and page.count(FITNESS) == 1
    await db_session.execute(HealthMetric.__table__.update().where(HealthMetric.user_id == test_user.id)
                             .values(source="Garmin"))
    # the rows' updated_at moved within the test's second (SQLite) or transaction (PostgreSQL's now()): the kept
    # page (routers.sante.cached_health_page) cannot tell (a real sync always moves them): computed again
    from app.routers import sante
    sante.forget_pages()
    page = (await as_user.get("/sante")).text
    assert LINE not in page and FITNESS not in page


async def test_coaching_says_where_the_low_recovery_was_read_never_to_the_follower(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    await _wednesday(client, db_session, athlete, clock)
    page = (await _as(client, athlete).get("/coaching")).text
    assert "récupération basse" in page
    assert page.count(LINE) == 1 and page.count(FITNESS) == 1
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db_session.flush()
    theirs = (await _as(client, coach).get(f"/coaching/athletes/{athlete.id}?d={clock.day}")).text
    assert LINE not in theirs and FITNESS not in theirs and "récupération basse" not in theirs


async def test_a_run_from_coros_on_the_plan_is_attributed_for_the_athlete_only(client, people, db_session, clock):
    athlete, coach = people.athlete, people.coach
    await _plan(client, db_session, athlete)
    row = (await _rows(db_session, athlete))[0]
    clock.day = row.day
    db_session.add(_act(athlete, 0, day=row.day, coros_activity_id=9400, raw_data={"source": "coros"},
                        moving_time=row.minutes * 60))
    await db_session.flush()
    page = (await _as(client, athlete).get(f"/coaching?d={row.day}")).text
    linked = (await db_session.execute(select(CoachingSession.activity_id).where(CoachingSession.id == row.id))).scalar()
    assert linked is not None and LINE in page
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db_session.flush()
    theirs = (await _as(client, coach).get(f"/coaching/athletes/{athlete.id}?d={row.day}")).text
    assert LINE not in theirs and FITNESS not in theirs


# ── the notice before access, the support page ──────────────────────────────

NOTICE = ("Ce que PaceForge lit chez COROS", "ni vente, ni apprentissage automatique", "gardé tant que COROS est connecté",
          "8 semaines au plus", "Déconnecter COROS dans Réglages supprime ces données",
          "sans lui donner ton mot de passe")


async def test_the_connect_screens_say_what_is_read_kept_and_how_to_delete(as_user, db_session, test_user, coros_on):
    from app.dependencies import get_optional_user

    as_user._transport.app.dependency_overrides[get_optional_user] = lambda: test_user  # type: ignore[attr-defined]
    settings_page = (await as_user.get("/settings")).text
    connection = (await as_user.get("/connections/coros")).text
    for page in (settings_page, connection):
        for words in NOTICE:
            assert words in page, words
    assert "ton sommeil et ses phases" in settings_page
    # the official block (active here): activities and steps only, as it reads them
    official = settings_page.split('id="official-coros"')[1].split("data-coros-notice")[1].split("</div>")[0]
    assert "tes activités (durée, distance, D+, fréquence cardiaque, tours) et tes pas du jour" in official
    assert "sommeil" not in official


async def test_the_apps_sign_in_sheet_shows_the_notice(as_user, db_session, test_user):
    r = await as_user.get("/mobile/oauth/coros/confirm")
    assert r.status_code == 200
    for words in NOTICE:
        assert words in r.text, words


async def test_the_disconnect_control_says_it_deletes_before_the_action(as_user, db_session, test_user, coros_on):
    await _mcp(db_session, test_user)
    page = (await as_user.get("/settings")).text
    block = page.split('id="coros"')[1].split('id="official-coros"')[0]
    sentence = "Déconnecter supprime tes données COROS de PaceForge."
    assert block.index(sentence) < block.index('action="/settings/coros/disconnect"')
    assert "Tes données COROS seront supprimées de PaceForge." in block and "données déjà reçues restent" not in block
    await db_session.execute(CorosConnection.__table__.delete())
    await _official(db_session, test_user, status="active")
    page = (await as_user.get("/settings")).text
    official = page.split('id="official-coros"')[1]
    assert official.index(sentence) < official.index('action="/connect/coros/disconnect"')


async def test_the_support_page_is_public_listed_and_says_only_what_works(client):
    r = await client.get("/aide/coros")
    assert r.status_code == 200
    page = r.text
    for words in ("Connecter ta montre", "Ce qui est lu", "Déconnecter et effacer", "contact@paceforge.fr", FITNESS,
                  'href="/settings#coros"'):
        assert words in page, words
    assert "connexion officielle" not in page
    assert '<a href="/aide/coros">Aide COROS</a>' in (await client.get("/privacy")).text
    assert "/aide/coros</loc>" in (await client.get("/sitemap.xml")).text


async def test_the_privacy_page_says_coros_data_go_when_coros_is_disconnected(client):
    page = (await client.get("/privacy")).text
    assert "Déconnecter COROS les supprime aussitôt" in page
    assert "Activités importées de tes montres et applications reliées" in page and 'id="fabricants"' in page and "pour la forme et la performance uniquement" in page
