"""The official Withings connector (app.connectors.withings; docs/official-connectors.md › « Withings »): off, nothing
shows, runs or calls out; on, the OAuth flow (the consent to health data first, Withings' wrapped token answers, its
refusals), the tokens refreshed with rotation, a night's rows exactly as stored (stages, the HRV and its statistic,
the night's heart rate, the respiration, the naps), the weigh-ins, the notifications (subscribed after connecting,
the callback's token, Withings' HEAD check, an unlink), the worker, disconnecting (notifications revoked, the data
kept), Réglages' row, the privacy page, Santé's source choice.

The payloads follow Withings' published OpenAPI specification (developer.withings.com/openapi.yaml, read 20 Dec 2026)
with invented values: replace them with a real night of the owner's device once linked."""
import math
import statistics
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app import connectors
from app.config import settings
from app.connectors import base, withings
from app.crypto import decrypt_secret, encrypt_secret
from app.dependencies import get_current_user
from app.middleware.body_limit import DEFAULT_LIMIT, body_limit
from app.models import OfficialConnection, User
from app.models.health import HealthMetric, HealthSample
from app.services import health_consent
from app.services.health import HRV_METHOD

API = "https://wbsapi.withings.net"
USER = "4242"
TOKEN = "withings-hook-secret"
ZONE = ZoneInfo("Europe/Paris")
D = datetime.now(timezone.utc).date() - timedelta(days=2)  # the night's wake-up day, inside every read
B = D - timedelta(days=1)


def _ts(day: date, hour: int, minute: int = 0) -> int:
    return int(datetime(day.year, day.month, day.day, hour, minute, tzinfo=ZONE).timestamp())


T0, T1 = _ts(B, 23), _ts(D, 6, 30)
# the night's states (0 awake, 1 light, 2 deep, 3 REM), minutes: 10 awake, 60 light, 90 deep, 120 light, 120 REM,
# 50 awake
STATES = [(0, 10), (1, 60), (2, 90), (1, 120), (3, 120), (0, 50)]
STEP = 300  # a sample every 5 minutes
N = (T1 - T0) // STEP
AWAKE = {i for i in range(N) if i * 5 < 10 or i * 5 >= 400}
RMSSD = {T0 + i * STEP: (200 if i in AWAKE else 40 + i % 7) for i in range(N) if i != 40}
HR = {T0 + i * STEP: (70 if i in AWAKE else 52 + i % 5) for i in range(N)}


def series() -> list[dict]:
    out, t = [], T0
    for state, minutes in STATES:
        end = t + minutes * 60
        out.append({"startdate": t, "enddate": end, "state": state, "model": "ScanWatch 2", "model_id": 94,
                    "hr": {str(k): v for k, v in HR.items() if t <= k < end},
                    "rmssd": {str(k): v for k, v in RMSSD.items() if t <= k < end}})
        t = end
    return out


def summary(**over) -> dict:
    s = {"id": 9001, "timezone": "Europe/Paris", "model": 16, "model_id": 94, "startdate": T0, "enddate": T1,
         "date": D.isoformat(), "created": T1, "modified": T1, "completed": True,
         "data": {"total_sleep_time": 23400, "total_timeinbed": 27000, "lightsleepduration": 10800,
                  "deepsleepduration": 5400, "remsleepduration": 7200, "wakeupduration": 3600,
                  "rr_average": 14, "hr_average": 55, "sleep_score": 81}}
    return {**s, **over}


def nap() -> dict:
    return summary(id=9002, startdate=_ts(D, 13), enddate=_ts(D, 13, 30),
                   data={"total_sleep_time": 1500, "total_timeinbed": 1800})


def weigh(day: date, hour: int, kg: float, fat: float | None = None, category: int = 1) -> dict:
    measures = [{"value": round(kg * 100), "type": 1, "unit": -2}]
    if fat is not None:
        measures.append({"value": round(fat * 1000), "type": 6, "unit": -3})
    return {"grpid": hour, "attrib": 0, "date": _ts(day, hour), "created": _ts(day, hour), "category": category,
            "deviceid": "abc", "measures": measures}


def ok(body) -> httpx.Response:
    return httpx.Response(200, json={"status": 0, "body": body})


