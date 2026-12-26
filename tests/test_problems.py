"""What went wrong on a screen, told by itself (services/problems, routers/problems, docs/problemes.md)."""
import logging
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import error_alerts as ea
from app.config import settings
from app.dependencies import get_current_user, get_optional_user
from app.models.mobile import MobileDevice
from app.models.problem import AppProblem, ConnectAttempt
from app.routers.mobile import digest
from app.services import problems

ANDROID = ("Mozilla/5.0 (Linux; Android 15; Pixel 7 Build/AP4A; wv) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Version/4.0 Chrome/131.0 Mobile Safari/537.36")
SHEET = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148"


@pytest.fixture
def me(client, test_user):
    app = client._transport.app
    app.dependency_overrides[get_current_user] = lambda: test_user
    app.dependency_overrides[get_optional_user] = lambda: test_user
    return client


@pytest.fixture(autouse=True)
def started_long_ago(monkeypatch):
    monkeypatch.setattr(problems, "STARTED", datetime.now(timezone.utc) - timedelta(days=1))


async def _rows(db):
    return (await db.scalars(select(AppProblem).order_by(AppProblem.id)
                             .execution_options(populate_existing=True))).all()


def _alerts(caplog):
    return [r for r in caplog.records if r.name == "app.services.problems" and r.levelno == logging.ERROR]


def test_which_app_a_request_comes_from():
    assert problems.client_of(ANDROID) == {"source": "android", "version": "", "device": "Android 15 · Pixel 7"}
    assert problems.client_of(IPHONE + " PaceForge/1.1.0 (56)") == {
        "source": "iphone", "version": "1.1.0 (56)", "device": "iOS 18.5"}
    assert problems.client_of(IPHONE + " Version/18.5 Safari/604.1")["source"] == "site"
    assert problems.client_of(SHEET) == {"source": "site", "version": "", "device": "Android 10"}
    assert problems.client_of(None)["source"] == "site"


def test_nothing_of_health_nor_of_a_person_in_what_is_kept():
    said = problems.clean_message('Unexpected token, "{"hrv":54,"hr":48}" for me@x.fr at 72.4 kg https://x.fr/a?token=s')
    for secret in ("54", "48", "hrv", "72", "me@x.fr", "x.fr/a"):
        assert secret not in said
    assert problems.clean_message("PaceForge ne répond pas pour le moment (502).").endswith("(502).")
    assert problems.clean_message("FC de 142 bpm") == "FC de # bpm"
    assert problems.clean_screen("https://paceforge.fr/activity/1234?x=1#y") == "/activity/…"
    assert problems.clean_screen("/coaching/evenements/invitation/abcdefghijklmnopqrstuvwxyz0123") == (
        "/coaching/evenements/invitation/…")
    stack = problems.clean_stack("TypeError: hrv is 54\n    at draw (https://paceforge.fr/static/js/pf-viz.js?v=a1:10:5)\n"
                                 "    at anonymous (address at index.android.bundle:1:2345)\nweight 72 kg")
    assert stack == "draw js/pf-viz.js:10:5\nanonymous index.android.bundle:1:2345"


async def test_the_message_adrien_saw_is_kept_counted_and_mailed(me, db_session, test_user, caplog):
    body = {"kind": "ecran", "app": "android", "version": "1.1.0 (5)", "device": "Android 15", "brand": "strava",
            "screen": "Strava", "message": "La connexion au compte prend trop de temps. Vérifie le réseau ou connecte-toi, "
                                           "puis réessaie."}
    for _ in range(2):
        assert (await me.post("/api/problems", json=body)).status_code == 204
    (row,) = await _rows(db_session)
    assert (row.count, row.user_id, row.source, row.brand) == (2, test_user.id, "android", "strava")
    record = _alerts(caplog)[0]
    subject, html = ea.AlertHandler.body(record, 0)
    assert "Strava" in subject and "Android 1.1.0 (5)" in subject and "prend trop de temps" in html
    assert ea.AlertHandler.kind(record).startswith(ea.APP)


async def test_a_deploys_502_and_a_visitor_never_send_a_mail(client, me, db_session, caplog):
    await me.post("/api/problems", json={"kind": "reseau", "message": "Serveur injoignable (502)", "screen": "/sante"})
    client._transport.app.dependency_overrides[get_optional_user] = lambda: None
    await client.post("/api/problems", json={"kind": "script", "message": "boom"})
    assert [r.user_id is None for r in await _rows(db_session)] == [False, True]
    assert not _alerts(caplog)


