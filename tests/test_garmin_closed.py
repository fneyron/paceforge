"""The former Garmin link closed (owner, 4 Dec. 2026: « J'accepte garmin et ferme l'ancienne »; the Garmin Connect
Developer Program Agreement, art. 15.8, forbids asking for the athlete's Garmin credentials): no page asks for
them, no job calls Garmin through that link, its stored sessions are deleted, the athlete's history stays and
renders, and Garmin is offered only through its official connection."""
import importlib.util
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import create_engine, text

from app.config import settings
from app.crypto import encrypt_secret
from app.dependencies import get_current_user
from app.models import Activity, GarminConnection, HealthMetric, User
from app.services import garmin
from tests.test_mobile import login

ROOT = Path(__file__).resolve().parents[1]
NONCE = "d" * 64
# what the former login printed: none of it may come back on a page
LOGIN_MARKS = ("Mot de passe Garmin", "Email Garmin Connect", "/garmin/connect", "/garmin/mfa", "garmin-login",
               "mot de passe Garmin", "e-mail et ton mot de passe Garmin")


def _garmin_password_field(html: str) -> bool:
    return any(mark in html for mark in LOGIN_MARKS)


@pytest.fixture
async def former(db_session, test_user: User) -> User:
    """An athlete the former Garmin link served: what it brought (an activity, nights), its link row already gone."""
    today = date.today()
    for k in range(1, 4):
        d = today - timedelta(days=k)
        db_session.add(HealthMetric(user_id=test_user.id, date=d, metric="sleep", value=430, source="Garmin",
                                    details={"main_start": f"{d - timedelta(days=1)}T23:00", "main_end": f"{d}T06:10"},
                                    n_samples=1))
        db_session.add(HealthMetric(user_id=test_user.id, date=d, metric="hr_night", value=46, source="Garmin",
                                    details={"method": "points"}, n_samples=1))
    db_session.add(Activity(garmin_activity_id=555001, user_id=test_user.id, sport_type="TrailRun",
                            name="Sortie Garmin", start_date=datetime.now(timezone.utc) - timedelta(days=2),
                            distance=14000.0, moving_time=5400, elapsed_time=5600, total_elevation_gain=620.0,
                            raw_data={"source": "garmin"}))
    await db_session.flush()
    return test_user


@pytest.fixture
async def as_user(client: AsyncClient, test_user: User):
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user  # type: ignore[attr-defined]
    return client


@pytest.fixture
def garmin_on(monkeypatch):
    monkeypatch.setattr(settings, "GARMIN_CONNECT_ENABLED", True)
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_ID", "garmin-client")
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_SECRET", "garmin-secret")


# ── Réglages, the connection page, the public pages ─────────────────────────

async def test_a_former_garmin_athlete_sees_one_sentence_where_the_block_was(as_user, former):
    page = (await as_user.get("/settings")).text
    assert page.count(garmin.CLOSED) == 1
    assert garmin.CLOSED == ("L’ancienne connexion Garmin est fermée : tes données déjà reçues restent. "
                             "La connexion officielle la remplacera.")
    block = page.split('id="garmin"', 1)[1].split("</div>", 1)[0]
    assert "<button" not in block and "<form" not in block and "href" not in block  # no new button
    assert not _garmin_password_field(page) and "Synchroniser maintenant" not in page.split('id="donnees"')[0]
    assert "/settings/garmin/" not in page


async def test_an_athlete_garmin_never_served_is_offered_no_garmin(as_user, test_user):
    page = (await as_user.get("/settings")).text
    assert garmin.CLOSED not in page and 'id="garmin"' not in page and "Connecter Garmin" not in page
    assert 'id="official-garmin"' not in page  # the official block appears only once it is enabled
    assert not _garmin_password_field(page)
    for path in ("/sante", "/activities"):
        html = (await as_user.get(path)).text
        assert "Connecter Garmin" not in html and "settings#garmin" not in html, path
        assert not _garmin_password_field(html), path