class Fake:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.token_calls: list[dict] = []
        self.n = 1
        self.token_status = 0
        self.refresh_status = 0
        self.summaries = [summary(), nap()]
        self.weighs = [weigh(D, 7, 72.4, 15.2), weigh(D, 20, 73.1), weigh(B, 7, 72.9, category=2)]
        self.profiles: list[dict] = []
        self.revoked: list[int] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?")[0]
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append((url, form))
        assert request.method == "POST" and request.headers.get("user-agent", "").startswith("PaceForge")
        if url == f"{API}/v2/oauth2":
            assert form["action"] == "requesttoken"
            assert form["client_id"] == "w-client" and form["client_secret"] == "w-secret"
            self.token_calls.append(form)
            status = self.token_status if form["grant_type"] == "authorization_code" else self.refresh_status
            if status:
                return httpx.Response(200, json={"status": status, "error": "Invalid Params"})
            self.n += 1
            return ok({"userid": int(USER), "access_token": f"at-{self.n}", "refresh_token": f"rt-{self.n}",
                       "scope": withings.SCOPES, "expires_in": 10800, "token_type": "Bearer"})
        assert request.headers.get("authorization", "").startswith("Bearer at-")
        if url == f"{API}/v2/sleep" and form["action"] == "getsummary":
            assert form["startdateymd"] and form["enddateymd"] and "rr_average" in form["data_fields"]
            if form.get("offset") == "1":
                return ok({"series": self.summaries[1:], "more": False, "offset": 0})
            return ok({"series": self.summaries[:1], "more": True, "offset": 1})
        if url == f"{API}/v2/sleep" and form["action"] == "get":
            assert form["data_fields"] == "hr,rmssd" and int(form["enddate"]) - int(form["startdate"]) <= 86400
            return ok({"series": series() if int(form["startdate"]) == T0 else [], "model": 16})
        if url == f"{API}/measure" and form["action"] == "getmeas":
            assert form["meastypes"] == "1,6" and form["category"] == "1"
            return ok({"updatetime": T1, "timezone": "Europe/Paris", "measuregrps": self.weighs, "more": 0})
        if url == f"{API}/notify":
            if form["action"] == "list":
                return ok({"profiles": self.profiles})
            if form["action"] == "subscribe":
                self.profiles.append({"appli": int(form["appli"]), "callbackurl": form["callbackurl"]})
                return ok({})
            if form["action"] == "revoke":
                self.revoked.append(int(form["appli"]))
                return ok({})
        return httpx.Response(404)


@pytest.fixture
def fake(monkeypatch) -> Fake:
    f = Fake()
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(f.handler))
    return f


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "WITHINGS_ENABLED", True)
    monkeypatch.setattr(settings, "WITHINGS_CLIENT_ID", "w-client")
    monkeypatch.setattr(settings, "WITHINGS_CLIENT_SECRET", "w-secret")
    monkeypatch.setattr(settings, "WITHINGS_WEBHOOK_TOKEN", TOKEN)
    monkeypatch.setattr(settings, "BASE_URL", "https://paceforge.fr")


@pytest.fixture
def no_commit(db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)


@pytest.fixture
async def as_user(client: AsyncClient, test_user: User, no_commit):
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user  # type: ignore[attr-defined]
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        yield c


@pytest.fixture
def queued(monkeypatch) -> dict[str, list]:
    from app.tasks import official_connectors as tasks

    jobs: dict[str, list] = {"push": [], "sync": []}
    monkeypatch.setattr(tasks.withings_push, "apply_async", lambda args, *a, **k: jobs["push"].append(args))
    monkeypatch.setattr(tasks.withings_sync, "apply_async", lambda args, *a, **k: jobs["sync"].append(args))
    return jobs


def _q(location: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}


async def _link(db, user: User, access: str = "at-1", expires_in=timedelta(hours=1), **extra) -> OfficialConnection:
    conn = OfficialConnection(user_id=user.id, provider="withings", provider_user_id=USER,
                              access_token_encrypted=encrypt_secret(access),
                              refresh_token_encrypted=encrypt_secret("rt-1"),
                              expires_at=datetime.now(timezone.utc) + expires_in, scopes=withings.SCOPES, **extra)
    db.add(conn)
    await db.flush()
    return conn