async def test_a_report_is_never_an_error_for_the_page(me, db_session):
    for raw in (b"", b"{", b"[]", b'{"kind":"autre"}', b'{"kind":"ecran","message":5}'):
        assert (await me.post("/api/problems", content=raw)).status_code == 204
    assert (await me.post("/api/problems", content=b"x" * 9000)).status_code == 413
    assert await _rows(db_session) == []


async def test_the_apps_token_names_the_account(client, db_session, test_user):
    db_session.add(MobileDevice(user_id=test_user.id, platform="android", token_hash=digest("t" * 48),
                                expires_at=datetime.now(timezone.utc) + timedelta(days=9)))
    await db_session.flush()
    at = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    await client.post("/api/problems", json={"kind": "plantage", "app": "android", "message": "x", "at": at},
                      headers={"Authorization": "Bearer " + "t" * 48})
    (row,) = await _rows(db_session)
    assert row.user_id == test_user.id
    assert datetime.now(timezone.utc) - problems._aware(row.last_at) > timedelta(hours=4), "when it happened, not when sent"


async def test_a_connection_left_on_the_way_is_found_and_solved_by_the_next_one(db_session, test_user, caplog):
    uid = test_user.id
    await problems.began(db_session, uid, "garmin", problems.ASKED, ANDROID)
    await problems.began(db_session, uid, "garmin", problems.PROVIDER, SHEET)
    await problems.began(db_session, uid, "garmin", problems.TAPPED, ANDROID)  # the tap's report, late
    assert await problems.sweep(db_session) == 0, "still time to come back"
    row = await db_session.scalar(select(ConnectAttempt))
    row.updated_at = datetime.now(timezone.utc) - timedelta(minutes=20)
    await db_session.flush()
    assert await problems.sweep(db_session) == 1
    (kept,) = await _rows(db_session)
    assert (kept.kind, kept.step, kept.source) == ("inacheve", problems.PROVIDER, "android"), "the app that began it"
    assert "page de la marque ouverte" in _alerts(caplog)[0].getMessage()
    assert await db_session.scalar(select(ConnectAttempt)) is None
    await problems.finished(db_session, uid, "garmin", connected=True)
    await db_session.refresh(kept)
    assert kept.solved_at is not None


async def test_our_own_page_left_without_a_touch_is_not_a_failure(db_session, test_user, tracker):
    for brand, step in (("garmin", problems.CONFIRM), ("polar", problems.ASKED)):
        db_session.add(ConnectAttempt(user_id=test_user.id, brand=brand, step=step, source="android", version="1.1.0 (13)",
                                      device="", updated_at=datetime.now(timezone.utc) - timedelta(minutes=20)))
    await db_session.flush()
    assert await problems.sweep(db_session) == 1
    assert [r.brand for r in await _rows(db_session)] == ["polar"], "a sheet that never opened is still told"
    assert len(tracker) == 1
    assert await db_session.scalar(select(ConnectAttempt)) is None


async def test_held_on_our_own_page_is_told_by_an_app_that_says_its_sheet_closed(db_session, test_user, tracker):
    db_session.add(ConnectAttempt(user_id=test_user.id, brand="polar", step=problems.CONFIRM, source="android",
                                  version="1.1.0 (14)", device="", updated_at=datetime.now(timezone.utc) - timedelta(minutes=20)))
    await db_session.flush()
    assert await problems.sweep(db_session) == 1
    assert [r.brand for r in await _rows(db_session)] == ["polar"]


async def test_the_seconds_of_a_deploy_are_not_told_a_longer_outage_is(me, db_session, monkeypatch):
    started = datetime.now(timezone.utc) - timedelta(minutes=5)
    monkeypatch.setattr(problems, "STARTED", started)

    async def told(message, seconds):
        await me.post("/api/problems", json={"kind": "reseau", "app": "android", "message": message,
                                             "at": (started + timedelta(seconds=seconds)).isoformat()})
        return len(await _rows(db_session))
    down = "PaceForge ne répond pas pour le moment (502). Réessaie dans quelques instants."
    assert [await told(down, s) for s in (-3, 10)] == [0, 0]
    assert await told("Connexion interrompue", 0) == 1, "only the proxy's answers"
    assert await told(down, -120) == 2, "down for two minutes"
    assert (await _rows(db_session))[-1].count == 1 and await told(down, 200) == 2, "without a deploy"
    assert (await _rows(db_session))[-1].count == 2


