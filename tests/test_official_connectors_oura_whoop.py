"""The official Oura and WHOOP connectors (app.connectors.oura, whoop; docs/official-connectors.md): off, nothing
shows, runs or calls out; on, the OAuth flows (the consent to health data first, Oura's PKCE, every refusal), the
tokens refreshed with rotation, a night's rows exactly as stored (stages, the HRV and its statistic, the night's heart
rate, the respiration, the naps, the weight), the signed webhooks (good, wrong, stale), disconnecting at the provider
with the data erased, the consent's withdrawal, the export, Réglages' row, the privacy page, Santé's source choice
and WHOOP's attribution, the AI kept away from their nights.

The payloads below follow the providers' published schemas (Oura's OpenAPI 1.43, WHOOP's OpenAPI and its pages,
read 16 Dec 2026), with invented values: replace them with a real night of the owner's ring and strap once linked."""
import base64
import hashlib
import hmac
import json
import math
import statistics
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import sqlalchemy as sa
from httpx import AsyncClient
from sqlalchemy import func, select

from app import connectors
from app.config import settings
from app.connectors import base, oura, whoop
from app.crypto import decrypt_secret, encrypt_secret
from app.dependencies import get_current_user
from app.middleware.body_limit import DEFAULT_LIMIT, body_limit
from app.models import OfficialConnection, User
from app.models.health import HealthMetric, HealthSample
from app.services import health_consent
from app.services.health import HRV_METHOD, WHOOP_HRV_METHOD

OURA_API = "https://api.ouraring.com"
WHOOP_API = "https://api.prod.whoop.com/developer"
WHOOP_TOKEN = "https://api.prod.whoop.com/oauth/oauth2/token"
OURA_USER, WHOOP_USER = "oura-user-1", "10129"
D = datetime.now(timezone.utc).date() - timedelta(days=2)  # the night's wake-up day, inside every read
B = D - timedelta(days=1)
SLEEP_UUID = "ecfc6a15-4661-442f-a9a4-f160dd7afae8"
NAP_UUID = "0c7a6c3e-1a2b-4c5d-8e9f-0123456789ab"

# Oura's night: 23:00 → 06:30 at UTC+1, its 5-minute phases (1 deep, 2 light, 3 REM, 4 awake): 10 min awake, 60 light,
# 90 deep, 120 light, 120 REM, 50 awake
PHASES = "4" * 2 + "2" * 12 + "1" * 18 + "2" * 24 + "3" * 24 + "4" * 10
AWAKE = {i for i, ch in enumerate(PHASES) if ch == "4"}
HRV_ITEMS = [None if i == 40 else (200.0 if i in AWAKE else 40.0 + i % 7) for i in range(len(PHASES))]
HR_ITEMS = [70.0 if i in AWAKE else 52.0 + i % 5 for i in range(len(PHASES))]


# ── payloads in the providers' published shapes (invented values) ───────────

def oura_night(**over) -> dict:
    """A long_sleep of GET /v2/usercollection/sleep (PublicModifiedSleepModel)."""
    start = f"{B.isoformat()}T23:00:00+01:00"
    s = {"id": "oura-night-1", "day": D.isoformat(), "type": "long_sleep", "period": 0, "low_battery_alert": False,
         "bedtime_start": start, "bedtime_end": f"{D.isoformat()}T06:30:00+01:00", "time_in_bed": 27000,
         "total_sleep_duration": 23400, "deep_sleep_duration": 5400, "light_sleep_duration": 10800,
         "rem_sleep_duration": 7200, "awake_time": 3600, "latency": 600, "efficiency": 87,
         "average_breath": 14.5, "average_heart_rate": 54.1, "lowest_heart_rate": 48, "average_hrv": 44,
         "hrv": {"interval": 300.0, "items": HRV_ITEMS, "timestamp": start},
         "heart_rate": {"interval": 300.0, "items": HR_ITEMS, "timestamp": start},
         "sleep_phase_5_min": PHASES, "readiness": {"score": 81, "contributors": {}}, "sleep_score_delta": 2}
    return {**s, **over}


def oura_nap(**over) -> dict:
    s = {"id": "oura-nap-1", "day": D.isoformat(), "type": "sleep", "period": 1, "low_battery_alert": False,
         "bedtime_start": f"{D.isoformat()}T13:00:00+01:00", "bedtime_end": f"{D.isoformat()}T13:30:00+01:00",
         "time_in_bed": 1800, "total_sleep_duration": 1500}
    return {**s, **over}


def whoop_sleep(**over) -> dict:
    """A Sleep of GET /v2/activity/sleep (23:00 → 06:30 at +01:00)."""
    s = {"id": SLEEP_UUID, "cycle_id": 93845, "user_id": int(WHOOP_USER), "created_at": f"{D.isoformat()}T06:00:00Z",
         "updated_at": f"{D.isoformat()}T06:10:00Z", "start": f"{B.isoformat()}T22:00:00.000Z",
         "end": f"{D.isoformat()}T05:30:00.000Z", "timezone_offset": "+01:00", "nap": False, "score_state": "SCORED",
         "score": {"stage_summary": {"total_in_bed_time_milli": 27000000, "total_awake_time_milli": 3600000,
                                     "total_no_data_time_milli": 0, "total_light_sleep_time_milli": 10800000,
                                     "total_slow_wave_sleep_time_milli": 5400000,
                                     "total_rem_sleep_time_milli": 7200000, "sleep_cycle_count": 4,
                                     "disturbance_count": 9},
                   "sleep_needed": {"baseline_milli": 27000000, "need_from_sleep_debt_milli": 0,
                                    "need_from_recent_strain_milli": 0, "need_from_recent_nap_milli": 0},
                   "respiratory_rate": 16.11328125, "sleep_performance_percentage": 98.0,
                   "sleep_consistency_percentage": 90.0, "sleep_efficiency_percentage": 91.7}}
    return {**s, **over}


def whoop_nap() -> dict:
    return whoop_sleep(id=NAP_UUID, nap=True, start=f"{D.isoformat()}T12:00:00.000Z",
                       end=f"{D.isoformat()}T12:30:00.000Z",
                       score={"stage_summary": {"total_in_bed_time_milli": 1800000, "total_awake_time_milli": 600000,
                                                "total_no_data_time_milli": 0, "total_light_sleep_time_milli": 1200000,
                                                "total_slow_wave_sleep_time_milli": 0, "total_rem_sleep_time_milli": 0,
                                                "sleep_cycle_count": 0, "disturbance_count": 1},
                              "sleep_needed": {"baseline_milli": 0, "need_from_sleep_debt_milli": 0,
                                               "need_from_recent_strain_milli": 0, "need_from_recent_nap_milli": 0}})