async def test_the_official_block_replaces_the_sentence_once_enabled(as_user, former, garmin_on):
    page = (await as_user.get("/settings")).text
    assert garmin.CLOSED not in page and 'id="official-garmin"' in page and 'href="/connect/garmin"' in page
    assert not _garmin_password_field(page)


async def test_the_connection_page_shows_a_sentence_never_a_login(client, db_session, former):
    login(client, former)
    page = await client.get("/connections/garmin")
    assert page.status_code == 200 and garmin.CLOSED in page.text
    assert not _garmin_password_field(page.text) and 'type="password"' not in page.text
    assert 'href="paceforge://devices"' in page.text
    former.health_consent_at = None  # no password is typed any more: no consent asked before the sentence
    await db_session.flush()
    page = await client.get("/connections/garmin")
    assert page.status_code == 200 and garmin.CLOSED in page.text


@pytest.mark.parametrize("path", ["/", "/methode", "/privacy", "/cgu", "/mentions-legales", "/auth/login"])
async def test_public_pages_ask_for_no_garmin_password(client, path):
    response = await client.get(path)
    if response.status_code == 404:
        pytest.skip(f"{path}: no such page")
    assert response.status_code == 200, path
    assert not _garmin_password_field(response.text), path
    assert "partent une fois chez Garmin" not in response.text


async def test_privacy_keeps_what_it_says_of_garmin_data(client):
    html = (await client.get("/privacy")).text
    assert "Mise à jour le 26 décembre 2026" in html
    # 26 Dec 2026, owner: the general text names no brand; each one has its entry under « Mentions par fabricant »
    end = next(mark for mark in ('id="assistants"', 'id="ia"', 'id="destinataires"') if mark in html)
    general = html[html.index("<table"):html.index(end)]
    # the consent an athlete accepted is quoted word for word: its own text, not the page's
    general = re.sub(r"<blockquote.*?</blockquote>", "", general, flags=re.S)
    for brand in ("Strava", "COROS", "Garmin", "Wahoo", "Polar", "Oura", "WHOOP", "Withings"):
        assert brand not in general, brand
    assert "Données de santé (tes appareils reliés, ton téléphone, tes saisies)" in html
    garmin = html.index("<strong>Garmin</strong> (Garmin Ltd.")
    assert html.index('id="fabricants"') < garmin < html.index('id="droits"')
    # the official paragraph always shows since 4 Dec 2026: Garmin reads the policy before it issues the keys
    assert "si tu relies Garmin par sa connexion officielle" in html and "sans lui donner ton mot de passe" in html
    assert "ni vendues, ni partagées, et aucun apprentissage automatique ne les lit" in html and "Seul OVH" in html


async def test_privacy_says_who_receives_garmin_data_when_the_ai_may_read_it(client, monkeypatch):
    """PLAN_AI_GARMIN_DATA on and the AI adjustment existing (owner, 6 Dec 2026): « aucun apprentissage automatique ne
    les lit » and « Seul OVH… » would be false — never sold, never used to train a model, OVH and, for an athlete who
    turned the adjustment on, Anthropic; how to turn it off. Either one off: the paragraph as before."""
    from app.config import settings

    def paragraph(html):
        p = html[html.index("<strong>Garmin</strong> (Garmin Ltd."):]
        return p[:p.index("</li>")]

    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", True)  # the AI adjustment does not exist: as before
    assert "aucun apprentissage automatique ne les lit. Seul OVH" in paragraph((await client.get("/privacy")).text)
    monkeypatch.setattr(settings, "PLAN_AI_ENABLED", True)
    monkeypatch.setattr(settings, "PLAN_AI_MODEL", "model-under-test")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "key-under-test")
    text = paragraph((await client.get("/privacy")).text)
    assert "apprentissage automatique" not in text and "Seul OVH" not in text
    assert "jamais vendues et ne servent jamais à entraîner un modèle d’IA" in text
    assert "OVH, qui héberge PaceForge, les reçoit" in text and "envoyées à Anthropic pour cet ajustement" in text
    assert "Tu le désactives d’un geste dans Coaching" in text
    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", False)
    assert "aucun apprentissage automatique ne les lit. Seul OVH" in paragraph((await client.get("/privacy")).text)