async def _rows(db, user_id: int) -> dict[tuple[str, date], HealthMetric]:
    rows = (await db.execute(select(HealthMetric).where(HealthMetric.user_id == user_id,
                                                        HealthMetric.source == "Withings"))).scalars().all()
    return {(r.metric, r.date): r for r in rows}


# ── off ─────────────────────────────────────────────────────────────────────

async def test_off_every_route_answers_404_and_nothing_shows(as_user, monkeypatch):
    def no_call(request):  # pragma: no cover - the point is that it never runs
        raise AssertionError(f"called {request.url}")
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(no_call))
    monkeypatch.setattr(settings, "WITHINGS_CLIENT_SECRET", "w-secret")
    monkeypatch.setattr(settings, "WITHINGS_WEBHOOK_TOKEN", TOKEN)
    assert not settings.WITHINGS_ENABLED and not connectors.ready("withings")
    for method, path in (("GET", "/connect/withings"), ("GET", "/connect/withings/callback?code=c&state=s"),
                         ("POST", "/connect/withings/disconnect"), ("HEAD", f"/webhook/withings?token={TOKEN}"),
                         ("POST", f"/webhook/withings?token={TOKEN}")):
        assert (await as_user.request(method, path)).status_code == 404, (method, path)
    assert body_limit("/webhook/withings") == DEFAULT_LIMIT
    assert 'id="official-withings"' not in (await as_user.get("/settings")).text
    assert "Withings" not in (await as_user.get("/privacy")).text


# ── OAuth ───────────────────────────────────────────────────────────────────

async def test_connect_asks_for_the_health_consent_first(client, db_session, on, fake, no_commit):
    newcomer = User(email="new@x.fr", email_verified=True)
    db_session.add(newcomer)
    await db_session.flush()
    client._transport.app.dependency_overrides[get_current_user] = lambda: newcomer  # type: ignore[attr-defined]
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        r = await c.get("/connect/withings")
    assert r.status_code == 303 and _q(r.headers["location"])["next"] == "/connect/withings"
    assert health_consent.not_now_url("/connect/withings") == "/settings#connections"
    assert not fake.calls


async def test_connect_then_callback_stores_the_link_and_queues_the_backfill(as_user, db_session, test_user, on, fake,
                                                                             queued):
    r = await as_user.get("/connect/withings")
    loc, q = urlsplit(r.headers["location"]), _q(r.headers["location"])
    assert r.status_code == 302 and f"{loc.scheme}://{loc.netloc}{loc.path}" == \
        "https://account.withings.com/oauth2_user/authorize2"
    assert q["response_type"] == "code" and q["client_id"] == "w-client" and q["scope"] == "user.metrics,user.activity"
    assert q["redirect_uri"] == "https://paceforge.fr/connect/withings/callback" and "code_challenge" not in q
    r = await as_user.get(f"/connect/withings/callback?code=the-code&state={q['state']}")
    assert r.status_code == 303 and r.headers["location"] == "/settings#official-withings"
    conn = (await db_session.execute(select(OfficialConnection))).scalar_one()
    assert conn.provider_user_id == USER and decrypt_secret(conn.access_token_encrypted) == "at-2"
    assert decrypt_secret(conn.refresh_token_encrypted) == "rt-2" and conn.scopes == withings.SCOPES
    assert fake.token_calls[0]["grant_type"] == "authorization_code" and fake.token_calls[0]["code"] == "the-code"
    assert queued["sync"] == [[conn.id, True]]
    page = (await as_user.get("/settings")).text
    assert "Withings connecté" in page and 'action="/connect/withings/disconnect"' in page
    assert "Déconnecter supprime" not in page  # its data stays


async def test_a_refused_code_and_a_refused_refresh(as_user, db_session, test_user, on, fake, queued):
    fake.token_status = 503
    q = _q((await as_user.get("/connect/withings")).headers["location"])
    await as_user.get(f"/connect/withings/callback?code=bad&state={q['state']}")
    assert "La connexion à Withings a échoué" in (await as_user.get("/settings")).text
    conn = await _link(db_session, test_user, expires_in=timedelta(hours=-1))
    fake.refresh_status = 401
    outcome = await withings.run_sync(db_session, conn)
    assert outcome == {"ok": False, "error": withings.EXPIRED} and conn.status == "reauth"