def whoop_recovery(**over) -> dict:
    r = {"cycle_id": 93845, "sleep_id": SLEEP_UUID, "user_id": int(WHOOP_USER),
         "created_at": f"{D.isoformat()}T06:00:00Z", "updated_at": f"{D.isoformat()}T06:10:00Z",
         "score_state": "SCORED", "score": {"user_calibrating": False, "recovery_score": 44.0,
                                            "resting_heart_rate": 64.0, "hrv_rmssd_milli": 31.813562,
                                            "spo2_percentage": 95.6875, "skin_temp_celsius": 33.7}}
    return {**r, **over}


# ── a fake of both providers ────────────────────────────────────────────────

class Fake:
    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.token_calls: list[dict] = []
        self.n = 1
        self.token_error: str | None = None
        self.refresh_error: str | None = None
        self.oura_user = OURA_USER
        self.sleeps = [oura_night(), oura_nap(), oura_night(id="oura-rest", type="rest"),
                       oura_night(id="oura-deleted", type="deleted")]
        self.whoop_sleeps = [whoop_sleep(), whoop_nap()]
        self.recoveries = [whoop_recovery()]
        self.revoked: list[str] = []
        self.subscriptions: list[dict] = []
        self.renewed: list[str] = []

    def _token(self, form: dict, provider: str) -> httpx.Response:
        self.token_calls.append({**form, "provider": provider})
        if form["grant_type"] == "authorization_code" and self.token_error:
            return httpx.Response(400, json={"error": self.token_error})
        if form["grant_type"] == "refresh_token" and self.refresh_error:
            return httpx.Response(400, json={"error": self.refresh_error})
        self.n += 1
        scope = oura.SCOPES if provider == "oura" else whoop.SCOPES
        return httpx.Response(200, json={"access_token": f"at-{self.n}", "refresh_token": f"rt-{self.n}",
                                         "expires_in": 3600, "token_type": "bearer", "scope": scope})

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        url = str(request.url).split("?")[0]
        params = request.url.params
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()} \
            if request.method == "POST" and request.headers.get("content-type", "").startswith(
                "application/x-www-form-urlencoded") else {}
        bearer = request.headers.get("authorization", "")
        assert request.headers.get("user-agent", "").startswith("PaceForge")  # Oura requires one
        if url == f"{OURA_API}/oauth/token":
            assert form["client_id"] == "oura-client" and form["client_secret"] == "oura-secret"
            return self._token(form, "oura")
        if url == f"{OURA_API}/oauth/revoke":
            self.revoked.append(f"oura {params.get('access_token')}")
            return httpx.Response(200, json={})
        if url == f"{OURA_API}/v2/usercollection/personal_info":
            assert bearer.startswith("Bearer at-")
            return httpx.Response(200, json={"id": self.oura_user, "age": 40, "weight": 71.5, "height": 1.78,
                                             "biological_sex": "male", "email": "athlete@example.com"})
        if url == f"{OURA_API}/v2/usercollection/sleep":
            assert bearer.startswith("Bearer at-") and params.get("start_date") and params.get("end_date")
            if params.get("next_token") == "page-2":
                return httpx.Response(200, json={"data": self.sleeps[2:], "next_token": None})
            return httpx.Response(200, json={"data": self.sleeps[:2], "next_token": "page-2"})
        for s in self.sleeps:
            if url == f"{OURA_API}/v2/usercollection/sleep/{s['id']}":
                return httpx.Response(200, json=s)
        if url == f"{OURA_API}/v2/webhook/subscription":
            assert request.headers["x-client-id"] == "oura-client"
            assert request.headers["x-client-secret"] == "oura-secret"
            if request.method == "POST":
                body = json.loads(request.content)
                sub = {"id": f"sub-{len(self.subscriptions) + 1}", "callback_url": body["callback_url"],
                       "event_type": body["event_type"], "data_type": body["data_type"],
                       "expiration_time": (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()}
                self.subscriptions.append({**sub, "verification_token": body["verification_token"]})
                return httpx.Response(201, json=sub)
            return httpx.Response(200, json=[{k: v for k, v in s.items() if k != "verification_token"}
                                             for s in self.subscriptions])
        if url.startswith(f"{OURA_API}/v2/webhook/subscription/renew/") and request.method == "PUT":
            self.renewed.append(url.rsplit("/", 1)[1])
            return httpx.Response(200, json={})
        if url == WHOOP_TOKEN:
            assert form["client_id"] == "whoop-client" and form["client_secret"] == "whoop-secret"
            return self._token(form, "whoop")
        if url == f"{WHOOP_API}/v2/user/profile/basic":
            assert bearer.startswith("Bearer at-")
            return httpx.Response(200, json={"user_id": int(WHOOP_USER), "email": "athlete@example.com",
                                             "first_name": "Ana", "last_name": "B"})
        if url == f"{WHOOP_API}/v2/user/access" and request.method == "DELETE":
            self.revoked.append(f"whoop {bearer}")
            return httpx.Response(204)
        if url == f"{WHOOP_API}/v2/activity/sleep":
            assert params.get("limit") == "25" and params.get("start", "").endswith("T00:00:00.000Z")
            if params.get("nextToken") == "next":
                return httpx.Response(200, json={"records": self.whoop_sleeps[1:], "next_token": None})
            return httpx.Response(200, json={"records": self.whoop_sleeps[:1], "next_token": "next"})
        for s in self.whoop_sleeps:
            if url == f"{WHOOP_API}/v2/activity/sleep/{s['id']}":
                return httpx.Response(200, json=s)
        if url == f"{WHOOP_API}/v2/recovery":
            return httpx.Response(200, json={"records": self.recoveries, "next_token": None})
        if url == f"{WHOOP_API}/v2/user/measurement/body":
            return httpx.Response(200, json={"height_meter": 1.8288, "weight_kilogram": 90.7185,
                                             "max_heart_rate": 200})
        return httpx.Response(404)


@pytest.fixture
def fake(monkeypatch) -> Fake:
    f = Fake()
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(f.handler))
    return f


@pytest.fixture
def oura_on(monkeypatch):
    monkeypatch.setattr(settings, "OURA_ENABLED", True)
    monkeypatch.setattr(settings, "OURA_CLIENT_ID", "oura-client")
    monkeypatch.setattr(settings, "OURA_CLIENT_SECRET", "oura-secret")
    monkeypatch.setattr(settings, "OURA_WEBHOOK_VERIFICATION_TOKEN", "oura-check")