# ── the old URLs and the syncs ───────────────────────────────────────────────

async def test_old_urls_go_to_reglages_and_read_nothing(as_user, former, db_session):
    form = {"email": "me@garmin.example", "password": "secret", "code": "123456"}
    for path in ("/garmin/connect", "/garmin/mfa", "/garmin/login", "/settings/garmin/disconnect"):
        for method in ("GET", "POST"):
            r = await as_user.request(method, path, data=form if method == "POST" else None)
            assert r.status_code == 303 and r.headers["location"] == "/settings#garmin", (method, path)
    for method in ("GET", "POST"):  # a page left open: its watch block reloads, then shows the sentence
        r = await as_user.request(method, "/settings/garmin/sync", headers={"HX-Request": "true"})
        assert r.status_code == 200 and r.headers["HX-Refresh"] == "true"


def test_no_route_takes_garmin_credentials_and_no_job_calls_the_former_link():
    from app.celery_app import celery_app
    from app.main import app

    for route in app.routes:
        path = getattr(route, "path", "")
        if path.startswith("/garmin") or path.startswith("/settings/garmin"):
            assert getattr(route, "endpoint").__name__ == "garmin_closed", path
    assert not [t for t in celery_app.tasks if "sync_garmin" in t]
    assert not [n for n, e in celery_app.conf.beat_schedule.items() if "garmin" in n or "garmin" in e["task"]]
    assert importlib.util.find_spec("app.tasks.garmin_sync") is None
    assert importlib.util.find_spec("app.routers.garmin_consent") is None
    for tpl in ("garmin_login.html", "garmin_settings.html", "garmin_sync_state.html"):
        assert not (ROOT / "app/templates/partials" / tpl).exists(), tpl
    source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").rglob("*.py"))
    assert "garminconnect" not in source and "GARMIN_SYNC" not in source


# ── the athlete's history ─────────────────────────────────────────────────────

async def test_a_former_garmin_athlete_history_still_renders_without_any_sync(as_user, former):
    sante = await as_user.get("/sante")
    assert sante.status_code == 200
    assert "Impossible d'afficher tes données" not in sante.text
    assert "pf-dials" in sante.text and "Bienvenue" not in sante.text
    assert "3 nuits enregistrées" in sante.text  # the nights Garmin brought
    assert "data-sync-issue" not in sante.text and 'hx-get="/sante/sync-status' not in sante.text  # never waits
    status = await as_user.get("/sante/sync-status", params={"watches": "COROS,Garmin"},
                               headers={"Accept": "application/json"})
    assert status.json() == {"pending": [], "errors": []}
    refresh = await as_user.post("/sante/sync", headers={"Accept": "application/json", "X-PaceForge-Refresh": "1"})
    assert refresh.json()["watches"] == [] and refresh.json()["errors"] == []
    activities = await as_user.get("/activities")
    assert activities.status_code == 200 and "Sortie Garmin" in activities.text
    coaching = await as_user.get("/coaching")
    assert coaching.status_code == 200 and "synchronisation" not in coaching.text.lower()


async def test_a_former_garmin_athlete_makes_and_reads_a_plan(client, db_session, former, monkeypatch):
    from tests.test_coaching import _plan

    monkeypatch.setattr(db_session, "commit", db_session.flush)
    plan = await _plan(client, db_session, former)
    assert plan.user_id == former.id
    page = await client.get("/coaching")
    assert page.status_code == 200 and "Créer mon plan" not in page.text


# ── the phone app ─────────────────────────────────────────────────────────────

async def test_the_apps_payload_closes_garmin_and_says_the_sentence_to_a_former_athlete(client, former):
    login(client, former)
    client.headers["Accept"] = "application/json"
    payload = (await client.get(f"/mobile/connections?nonce={NONCE}")).json()
    assert payload["closed"] == {"garmin": True} and "official" not in payload
    assert payload["providers"]["garmin"] == "disconnected"
    assert payload["details"]["garmin"] == {"last_sync": None, "notice": garmin.CLOSED}
    sync = (await client.post(f"/mobile/connections?nonce={NONCE}&provider=garmin&action=sync")).json()
    assert sync["result"] == "Garmin Connect n’est pas connecté."
    assert (await client.post(f"/mobile/connections?nonce={NONCE}&provider=garmin&action=link")).status_code == 400