async def test_a_brands_refusal_is_kept(me, db_session, test_user, monkeypatch):
    from app.services import coros

    async def discover(*a, **k):
        raise coros.CorosError("down")
    monkeypatch.setattr(coros, "discover", discover)
    assert (await me.get("/coros/connect", headers={"user-agent": ANDROID})).status_code == 303
    (row,) = await _rows(db_session)
    assert (row.kind, row.brand, row.source) == ("connexion", "coros", "android")
    await me.get("/coros/callback?state=x&code=y")
    assert len(await _rows(db_session)) == 2


async def test_the_error_page_is_on_the_list(client, db_session):
    app = client._transport.app

    @app.get("/casse/{n}")
    async def broken(n: int):
        raise RuntimeError("boum")
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as c:
        assert (await c.get("/casse/3")).status_code == 500
    (row,) = await _rows(db_session)
    assert row.kind == "serveur" and "(500)" in row.message and "3" not in row.screen


@pytest.fixture
def tracker(monkeypatch):
    """The real SDK with a transport that keeps what would leave for Bugsink."""
    import sentry_sdk
    from sentry_sdk.transport import Transport

    from app import sentry

    sent = []

    class Kept(Transport):
        def capture_envelope(self, envelope):
            sent.append(envelope.get_event())

    real = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **k: real(**k, transport=Kept))
    monkeypatch.setattr(settings, "SENTRY_DSN", "https://0123456789abcdef0123456789abcdef@127.0.0.1:1/1")
    monkeypatch.setattr(sentry, "_initialised", False)
    assert sentry.init_sentry() and sentry.on()
    yield sent
    sentry_sdk.get_client().close(timeout=0)
    sentry_sdk.get_global_scope().set_client(None)


async def test_a_problem_goes_to_the_tracker_grouped_and_without_the_person(me, test_user, tracker, caplog):
    at = datetime.now(timezone.utc) - timedelta(hours=5)
    body = {"kind": "plantage", "version": "1.1.0 (5)", "screen": "/sante", "at": at.isoformat(),
            "message": "hrv is 54 for me@x.fr", "stack": "draw@index.bundle:1:20\nopen@index.bundle:2:30"}
    await me.post("/api/problems", json={**body, "app": "android", "device": "Android 15"},
                  headers={"user-agent": "secret-agent"})
    await me.post("/api/problems", json={**body, "app": "iphone", "device": "iOS 18.5"})
    one, two = tracker
    assert one["fingerprint"] == two["fingerprint"], "one issue, whatever the phone"
    (error,) = one["exception"]["values"]
    assert (error["type"], error["value"]) == ("L’app s’est fermée toute seule", "hrv is # for [e-mail]")
    assert [f["function"] for f in error["stacktrace"]["frames"]] == ["open", "draw"], "the innermost last"
    assert one["tags"] == {"appareil": "Android", "version": "1.1.0 (5)", "système": "Android 15"}
    assert (one["user"], one["level"], one["transaction"]) == ({"id": str(test_user.id)}, "fatal", "/sante")
    assert str(one["timestamp"])[:13] == at.isoformat()[:13], "when it happened, not when sent"
    assert "secret-agent" not in str(one) and "request" not in one and not one.get("breadcrumbs", {}).get("values")
    assert not _alerts(caplog), "Bugsink mails, not the app"


async def test_the_tracker_hears_a_visitor_once_and_a_cut_network_as_one_issue(client, me, tracker):
    for screen in ("/sante", "/coaching"):
        await me.post("/api/problems", json={"kind": "reseau", "message": "Serveur injoignable (502)", "screen": screen})
    client._transport.app.dependency_overrides[get_optional_user] = lambda: None
    for _ in range(2):
        await client.post("/api/problems", json={"kind": "script", "message": "boom"})
    assert [e["fingerprint"] for e in tracker] == [["reseau"], ["reseau"], ["visiteur", "script"]]
    assert "user" not in tracker[2]


async def test_no_page_shows_the_problems(me, db_session, test_user):
    await problems.record(db_session, user_id=test_user.id, kind="ecran", message="x")
    assert (await me.get("/settings/problemes")).status_code == 404
    assert "Problèmes" not in (await me.get("/settings")).text


def test_the_apps_budget_never_uses_up_the_servers():
    h = ea.AlertHandler(send=lambda *a: None, clock=lambda: 0.0)
    assert sum(h.due(f"{ea.APP}{i}") is not None for i in range(40)) == ea.MAX_APP_PER_DAY
    assert h.due("app.tasks.coros_sync|ValueError") is not None


async def test_every_page_loads_the_reporter_first(me):
    html = (await me.get("/settings")).text
    assert html.index("/static/js/problems.js") < html.index("<script>")
    assert "/static/js/problems.js" in (await me.get("/mobile/privacy")).text