@pytest.fixture
def whoop_on(monkeypatch):
    monkeypatch.setattr(settings, "WHOOP_ENABLED", True)
    monkeypatch.setattr(settings, "WHOOP_CLIENT_ID", "whoop-client")
    monkeypatch.setattr(settings, "WHOOP_CLIENT_SECRET", "whoop-secret")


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

    jobs: dict[str, list] = {"oura": [], "whoop": [], "oura_sync": [], "whoop_sync": []}
    for name, task in (("oura", tasks.oura_push), ("whoop", tasks.whoop_push), ("oura_sync", tasks.oura_sync),
                       ("whoop_sync", tasks.whoop_sync)):
        monkeypatch.setattr(task, "apply_async", lambda args, *a, _n=name, **k: jobs[_n].append(args))
    return jobs


def _q(location: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}


async def _link(db, user: User, provider: str = "oura", access: str = "at-1", refresh: str | None = "rt-1",
                expires_in=timedelta(hours=1), **extra) -> OfficialConnection:
    conn = OfficialConnection(
        user_id=user.id, provider=provider, provider_user_id=OURA_USER if provider == "oura" else WHOOP_USER,
        access_token_encrypted=encrypt_secret(access),
        refresh_token_encrypted=encrypt_secret(refresh) if refresh else None,
        expires_at=datetime.now(timezone.utc) + expires_in,
        scopes=oura.SCOPES if provider == "oura" else whoop.SCOPES, **extra)
    db.add(conn)
    await db.flush()
    return conn


async def _rows(db, user_id: int, source: str) -> dict[tuple[str, date], HealthMetric]:
    rows = (await db.execute(select(HealthMetric).where(HealthMetric.user_id == user_id,
                                                        HealthMetric.source == source))).scalars().all()
    return {(r.metric, r.date): r for r in rows}


def _oura_signed(body: dict, secret: str = "oura-secret", stamp: str | None = None) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    stamp = stamp or str(int(time.time()))
    sig = hmac.new(secret.encode(), stamp.encode() + raw, hashlib.sha256).hexdigest().upper()
    return raw, {"content-type": "application/json", "x-oura-signature": sig, "x-oura-timestamp": stamp}


def _whoop_signed(body: dict, secret: str = "whoop-secret", stamp: str | None = None) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    stamp = stamp or str(int(time.time() * 1000))
    sig = base64.b64encode(hmac.new(secret.encode(), stamp.encode() + raw, hashlib.sha256).digest()).decode()
    return raw, {"content-type": "application/json", "X-WHOOP-Signature": sig, "X-WHOOP-Signature-Timestamp": stamp}


OURA_EVENT = {"event_type": "update", "data_type": "sleep", "object_id": "oura-night-1",
              "event_time": "2026-12-14T08:00:00+00:00", "user_id": OURA_USER}
WHOOP_EVENT = {"user_id": int(WHOOP_USER), "id": SLEEP_UUID, "type": "sleep.updated",
               "trace_id": "e369c784-5100-49e8-8098-75d35c47b31b"}


# ── off: nothing shows, runs or calls out ───────────────────────────────────

ROUTES = (("GET", "/connect/oura"), ("GET", "/connect/whoop"), ("GET", "/connect/oura/callback?code=c&state=s"),
          ("GET", "/connect/whoop/callback?code=c&state=s"), ("POST", "/connect/oura/disconnect"),
          ("POST", "/connect/whoop/disconnect"), ("GET", "/webhook/oura?verification_token=oura-check&challenge=x"),
          ("POST", "/webhook/oura"), ("POST", "/webhook/whoop"))


async def test_off_every_route_answers_404_and_nothing_is_scheduled_shown_or_called(as_user, monkeypatch):
    def no_call(request):  # pragma: no cover - the point is that it never runs
        raise AssertionError(f"called {request.url}")
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(no_call))
    monkeypatch.setattr(settings, "OURA_WEBHOOK_VERIFICATION_TOKEN", "oura-check")  # a secret alone opens nothing
    monkeypatch.setattr(settings, "OURA_CLIENT_SECRET", "oura-secret")
    monkeypatch.setattr(settings, "WHOOP_CLIENT_SECRET", "whoop-secret")
    assert not settings.OURA_ENABLED and not settings.WHOOP_ENABLED  # the defaults
    assert not connectors.ready("oura") and not connectors.ready("whoop")
    assert not connectors.active_providers() and connectors.beat_schedule() == {}
    for method, path in ROUTES:
        raw, headers = _oura_signed(OURA_EVENT)
        r = await as_user.request(method, path, **({"content": raw, "headers": headers} if method == "POST" else {}))
        assert r.status_code == 404, (method, path, r.status_code)
    assert body_limit("/webhook/oura") == DEFAULT_LIMIT == body_limit("/webhook/whoop")
    page = (await as_user.get("/settings")).text
    assert 'id="official-oura"' not in page and 'id="official-whoop"' not in page and "/connect/" not in page
    privacy = (await as_user.get("/privacy")).text
    assert "Oura" not in privacy and "WHOOP" not in privacy


async def test_enabled_without_its_credentials_is_still_off_the_pilot_list_applies(as_user, test_user, monkeypatch):
    monkeypatch.setattr(settings, "OURA_ENABLED", True)
    monkeypatch.setattr(settings, "OURA_CLIENT_ID", "oura-client")
    monkeypatch.setattr(settings, "WHOOP_ENABLED", True)
    monkeypatch.setattr(settings, "WHOOP_CLIENT_SECRET", "whoop-secret")
    assert not settings.oura_ready and not settings.whoop_ready
    assert (await as_user.get("/connect/oura")).status_code == 404
    monkeypatch.setattr(settings, "OURA_CLIENT_SECRET", "oura-secret")
    monkeypatch.setattr(settings, "WHOOP_CLIENT_ID", "whoop-client")
    assert connectors.active_providers() == ["oura", "whoop"]
    assert connectors.beat_schedule()["official-connectors"]["task"] == "paceforge.official_round"
    monkeypatch.setattr(settings, "OFFICIAL_CONNECTORS_PILOT_USERS", f"{test_user.id + 1000}")
    for provider in ("oura", "whoop"):
        assert (await as_user.get(f"/connect/{provider}")).status_code == 404
        assert f'id="official-{provider}"' not in (await as_user.get("/settings")).text
    monkeypatch.setattr(settings, "OFFICIAL_CONNECTORS_PILOT_USERS", f"{test_user.id}")
    for provider in ("oura", "whoop"):
        assert (await as_user.get(f"/connect/{provider}")).status_code == 302