async def test_refresh_rotates(committing_session, on, fake):
    db = committing_session
    user = User(email="r@x.fr")
    db.add(user)
    await db.flush()
    conn = await _link(db, user, expires_in=timedelta(minutes=5))
    await db.commit()
    async with base.http_client() as client:
        assert await base.access_token(db, conn, client) == "at-2"
        assert fake.token_calls[-1]["grant_type"] == "refresh_token" and fake.token_calls[-1]["refresh_token"] == "rt-1"
        assert await base.access_token(db, conn, client, rejected="at-2") == "at-3"
        assert fake.token_calls[-1]["refresh_token"] == "rt-2"
    await db.refresh(conn)
    assert decrypt_secret(conn.refresh_token_encrypted) == "rt-3"


# ── a night and the weigh-ins, exactly as stored ────────────────────────────

async def test_a_night_and_the_weigh_ins_are_stored_and_the_notifications_subscribed(db_session, test_user, on, fake,
                                                                                    no_commit):
    conn = await _link(db_session, test_user)
    outcome = await withings.run_sync(db_session, conn, backfill=True)
    assert outcome["ok"] and outcome["result"]["subscribed"] == 2
    assert {(p["appli"], p["callbackurl"]) for p in fake.profiles} == {
        (1, f"https://paceforge.fr/webhook/withings?token={TOKEN}"),
        (44, f"https://paceforge.fr/webhook/withings?token={TOKEN}")}
    rows = await _rows(db_session, test_user.id)
    offset = round(datetime.fromtimestamp(T1, ZONE).utcoffset().total_seconds() / 60)
    sleep = rows["sleep", D]
    assert sleep.value == 390 and sleep.details == {
        "main_start": f"{B.isoformat()}T23:00", "main_end": f"{D.isoformat()}T06:30", "period": 450,
        "bedtime": "23:00", "wake": "06:30", "timeline": True, "tz": offset, "stages_read": True,
        "night_filter_v1": True, "via": "withings_public_api",
        "stages": {"deep": 90, "light": 180, "rem": 120, "awake": 60}}
    asleep_rmssd = [v for t, v in RMSSD.items() if (t - T0) // STEP not in AWAKE]
    hrv = rows["hrv", D]
    assert hrv.value == round(math.exp(statistics.fmean(math.log(v) for v in asleep_rmssd)), 1)
    assert hrv.details["method"] == HRV_METHOD and hrv.details["n"] == len(asleep_rmssd)
    assert hrv.details["scope"] == "sleep_stages_v1" and hrv.details["excluded_awake"] == 12
    asleep_hr = [v for t, v in HR.items() if (t - T0) // STEP not in AWAKE]
    hr = rows["hr_night", D]
    assert hr.value == round(statistics.fmean(asleep_hr), 1) and hr.details["method"] == "points"
    assert hr.value != 55  # never Withings' own hr_average
    assert rows["resp_night", D].value == 14 and rows["resp_night", D].details["method"] == "withings_sleep_average"
    assert rows["nap", D].value == 25
    # the day's last weigh-in, dated; an objective (category 2) never
    weight = rows["weight", D]
    assert weight.value == 73.1 and weight.details["measured_at"] == datetime.fromtimestamp(
        _ts(D, 20), tz=timezone.utc).isoformat()
    assert rows["body_fat", D].value == 15.2 and ("weight", B) not in rows
    assert {m for m, _ in rows} == {"sleep", "hrv", "hr_night", "resp_night", "nap", "weight", "body_fat"}
    stages = (await db_session.execute(select(HealthSample.kind).where(
        HealthSample.user_id == test_user.id, HealthSample.source == "Withings").order_by(HealthSample.start_at)
    )).scalars().all()
    assert stages == ["awake", "core", "deep", "core", "rem", "awake"]
    # read again: nothing doubles, nothing subscribed twice
    await withings.run_sync(db_session, conn, backfill=True)
    assert len(await _rows(db_session, test_user.id)) == len(rows) and len(fake.profiles) == 2
    from app.services import athlete_weight

    latest = await athlete_weight.latest_weigh_in(db_session, test_user.id)
    assert latest is not None and latest[0] == 73.1 and latest[2] == "Withings"


async def test_nothing_is_stored_without_the_consent(db_session, test_user, on, fake, no_commit):
    test_user.health_consent_at = None
    await db_session.flush()
    conn = await _link(db_session, test_user)
    await withings.run_sync(db_session, conn)
    assert not await _rows(db_session, test_user.id)


# ── notifications ───────────────────────────────────────────────────────────

async def test_withings_checks_the_callback_with_a_head(client, on):
    assert (await client.head(f"/webhook/withings?token={TOKEN}")).status_code == 200
    assert (await client.head("/webhook/withings?token=wrong")).status_code == 401
    assert (await client.head("/webhook/withings")).status_code == 401


async def test_notifications_need_the_token_a_known_consenting_user(client, db_session, test_user, on, queued):
    conn = await _link(db_session, test_user)
    form = {"userid": USER, "appli": "44", "startdate": str(T0), "enddate": str(T1)}
    assert (await client.post("/webhook/withings?token=wrong", data=form)).status_code == 401
    assert (await client.post("/webhook/withings", data=form)).status_code == 401
    assert (await client.post(f"/webhook/withings?token={TOKEN}", data={"appli": "44"})).status_code == 400
    assert not queued["push"]
    assert (await client.post(f"/webhook/withings?token={TOKEN}", data=form)).status_code == 200
    assert queued["push"] == [[[{"conn": conn.id, "user": USER,
                                 "item": {"appli": 44, "startdate": T0, "enddate": T1}}]]]
    for other in ({**form, "appli": "16"}, {**form, "userid": "999"}):
        assert (await client.post(f"/webhook/withings?token={TOKEN}", data=other)).status_code == 200
    test_user.health_consent_at = None
    await db_session.flush()
    assert (await client.post(f"/webhook/withings?token={TOKEN}", data=form)).status_code == 200
    assert len(queued["push"]) == 1


async def test_an_unlink_at_withings_asks_to_reconnect(client, db_session, test_user, on, queued, no_commit):
    conn = await _link(db_session, test_user)
    r = await client.post(f"/webhook/withings?token={TOKEN}", data={"userid": USER, "appli": "46", "action": "unlink"})
    assert r.status_code == 200 and conn.status == "reauth" and not queued["push"]


async def test_the_worker_reads_the_days_a_notification_names(db_session, test_user, on, fake, no_commit):
    from app.tasks import official_connectors as tasks

    conn = await _link(db_session, test_user)

    @asynccontextmanager
    async def session():
        yield db_session
    with patch("app.database.get_task_session", session):
        await tasks._push("withings", [{"conn": conn.id, "user": "someone-else",
                                        "item": {"appli": 44, "startdate": T0, "enddate": T1}}])
        assert not await _rows(db_session, test_user.id)
        await tasks._push("withings", [{"conn": conn.id, "user": USER,
                                        "item": {"appli": 44, "startdate": T0, "enddate": T1}},
                                       {"conn": conn.id, "user": USER,
                                        "item": {"appli": 1, "startdate": _ts(D, 7), "enddate": _ts(D, 20)}}])
    rows = await _rows(db_session, test_user.id)
    assert ("sleep", D) in rows and ("weight", D) in rows and conn.last_push_at is not None


def test_nothing_runs_once_off(on, monkeypatch):
    from app.tasks import official_connectors as tasks

    ran = []

    async def push(*a):
        ran.append(a)
    monkeypatch.setattr(tasks, "_push", push)
    tasks.withings_push([])
    assert len(ran) == 1
    monkeypatch.setattr(settings, "WITHINGS_ENABLED", False)
    tasks.withings_push([])
    assert tasks.withings_sync(1, True) is None and len(ran) == 1


# ── disconnecting, Réglages, privacy, source choice ─────────────────────────

async def test_disconnecting_revokes_the_notifications_and_keeps_the_data(as_user, db_session, test_user, on, fake):
    conn = await _link(db_session, test_user)
    await withings.run_sync(db_session, conn)
    assert await _rows(db_session, test_user.id)
    r = await as_user.post("/connect/withings/disconnect")
    assert r.status_code == 303 and sorted(fake.revoked) == [1, 44]
    assert (await db_session.execute(select(OfficialConnection))).scalar_one_or_none() is None
    assert await _rows(db_session, test_user.id)
    assert "Withings déconnecté. Les données déjà reçues restent." in (await as_user.get("/settings")).text


async def test_the_privacy_page_names_it_only_while_active(client, on):
    text = (await client.get("/privacy")).text
    assert "Withings SA" in text and "Données Withings" in text


async def test_the_health_source_choice_offers_it_once_linked(as_user, db_session, test_user, on):
    assert '<option value="Withings"' not in (await as_user.get("/settings")).text
    await _link(db_session, test_user)
    await _link_garmin_or_phone(db_session, test_user)
    assert '<option value="Withings"' in (await as_user.get("/settings")).text


async def _link_garmin_or_phone(db, user: User) -> None:
    """A second source, so the choice shows (it needs two)."""
    db.add(HealthMetric(user_id=user.id, date=D, metric="sleep", value=400, source="Apple Santé", details={}))
    await db.flush()


def test_missing_permissions_and_the_url_overrides(monkeypatch):
    assert withings.missing_permissions("user.metrics") == ["nuits"]
    assert withings.missing_permissions("user.activity,user.metrics") == []
    monkeypatch.setattr(settings, "WITHINGS_URLS", '{"sleep": "https://mock.example/sleep", "bad": "https://x"}')
    assert withings.urls()["sleep"] == "https://mock.example/sleep"
    assert withings.urls()["token"] == "https://wbsapi.withings.net/v2/oauth2"


# ── the phone app (its Réglages, its sign-in sheet) ─────────────────────────

MOBILE_NONCE = "e" * 64


async def test_the_app_offers_it_once_active_its_sheet_returns_to_the_app_and_its_data_stays(
        client, db_session, test_user, on, fake, no_commit, queued, monkeypatch):
    from tests.test_mobile import login

    login(client, test_user)
    client.headers["Accept"] = "application/json"
    monkeypatch.setattr(settings, "WITHINGS_ENABLED", False)
    payload = (await client.get(f"/mobile/connections?nonce={MOBILE_NONCE}")).json()
    assert "withings" not in payload["providers"]  # off: not a word, the app shows no row
    monkeypatch.setattr(settings, "WITHINGS_ENABLED", True)
    payload = (await client.get(f"/mobile/connections?nonce={MOBILE_NONCE}")).json()
    assert payload["providers"]["withings"] == "disconnected" and payload["official"]["withings"]
    r = await client.post(f"/mobile/connections?nonce={MOBILE_NONCE}&provider=withings&action=link")
    ticket = r.json()["link"].split("#", 1)[1]
    async with AsyncClient(transport=client._transport, base_url="https://test") as sheet:
        r = await sheet.post("/mobile/oauth/withings", data={"ticket": ticket})
        assert r.headers["location"] == "/mobile/oauth/withings/confirm"
        confirm = (await sheet.get(r.headers["location"])).text
        assert "Connecter Withings" in confirm and "/connect/withings?next=app" in confirm
        r = await sheet.get("/connect/withings?next=app")
        state = _q(r.headers["location"])["state"]
        r = await sheet.get(f"/connect/withings/callback?code=c&state={state}")
        assert r.headers["location"] == "paceforge://devices?connection=withings&result=ok"
    conn = (await db_session.execute(select(OfficialConnection))).scalar_one()
    assert queued["sync"] == [[conn.id, True]]
    await withings.run_sync(db_session, conn)
    r = await client.post(f"/mobile/connections?nonce={MOBILE_NONCE}&provider=withings&action=sync")
    assert r.json()["result"] == "Synchronisation lancée." and queued["sync"][-1] == [conn.id, False]
    r = await client.post(f"/mobile/connections?nonce={MOBILE_NONCE}&provider=withings&action=disconnect")
    assert r.json()["result"] == "Withings déconnecté. Les données déjà reçues restent."
    assert await _rows(db_session, test_user.id)


async def test_the_dashboard_can_check_the_callback_url_even_while_off(client):
    assert not settings.WITHINGS_ENABLED
    for method in ("HEAD", "POST"):
        r = await client.request(method, "/connect/withings/callback")
        assert r.status_code == 200 and not r.content