async def test_the_apps_payload_for_a_newcomer_and_once_the_official_connection_is_open(client, test_user, monkeypatch):
    login(client, test_user)
    client.headers["Accept"] = "application/json"
    payload = (await client.get(f"/mobile/connections?nonce={NONCE}")).json()
    assert payload["closed"] == {"garmin": True} and payload["details"]["garmin"]["notice"] is None
    monkeypatch.setattr(settings, "GARMIN_CONNECT_ENABLED", True)
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_ID", "garmin-client")
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_SECRET", "garmin-secret")
    payload = (await client.get(f"/mobile/connections?nonce={NONCE}")).json()
    assert "closed" not in payload and payload["official"]["garmin"] is True


# ── the migration ─────────────────────────────────────────────────────────────

def _migration():
    path = ROOT / "alembic/versions/v7a8b9c0d1e2_close_legacy_garmin.py"
    spec = importlib.util.spec_from_file_location("close_legacy_garmin", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_deletes_every_stored_garmin_session_and_keeps_the_history():
    migration = _migration()
    assert migration.down_revision == "u6e7f8a9b0c1"
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE garmin_connections (id INTEGER PRIMARY KEY, user_id INTEGER, "
                          "di_client_id VARCHAR(255), access_token_encrypted BLOB, refresh_token_encrypted BLOB)"))
        conn.execute(text("CREATE TABLE activities (id INTEGER PRIMARY KEY, user_id INTEGER, garmin_activity_id BIGINT)"))
        conn.execute(text("CREATE TABLE health_metrics (id INTEGER PRIMARY KEY, user_id INTEGER, source VARCHAR(32))"))
        for uid in (1, 2, 3):
            conn.execute(text("INSERT INTO garmin_connections (user_id, di_client_id, access_token_encrypted, "
                              "refresh_token_encrypted) VALUES (:u, 'GARMIN', :a, :r)"),
                         {"u": uid, "a": encrypt_secret(f"access-{uid}"), "r": encrypt_secret(f"refresh-{uid}")})
            conn.execute(text("INSERT INTO activities (user_id, garmin_activity_id) VALUES (:u, :g)"),
                         {"u": uid, "g": 9000 + uid})
            conn.execute(text("INSERT INTO health_metrics (user_id, source) VALUES (:u, 'Garmin')"), {"u": uid})
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        assert conn.execute(text("SELECT count(*) FROM garmin_connections")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM activities WHERE garmin_activity_id IS NOT NULL")).scalar() == 3
        assert conn.execute(text("SELECT count(*) FROM health_metrics WHERE source = 'Garmin'")).scalar() == 3
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()  # irreversible: nothing comes back, nothing breaks
        assert conn.execute(text("SELECT count(*) FROM garmin_connections")).scalar() == 0
    engine.dispose()
    source = (ROOT / "alembic/versions/v7a8b9c0d1e2_close_legacy_garmin.py").read_text(encoding="utf-8")
    assert "Irreversible" in source


async def test_nothing_writes_a_former_garmin_session_any_more(db_session, test_user):
    """The table stays for the official connector's « one link per brand » (app.connectors.base.replace_legacy):
    a row left over is forgotten by it, and the closed sentence follows the data, not the row."""
    db_session.add(GarminConnection(user_id=test_user.id, di_client_id="GARMIN", access_token_encrypted=b"x"))
    await db_session.flush()
    assert await garmin.closed_notice(db_session, test_user.id) is None  # no data: nothing to say
    source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").rglob("*.py")
                       if p.name != "garmin.py" or p.parent.name != "models")
    assert not re.search(r"GarminConnection\((?!\))", source.replace("GarminConnection()", ""))