# ── OAuth ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("provider", ("oura", "whoop"))
async def test_connect_asks_for_the_health_consent_first(client, db_session, oura_on, whoop_on, fake, no_commit,
                                                         provider):
    newcomer = User(email="new@x.fr", email_verified=True)
    db_session.add(newcomer)
    await db_session.flush()
    client._transport.app.dependency_overrides[get_current_user] = lambda: newcomer  # type: ignore[attr-defined]
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        r = await c.get(f"/connect/{provider}")
    assert r.status_code == 303 and r.headers["location"].startswith("/sante/consentement?")
    assert _q(r.headers["location"])["next"] == f"/connect/{provider}"  # the consent page sends back here
    assert health_consent.not_now_url(f"/connect/{provider}") == "/settings#connections"
    assert not fake.calls


async def test_oura_connect_redirects_with_pkce_the_minimum_scopes_and_state(as_user, oura_on, fake):
    r = await as_user.get("/connect/oura")
    assert r.status_code == 302
    loc, q = urlsplit(r.headers["location"]), _q(r.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == "https://cloud.ouraring.com/oauth/authorize"
    assert q["response_type"] == "code" and q["client_id"] == "oura-client" and q["scope"] == "daily personal"
    assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43 and len(q["state"]) >= 24
    assert q["redirect_uri"] == f"{settings.BASE_URL.rstrip('/')}/connect/oura/callback"
    assert not fake.calls


async def test_oura_callback_stores_the_link_and_queues_the_backfill(as_user, db_session, test_user, oura_on, fake,
                                                                      queued):
    state = _q((await as_user.get("/connect/oura")).headers["location"])["state"]
    r = await as_user.get(f"/connect/oura/callback?code=the-code&state={state}")
    assert r.status_code == 303 and r.headers["location"] == "/settings#official-oura"
    conn = (await db_session.execute(select(OfficialConnection))).scalar_one()
    assert conn.provider == "oura" and conn.provider_user_id == OURA_USER and conn.user_id == test_user.id
    assert decrypt_secret(conn.access_token_encrypted) == "at-2" and b"at-2" not in conn.access_token_encrypted
    assert decrypt_secret(conn.refresh_token_encrypted) == "rt-2" and conn.scopes == "daily personal"
    exchange = fake.token_calls[0]
    assert exchange["grant_type"] == "authorization_code" and exchange["code"] == "the-code"
    assert len(exchange["code_verifier"]) >= 43  # the PKCE verifier sent back
    assert queued["oura_sync"] == [[conn.id, True]]
    page = (await as_user.get("/settings")).text
    assert "Oura connecté" in page and 'action="/connect/oura/disconnect"' in page
    assert "Déconnecter supprime tes données Oura de PaceForge." in page
    # the state is single use
    await as_user.get(f"/connect/oura/callback?code=the-code&state={state}")
    assert "expiré" in (await as_user.get("/settings")).text and len(fake.token_calls) == 1


async def test_a_refused_connection_says_why_in_an_error_log(as_user, whoop_on, fake, caplog, monkeypatch):
    """Owner, 23 Dec 2026: « La connexion n'a pas abouti » in the app, and nothing said why: every refusal that is
    not the athlete's own is logged at ERROR (mailed by app.error_alerts) with the provider's reason, no secret."""
    async def back(query: str) -> str:
        caplog.clear()
        state = _q((await as_user.get("/connect/whoop?next=app")).headers["location"])["state"]
        r = await as_user.get(f"/connect/whoop/callback?{query}&state={state}")
        assert r.headers["location"].endswith("result=cancelled" if "access_denied" in query else "result=failed")
        return " ".join(rec.getMessage() for rec in caplog.records if rec.levelname == "ERROR")

    said = await back("error=request_forbidden&error_description=not+allowed")
    assert "request_forbidden" in said and "not allowed" in said
    assert "without a code" in await back("x=1")
    assert await back("error=access_denied") == ""
    fake.token_error = "invalid_grant"
    said = await back("code=the-code")
    assert "invalid_grant" in said and "the-code" not in said and "whoop-secret" not in said
    fake.token_error = None
    handler = fake.handler
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(
        lambda q: httpx.Response(403, text="no") if q.url.path.endswith("/profile/basic") else handler(q)))
    said = await back("code=the-code")
    assert "exchange failed" in said and any("WHOOP profile answered 403" in m for m in caplog.messages)


async def test_callback_refusals(as_user, db_session, test_user, oura_on, whoop_on, fake, queued):
    # a forged state
    await as_user.get("/connect/oura")
    await as_user.get("/connect/oura/callback?code=c&state=forged")
    assert "La connexion à Oura a expiré" in (await as_user.get("/settings")).text and not fake.token_calls
    # the athlete refused on the provider's page, the provider's error, the code refused
    state = _q((await as_user.get("/connect/whoop")).headers["location"])["state"]
    await as_user.get(f"/connect/whoop/callback?error=access_denied&state={state}")
    assert "Connexion à WHOOP annulée" in (await as_user.get("/settings")).text
    state = _q((await as_user.get("/connect/whoop")).headers["location"])["state"]
    await as_user.get(f"/connect/whoop/callback?error=server_error&state={state}")
    assert "WHOOP a refusé la connexion" in (await as_user.get("/settings")).text
    fake.token_error = "invalid_grant"
    state = _q((await as_user.get("/connect/whoop")).headers["location"])["state"]
    await as_user.get(f"/connect/whoop/callback?code=bad&state={state}")
    assert "La connexion à WHOOP a échoué" in (await as_user.get("/settings")).text
    assert (await db_session.execute(select(func.count(OfficialConnection.id)))).scalar() == 0
    # the provider account already linked to another PaceForge account
    fake.token_error = None
    other = User(email="other@x.fr")
    db_session.add(other)
    await db_session.flush()
    await _link(db_session, other, "oura")
    state = _q((await as_user.get("/connect/oura")).headers["location"])["state"]
    await as_user.get(f"/connect/oura/callback?code=c&state={state}")
    assert "déjà relié à un autre compte PaceForge" in (await as_user.get("/settings")).text
    assert (await base.connection_for(db_session, test_user.id, "oura")) is None
    assert not queued["oura_sync"] and not queued["whoop_sync"]


async def test_whoop_connect_and_callback(as_user, db_session, test_user, whoop_on, fake, queued):
    r = await as_user.get("/connect/whoop")
    loc, q = urlsplit(r.headers["location"]), _q(r.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == "https://api.prod.whoop.com/oauth/oauth2/auth"
    assert q["scope"] == "offline read:sleep read:recovery read:body_measurement read:profile"
    assert "code_challenge" not in q and q["client_id"] == "whoop-client" and len(q["state"]) >= 8
    r = await as_user.get(f"/connect/whoop/callback?code=the-code&state={q['state']}")
    assert r.status_code == 303 and r.headers["location"] == "/settings#official-whoop"
    conn = (await db_session.execute(select(OfficialConnection))).scalar_one()
    assert conn.provider == "whoop" and conn.provider_user_id == WHOOP_USER
    assert "code_verifier" not in fake.token_calls[0] and queued["whoop_sync"] == [[conn.id, True]]
    assert "WHOOP connecté" in (await as_user.get("/settings")).text


@pytest.mark.parametrize("provider", ("oura", "whoop"))
async def test_refresh_rotates_and_survives_a_later_rollback(committing_session, oura_on, whoop_on, fake, provider):
    db = committing_session
    user = User(email="r@x.fr")
    db.add(user)
    await db.flush()
    conn = await _link(db, user, provider, expires_in=timedelta(minutes=5))  # within the 10 minutes' margin
    await db.commit()
    async with base.http_client() as client:
        assert await base.access_token(db, conn, client) == "at-2"
        call = fake.token_calls[-1]
        assert call["grant_type"] == "refresh_token" and call["refresh_token"] == "rt-1"
        assert call.get("scope") == ("offline" if provider == "whoop" else None)
        assert await base.access_token(db, conn, client, rejected="at-1") == "at-2"  # rotated meanwhile
        assert await base.access_token(db, conn, client, rejected="at-2") == "at-3"
        assert fake.token_calls[-1]["refresh_token"] == "rt-2"  # never the spent one
    db.add(User(email="later@x.fr"))
    await db.rollback()
    await db.refresh(conn)
    assert decrypt_secret(conn.refresh_token_encrypted) == "rt-3"


async def test_a_refused_refresh_asks_to_reconnect(db_session, test_user, oura_on, fake, no_commit):
    conn = await _link(db_session, test_user, expires_in=timedelta(hours=-1))
    fake.refresh_error = "invalid_grant"
    outcome = await oura.run_sync(db_session, conn)
    assert outcome == {"ok": False, "error": oura.EXPIRED} and conn.status == "reauth"
    assert (await base.status(db_session, test_user.id, "oura"))["needs_reauth"]


# ── a night, exactly as stored ──────────────────────────────────────────────

def _asleep_values(items) -> list[float]:
    return [v for i, v in enumerate(items) if v is not None and i not in AWAKE]


async def test_an_oura_night_is_stored_as_paceforge_reads_its_nights(db_session, test_user, oura_on, fake,
                                                                     no_commit):
    conn = await _link(db_session, test_user)
    outcome = await oura.run_sync(db_session, conn, backfill=True)
    assert outcome["ok"] and conn.last_sync_at is not None and conn.last_error is None
    rows = await _rows(db_session, test_user.id, "Oura")
    sleep = rows["sleep", D]
    assert sleep.value == 390  # total_sleep_duration, minutes
    assert sleep.details == {
        "main_start": f"{B.isoformat()}T23:00", "main_end": f"{D.isoformat()}T06:30", "period": 450,
        "bedtime": "23:00", "wake": "06:30", "timeline": True, "tz": 60, "stages_read": True,
        "night_filter_v1": True, "via": "oura_api_v2", "stages": {"deep": 90, "light": 180, "rem": 120, "awake": 60}}
    hrv = rows["hrv", D]
    values = _asleep_values(HRV_ITEMS)
    assert hrv.value == round(math.exp(statistics.fmean(math.log(v) for v in values)), 1)
    assert hrv.details["method"] == HRV_METHOD and hrv.details["statistic"] == "rmssd"
    assert hrv.details["scope"] == "sleep_stages_v1" and hrv.details["n"] == len(values) == 77
    assert hrv.details["excluded_awake"] == 12 and hrv.value != 44  # never Oura's own average_hrv
    hr = rows["hr_night", D]
    hr_values = _asleep_values(HR_ITEMS)
    assert hr.value == round(statistics.fmean(hr_values), 1) and hr.details["min"] == 52 and hr.details["max"] == 56
    assert hr.details["method"] == "points" and hr.details["n"] == 78
    assert rows["resp_night", D].value == 14.5 and rows["resp_night", D].details == {
        "method": "oura_sleep_average", "via": "oura_api_v2"}
    nap = rows["nap", D]
    assert nap.value == 25 and nap.details["windows"] == [[f"{D.isoformat()}T13:00", f"{D.isoformat()}T13:30"]]
    weight = rows["weight", datetime.now(timezone.utc).date()]
    assert weight.value == 71.5 and weight.details["profile"] is True and "measured_at" not in weight.details
    # rest and deleted periods, readiness and scores: nothing
    assert {m for m, _ in rows} == {"sleep", "hrv", "hr_night", "resp_night", "nap", "weight"}
    stages = (await db_session.execute(select(HealthSample.kind, HealthSample.start_at, HealthSample.end_at).where(
        HealthSample.user_id == test_user.id, HealthSample.source == "Oura").order_by(HealthSample.start_at))).all()
    assert [k for k, _, _ in stages] == ["awake", "core", "deep", "core", "rem", "awake"]
    assert stages[0][1] == datetime.combine(B, datetime.min.time()).replace(hour=23)
    assert stages[-1][2] == datetime.combine(D, datetime.min.time()).replace(hour=6, minute=30)
    # read again: nothing doubles, the weight is not written twice
    await oura.run_sync(db_session, conn)
    assert len(await _rows(db_session, test_user.id, "Oura")) == 6
    # the nights PaceForge reads: Oura's HRV is its own method, its series Oura's
    from app.services import nights as nights_service

    read = await nights_service.read_rows(db_session, test_user.id, D - timedelta(days=3), D)
    assert read["hrv"][D][2] == "Oura" and read["sleep"][D][2] == "Oura"


async def test_a_whoop_night_is_stored_with_whoops_own_rmssd_and_no_night_heart_rate(db_session, test_user,
                                                                                      whoop_on, fake, no_commit):
    conn = await _link(db_session, test_user, "whoop")
    outcome = await whoop.run_sync(db_session, conn, backfill=True)
    assert outcome["ok"]
    rows = await _rows(db_session, test_user.id, "WHOOP")
    sleep = rows["sleep", D]
    assert sleep.value == 390  # light 180 + slow wave 90 + REM 120 (ms → min)
    assert sleep.details == {
        "main_start": f"{B.isoformat()}T23:00", "main_end": f"{D.isoformat()}T06:30", "period": 450,
        "bedtime": "23:00", "wake": "06:30", "timeline": False, "tz": 60, "stages_read": True, "via": "whoop_api_v2",
        "stages": {"deep": 90, "light": 180, "rem": 120, "awake": 60}}
    hrv = rows["hrv", D]
    assert hrv.value == 31.8 and hrv.details == {"method": WHOOP_HRV_METHOD, "statistic": "rmssd", "tz": 60,
                                                 "calibrating": False, "via": "whoop_api_v2"}
    assert rows["resp_night", D].value == 16.1
    assert rows["nap", D].value == 20
    assert rows["weight", datetime.now(timezone.utc).date()].value == 90.72
    assert ("hr_night", D) not in rows  # WHOOP gives no night heart rate (its resting HR is another measure)
    assert not (await db_session.execute(select(HealthSample.id).where(HealthSample.source == "WHOOP"))).first()
    from app.services import nights as nights_service

    read = await nights_service.read_rows(db_session, test_user.id, D - timedelta(days=3), D)
    assert read["hrv"][D][2] == "WHOOP"  # WHOOP's RMSSD read, as its own series


def test_unscored_and_unreadable_sleeps_write_nothing():
    assert whoop.nights([whoop_sleep(score_state="PENDING_SCORE", score=None)], []) == []
    assert whoop.nights([whoop_sleep(timezone_offset="bad")], []) == []
    assert oura.nights([oura_night(total_sleep_duration=None)])[0] == []
    assert oura.nights([oura_night(bedtime_end="nope")])[0] == []
    rows = whoop.nights([whoop_sleep()], [whoop_recovery(score_state="UNSCORABLE", score=None)])
    assert [r.metric for r in rows] == ["sleep", "resp_night"]  # no recovery, no HRV


async def test_a_night_oura_no_longer_gives_goes(db_session, test_user, oura_on, fake, no_commit):
    conn = await _link(db_session, test_user)
    await oura.sync(db_session, conn)
    fake.sleeps = [oura_nap()]
    await oura.sync(db_session, conn)
    assert {m for m, d in await _rows(db_session, test_user.id, "Oura") if d == D} == {"nap"}


async def test_nothing_is_stored_without_the_consent(db_session, test_user, oura_on, fake, no_commit):
    test_user.health_consent_at = None
    await db_session.flush()
    conn = await _link(db_session, test_user)
    await oura.sync(db_session, conn)
    assert not await _rows(db_session, test_user.id, "Oura")
    assert not any("personal_info" in str(c.url) for c in fake.calls)  # the weight not even asked for


# ── webhooks ────────────────────────────────────────────────────────────────

async def test_oura_checks_the_callback_with_its_verification_token(client, oura_on):
    r = await client.get("/webhook/oura", params={"verification_token": "oura-check", "challenge": "abc123"})
    assert r.status_code == 200 and r.json() == {"challenge": "abc123"}
    assert (await client.get("/webhook/oura", params={"verification_token": "wrong", "challenge": "x"})
            ).status_code == 401


async def test_oura_pushes_need_a_fresh_valid_signature_a_known_consenting_user(client, db_session, test_user,
                                                                                oura_on, queued):
    conn = await _link(db_session, test_user)
    raw, headers = _oura_signed(OURA_EVENT)
    assert (await client.post("/webhook/oura", content=raw, headers={**headers, "x-oura-signature": "00"})
            ).status_code == 401
    stale = str(int(time.time()) - 3 * 3600)
    raw_stale, headers_stale = _oura_signed(OURA_EVENT, stamp=stale)
    assert (await client.post("/webhook/oura", content=raw_stale, headers=headers_stale)).status_code == 401
    raw_bad, headers_bad = _oura_signed(OURA_EVENT, secret="not-the-secret")
    assert (await client.post("/webhook/oura", content=raw_bad, headers=headers_bad)).status_code == 401
    assert not queued["oura"]
    r = await client.post("/webhook/oura", content=raw, headers=headers)
    assert r.status_code == 200 and queued["oura"] == [[[{
        "conn": conn.id, "user": OURA_USER, "item": {"event_type": "update", "object_id": "oura-night-1"}}]]]
    # the compact JSON the documentation's example signs is accepted too
    compact = json.dumps(OURA_EVENT, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    sig = hmac.new(b"oura-secret", stamp.encode() + compact, hashlib.sha256).hexdigest().upper()
    pretty = json.dumps(OURA_EVENT, indent=2).encode()
    assert oura.signature_ok(pretty, sig, stamp)
    # another data type, an unknown user, a user without the consent: the same answer, nothing queued
    for body in ({**OURA_EVENT, "data_type": "workout"}, {**OURA_EVENT, "user_id": "someone"}):
        raw, headers = _oura_signed(body)
        assert (await client.post("/webhook/oura", content=raw, headers=headers)).status_code == 200
    test_user.health_consent_at = None
    await db_session.flush()
    raw, headers = _oura_signed(OURA_EVENT)
    assert (await client.post("/webhook/oura", content=raw, headers=headers)).status_code == 200
    assert len(queued["oura"]) == 1


async def test_whoop_pushes_need_a_fresh_valid_signature_a_known_consenting_user(client, db_session, test_user,
                                                                                 whoop_on, queued):
    conn = await _link(db_session, test_user, "whoop")
    raw, headers = _whoop_signed(WHOOP_EVENT)
    assert (await client.post("/webhook/whoop", content=raw, headers={**headers, "X-WHOOP-Signature": "x"})
            ).status_code == 401
    raw_stale, headers_stale = _whoop_signed(WHOOP_EVENT, stamp=str(int((time.time() - 3 * 3600) * 1000)))
    assert (await client.post("/webhook/whoop", content=raw_stale, headers=headers_stale)).status_code == 401
    assert (await client.post("/webhook/whoop", content=raw + b" ", headers=headers)).status_code == 401  # the raw body
    r = await client.post("/webhook/whoop", content=raw, headers=headers)
    assert r.status_code == 200 and queued["whoop"] == [[[{
        "conn": conn.id, "user": WHOOP_USER,
        "item": {"type": "sleep.updated", "id": SLEEP_UUID, "trace_id": WHOOP_EVENT["trace_id"]}}]]]
    for body in ({**WHOOP_EVENT, "type": "workout.updated"}, {**WHOOP_EVENT, "user_id": 1}):
        raw, headers = _whoop_signed(body)
        assert (await client.post("/webhook/whoop", content=raw, headers=headers)).status_code == 200
    raw, headers = _whoop_signed({"no": "event"})
    assert (await client.post("/webhook/whoop", content=raw, headers=headers)).status_code == 400
    assert len(queued["whoop"]) == 1


async def test_a_broker_down_answers_503(client, db_session, test_user, whoop_on, monkeypatch):
    from app.tasks import official_connectors as tasks

    await _link(db_session, test_user, "whoop")

    def down(*a, **k):
        raise ConnectionError("broker")
    monkeypatch.setattr(tasks.whoop_push, "apply_async", down)
    raw, headers = _whoop_signed(WHOOP_EVENT)
    assert (await client.post("/webhook/whoop", content=raw, headers=headers)).status_code == 503


async def test_the_worker_reads_what_a_push_names_and_never_trusts_a_mismatch(db_session, test_user, oura_on,
                                                                              whoop_on, fake, no_commit):
    from app.tasks import official_connectors as tasks

    oura_conn = await _link(db_session, test_user)
    whoop_conn = await _link(db_session, test_user, "whoop")

    @asynccontextmanager
    async def session():
        yield db_session
    with patch("app.database.get_task_session", session):
        await tasks._push("oura", [{"conn": oura_conn.id, "user": "someone-else",
                                    "item": {"event_type": "update", "object_id": "oura-night-1"}}])
        assert not await _rows(db_session, test_user.id, "Oura")
        await tasks._push("oura", [{"conn": oura_conn.id, "user": OURA_USER,
                                    "item": {"event_type": "update", "object_id": "oura-night-1"}}])
        await tasks._push("whoop", [{"conn": whoop_conn.id, "user": WHOOP_USER,
                                     "item": {"type": "recovery.updated", "id": SLEEP_UUID}}])
    assert ("sleep", D) in await _rows(db_session, test_user.id, "Oura")
    assert ("hrv", D) in await _rows(db_session, test_user.id, "WHOOP")
    assert any(str(c.url).endswith("/v2/usercollection/sleep/oura-night-1") for c in fake.calls)
    assert any(str(c.url).endswith(f"/v2/activity/sleep/{SLEEP_UUID}") for c in fake.calls)
    assert oura_conn.last_push_at is not None and whoop_conn.last_push_at is not None


def test_nothing_runs_once_off(oura_on, whoop_on, monkeypatch):
    from app.tasks import official_connectors as tasks

    ran = []

    async def push(*a):
        ran.append(a)
    monkeypatch.setattr(tasks, "_push", push)
    tasks.oura_push([])
    tasks.whoop_push([])
    assert len(ran) == 2
    monkeypatch.setattr(settings, "OURA_ENABLED", False)
    monkeypatch.setattr(settings, "WHOOP_CLIENT_SECRET", "")
    tasks.oura_push([])
    tasks.whoop_push([])
    assert tasks.oura_sync(1, True) is None and tasks.whoop_sync(1, True) is None and len(ran) == 2


async def test_the_oura_subscriptions_are_made_once_and_renewed_before_they_lapse(oura_on, fake):
    made = await oura.create_webhooks()
    assert [(s["event_type"], s["data_type"]) for s in made] == [("create", "sleep"), ("update", "sleep"),
                                                                 ("delete", "sleep")]
    assert {s["verification_token"] for s in fake.subscriptions} == {"oura-check"}
    assert {s["callback_url"] for s in fake.subscriptions} == {f"{settings.BASE_URL.rstrip('/')}/webhook/oura"}
    assert await oura.create_webhooks() == []  # already there
    assert await oura.renew_webhooks() == 0  # 90 days ahead
    assert await oura.renew_webhooks(now=datetime.now(timezone.utc) + timedelta(days=80)) == 3
    assert fake.renewed == ["sub-1", "sub-2", "sub-3"]


async def test_the_round_pulls_them_when_due_and_sweeps_data_left_without_a_link(db_session, test_user, oura_on,
                                                                                 whoop_on, fake, no_commit):
    from app.tasks import official_connectors as tasks

    await _link(db_session, test_user)
    orphan = User(email="gone@x.fr")
    db_session.add(orphan)
    await db_session.flush()
    db_session.add(HealthMetric(user_id=orphan.id, date=D, metric="sleep", value=400, source="WHOOP"))
    await db_session.flush()

    @asynccontextmanager
    async def session():
        yield db_session
    with patch("app.database.get_task_session", session):
        outcome = await tasks._round()
    assert outcome == {"pulled": 1, "refreshed": 0, "failed": 0}
    assert ("sleep", D) in await _rows(db_session, test_user.id, "Oura")
    assert not await _rows(db_session, orphan.id, "WHOOP")


# ── disconnecting, consent, export, pages ───────────────────────────────────

async def test_disconnecting_revokes_and_deletes_their_data(as_user, db_session, test_user, oura_on, whoop_on, fake):
    oura_conn = await _link(db_session, test_user)
    whoop_conn = await _link(db_session, test_user, "whoop")
    await oura.sync(db_session, oura_conn)
    await whoop.sync(db_session, whoop_conn)
    db_session.add(HealthMetric(user_id=test_user.id, date=D, metric="sleep", value=410, source="COROS"))
    await db_session.flush()
    r = await as_user.post("/connect/oura/disconnect")
    assert r.status_code == 303 and r.headers["location"] == "/settings#official-oura"
    assert fake.revoked == ["oura at-1"]
    assert not await _rows(db_session, test_user.id, "Oura")
    assert not (await db_session.execute(select(HealthSample.id).where(HealthSample.source == "Oura"))).first()
    assert await _rows(db_session, test_user.id, "WHOOP") and await _rows(db_session, test_user.id, "COROS")
    page = (await as_user.get("/settings")).text
    assert "Oura déconnecté. Tes données Oura sont supprimées de PaceForge." in page
    await as_user.post("/connect/whoop/disconnect")
    assert fake.revoked[-1] == "whoop Bearer at-1" and not await _rows(db_session, test_user.id, "WHOOP")
    assert await _rows(db_session, test_user.id, "COROS")  # another source's night stays
    assert (await db_session.execute(select(func.count(OfficialConnection.id)))).scalar() == 0


async def test_withdrawing_the_health_consent_lets_them_go(as_user, db_session, test_user, oura_on, whoop_on, fake):
    conn = await _link(db_session, test_user)
    await _link(db_session, test_user, "whoop")
    await oura.sync(db_session, conn)
    r = await as_user.post("/settings/health-consent/withdraw")
    assert r.status_code == 303
    assert (await db_session.execute(select(func.count(OfficialConnection.id)))).scalar() == 0
    assert sorted(fake.revoked) == ["oura at-1", "whoop Bearer at-1"]
    assert not (await db_session.execute(select(HealthMetric.id).where(HealthMetric.user_id == test_user.id))).first()


async def test_the_export_lists_the_links_never_their_tokens(db_session, test_user, oura_on, whoop_on):
    from app.services import data_export

    await _link(db_session, test_user)
    await _link(db_session, test_user, "whoop")
    links = (await data_export.connections(db_session, test_user))["connexions_officielles"]
    assert [link["provider"] for link in links] == ["oura", "whoop"]
    assert all("token" not in json.dumps(link).lower() or "at-1" not in json.dumps(link) for link in links)
    assert "at-1" not in json.dumps(links, default=str) and "rt-1" not in json.dumps(links, default=str)


async def test_reglages_rows_alike_connect_then_connected_then_to_reconnect(as_user, db_session, test_user, oura_on,
                                                                             whoop_on):
    page = (await as_user.get("/settings")).text
    for provider, name in (("oura", "Oura"), ("whoop", "WHOOP")):
        # every row alike (owner, 16 Dec. 2026): « Non connecté › », « Connecter » inside
        block = page.split(f'<details id="official-{provider}"')[1].split("</details>")[0]
        assert "Non connecté" in block.split("</summary>")[0] and f'href="/connect/{provider}"' in block
        assert f"Connecter {name}</a>" in block
    assert "coach" not in page.split('id="official-oura"')[1].split('id="official-whoop"')[0].lower()
    conn = await _link(db_session, test_user)
    page = (await as_user.get("/settings")).text
    block = page.split('id="official-oura"')[1].split("</details>")[0]
    assert "Dernières données reçues" in block and 'action="/connect/oura/disconnect"' in block
    assert "Tes données Oura seront supprimées de PaceForge." in block
    conn.status, conn.last_error = "reauth", oura.EXPIRED
    await db_session.flush()
    block = (await as_user.get("/settings")).text.split('id="official-oura"')[1].split("</details>")[0]
    assert "Reconnecter Oura" in block and oura.EXPIRED in block
    conn.status, conn.scopes = "active", "daily"
    await db_session.flush()
    block = (await as_user.get("/settings")).text.split('id="official-oura"')[1].split("</details>")[0]
    assert "Oura ne partage pas tes poids" in block


async def test_the_privacy_page_names_them_only_while_active(client, oura_on, monkeypatch):
    page = (await client.get("/privacy")).text
    assert "<strong>Oura</strong> (Ōura Health Oy" in page and "jamais envoyées à une IA" in page
    assert "Données Oura (sommeil" in page and "WHOOP" not in page
    monkeypatch.setattr(settings, "WHOOP_ENABLED", True)
    monkeypatch.setattr(settings, "WHOOP_CLIENT_ID", "whoop-client")
    monkeypatch.setattr(settings, "WHOOP_CLIENT_SECRET", "whoop-secret")
    page = (await client.get("/privacy")).text
    assert "<strong>WHOOP</strong> (Whoop, Inc." in page and "suppriment tes données WHOOP de PaceForge" in page


async def test_the_health_source_choice_offers_them_once_linked(as_user, db_session, test_user, oura_on, whoop_on):
    await _link(db_session, test_user)
    await _link(db_session, test_user, "whoop")
    page = (await as_user.get("/settings")).text
    select_ = page.split('<select id="health_source"')[1].split("</select>")[0]
    assert '<option value="Oura">Oura</option>' in select_ and '<option value="WHOOP">WHOOP</option>' in select_
    assert 'value="COROS"' not in select_
    assert (await as_user.post("/settings", data={"health_source": "WHOOP"})).status_code == 200
    assert test_user.health_source == "WHOOP"
    assert (await as_user.post("/settings", data={"health_source": "Fitbit"})).status_code == 422


def test_the_default_order_and_one_source_per_day():
    from types import SimpleNamespace

    from app.services.health_sources import WATCH_PRIORITY, select_metrics

    assert WATCH_PRIORITY == ("COROS", "Garmin", "Oura", "WHOOP", "Withings", "Polar", "Apple Santé")

    def row(source, metric="sleep", value=400):
        return SimpleNamespace(source=source, date=D, metric=metric, value=value, details={})
    rows = [row("Apple Santé:x"), row("WHOOP"), row("Oura"), row("Oura", "hrv", 40), row("WHOOP", "hrv", 31)]
    chosen = select_metrics(rows)
    assert chosen[D, "sleep"].source == "Oura" and chosen[D, "hrv"].source == "Oura"  # the night's own source
    chosen = select_metrics(rows, "WHOOP")
    assert chosen[D, "sleep"].source == "WHOOP" and chosen[D, "hrv"].source == "WHOOP"


async def test_santé_says_whoops_nights_are_whoops(db_session, test_user):
    from app.services import garmin_data

    _, _, used = await garmin_data.uses_sources(db_session, test_user.id)
    assert not used["nights"]
    db_session.add(HealthMetric(user_id=test_user.id, date=D, metric="sleep", value=400, source="WHOOP"))
    await db_session.flush()
    _, _, used = await garmin_data.uses_sources(db_session, test_user.id)
    assert used["nights"] and used["line"]["line"] == "Données fournies par WHOOP"


async def test_their_nights_never_reach_the_ai(db_session, test_user, monkeypatch):
    from app.services import coaching as co
    from app.services import plan_ai

    state = co.State.__new__(co.State)
    state.clock = type("C", (), {"today": D})()
    state.runs = []
    db_session.add(HealthMetric(user_id=test_user.id, date=D, metric="sleep", value=400, source="Oura"))
    await db_session.flush()
    for allowed in (False, True):  # whatever PLAN_AI_GARMIN_DATA says
        g = await plan_ai.garmin_of(db_session, test_user.id, state, health=True, allowed=allowed)
        assert g.health
    await db_session.execute(sa.delete(HealthMetric).where(HealthMetric.user_id == test_user.id))
    assert not (await plan_ai.garmin_of(db_session, test_user.id, state, health=True, allowed=True)).health


def test_the_url_overrides_take_https_urls_of_known_endpoints_only(monkeypatch):
    monkeypatch.setattr(settings, "OURA_URLS", json.dumps({"sleep": "https://api.ouraring.com/v3/s",
                                                           "token": "http://insecure"}))
    assert oura.urls()["sleep"] == "https://api.ouraring.com/v3/s"
    assert oura.urls()["token"] == "https://api.ouraring.com/oauth/token"
    monkeypatch.setattr(settings, "WHOOP_URLS", "not json")
    assert whoop.urls()["sleep"] == f"{WHOOP_API}/v2/activity/sleep"
