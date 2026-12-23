"""Polar's nights and day's heart rate (app.connectors.polar_accesslink; docs/official-connectors.md › « Polar : nuits
et FC du jour »): the consent to health data first, a night's rows exactly as stored (stages, the HRV and its statistic,
the night's heart rate, the respiration), the day's heart rate weighted by time, the webhook's health events, a push,
a refusal of Polar's.

The payloads follow AccessLink v3's published specification (www.polar.com/accesslink-api/swagger.yaml, read 23 Dec
2026) with invented values: replace them with a real night once a Polar device is linked."""
import hashlib
import hmac
import json
import math
import statistics
from datetime import date, datetime, time, timedelta, timezone

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.config import settings
from app.connectors import base, polar_accesslink as polar
from app.crypto import encrypt_secret
from app.dependencies import get_current_user
from app.models import OfficialConnection, User
from app.models.health import HealthMetric, HealthSample
from app.services.health import HRV_METHOD

API = "https://www.polaraccesslink.com/v3"
USER = "475"
D = datetime.now(timezone.utc).date() - timedelta(days=2)  # the night's wake-up day, inside every read
START = datetime.combine(D - timedelta(days=1), time(23, 10, 7))
END = datetime.combine(D, time(6, 40, 7))
# the hypnogram: 10 min awake, light, deep, a gap Polar could not read, light, REM, 40 min awake
STATES = {"23:10": 0, "23:20": 2, "23:50": 3, "00:20": 4, "01:50": 5, "02:00": 3, "04:00": 1, "06:00": 0}


def _clock(minutes: int) -> str:
    return (START + timedelta(minutes=minutes)).strftime("%H:%M")


def _asleep(minutes: int) -> bool:
    return 10 <= minutes < 160 or 170 <= minutes < 410


HR = {m: (80 if not _asleep(m) else 50 + m % 7) for m in range(2, 450, 5)}
HRV = {m: 40 + m % 11 for m in range(32, 270, 5)}  # four hours from 30 minutes after falling asleep


def night(**over) -> dict:
    return {"polar_user": f"{API}/users/{USER}", "date": D.isoformat(), "device_id": "1111AAAA",
            "sleep_start_time": f"{START.isoformat()}+01:00", "sleep_end_time": f"{END.isoformat()}+01:00",
            "light_sleep": 180 * 60, "deep_sleep": 90 * 60, "rem_sleep": 120 * 60, "unrecognized_sleep_stage": 600,
            "total_interruption_duration": 50 * 60, "sleep_score": 80, "hypnogram": STATES,
            "heart_rate_samples": {_clock(m): v for m, v in HR.items()}, **over}


def recharge(**over) -> dict:
    return {"date": D.isoformat(), "heart_rate_avg": 51, "heart_rate_variability_avg": 99, "breathing_rate_avg": 14.1,
            "ans_charge": 2.0, "hrv_samples": {_clock(m): v for m, v in HRV.items()}, **over}


def day_of_hr(day: date) -> dict:
    """An hour at 60 every 5 minutes, then ten minutes at 150 every 10 seconds."""
    samples = [{"heart_rate": 60, "sample_time": f"08:{m:02d}:00"} for m in range(0, 60, 5)]
    samples += [{"heart_rate": 150, "sample_time": f"09:{m:02d}:{s:02d}"} for m in range(10) for s in range(0, 60, 10)]
    return {"date": day.isoformat(), "heart_rate_samples": samples}


class Fake:
    def __init__(self):
        self.paths: list[str] = []
        self.nights, self.recharges = [night()], [recharge()]
        self.health_status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = str(request.url).split("?")[0].removeprefix(API)
        self.paths.append(path)
        assert request.method == "GET" and request.headers["authorization"] == "Bearer polar-at"
        if path == "/exercises":
            return httpx.Response(200, json=[])
        if self.health_status != 200:
            return httpx.Response(self.health_status)
        if path == "/users/sleep":
            return httpx.Response(200, json={"nights": self.nights})
        if path == "/users/nightly-recharge":
            return httpx.Response(200, json={"recharges": self.recharges})
        kind, day = path.removeprefix("/users/").split("/")
        if kind == "continuous-heart-rate":
            return httpx.Response(200, json=day_of_hr(D)) if day == D.isoformat() else httpx.Response(404)
        found = [r for r in {"sleep": self.nights, "nightly-recharge": self.recharges}[kind] if r["date"] == day]
        return httpx.Response(200, json=found[0]) if found else httpx.Response(404)


@pytest.fixture
def fake(monkeypatch) -> Fake:
    f = Fake()
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(f.handler))
    return f


@pytest.fixture(autouse=True)
def on(monkeypatch, db_session):
    for key, value in (("ENABLED", True), ("CLIENT_ID", "polar-client"), ("CLIENT_SECRET", "polar-secret"),
                       ("WEBHOOK_SECRET", "polar-hook-key")):
        monkeypatch.setattr(settings, f"POLAR_ACCESSLINK_{key}", value)
    monkeypatch.setattr(db_session, "commit", db_session.flush)


async def _link(db, user: User) -> OfficialConnection:
    conn = OfficialConnection(user_id=user.id, provider="polar", provider_user_id=USER,
                              access_token_encrypted=encrypt_secret("polar-at"),
                              expires_at=datetime.now(timezone.utc) + timedelta(days=3000), scopes=polar.SCOPE)
    db.add(conn)
    await db.flush()
    return conn


async def _rows(db, user_id: int) -> dict[tuple[str, date], HealthMetric]:
    rows = (await db.execute(select(HealthMetric).where(HealthMetric.user_id == user_id))).scalars().all()
    assert {r.source for r in rows} <= {"Polar"}
    return {(r.metric, r.date): r for r in rows}


async def test_connecting_asks_for_the_health_consent_first(client, db_session, fake):
    newcomer = User(email="new@x.fr", email_verified=True)
    db_session.add(newcomer)
    await db_session.flush()
    client._transport.app.dependency_overrides[get_current_user] = lambda: newcomer
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        r = await c.get("/connect/polar")
        page = await c.get(r.headers["location"])
    assert r.status_code == 303 and r.headers["location"].endswith("next=%2Fconnect%2Fpolar")
    assert page.status_code == 200 and not fake.paths


async def test_a_night_exactly_as_stored(db_session, test_user, fake):
    conn = await _link(db_session, test_user)
    outcome = await polar.run_sync(db_session, conn, backfill=True)
    assert outcome["ok"], outcome
    rows = await _rows(db_session, test_user.id)
    assert set(rows) == {("sleep", D), ("hrv", D), ("hr_night", D), ("resp_night", D), ("hr_day", D)}
    sleep = rows["sleep", D]
    assert sleep.value == 400 and sleep.details == {
        "main_start": f"{START.date()}T23:10", "main_end": f"{D}T06:40", "period": 450, "bedtime": "23:10",
        "wake": "06:40", "timeline": True, "tz": 60, "stages_read": True, "night_filter_v1": True, "via": polar.VIA,
        "stages": {"deep": 90, "light": 180, "rem": 120, "awake": 50}}
    hrv = rows["hrv", D]
    kept = [v for m, v in HRV.items() if _asleep(m)]
    assert hrv.value == round(math.exp(statistics.fmean(math.log(v) for v in kept)), 1)
    assert hrv.details["method"] == HRV_METHOD and hrv.details["n"] == len(kept)
    assert hrv.details["scope"] == "sleep_stages_v1" and hrv.details["excluded_unknown"] == 2
    asleep = [v for m, v in HR.items() if _asleep(m)]
    assert rows["hr_night", D].value == round(statistics.fmean(asleep), 1) and rows["hr_night", D].details["max"] < 80
    assert rows["resp_night", D].value == 14.1
    # 12 x 5 minutes at 60 (the last until 09:00), 9 min 50 at 150 then its last sample's 5 minutes
    assert rows["hr_day", D].value == round((3600 * 60 + 890 * 150) / 4490, 1)
    assert (rows["hr_day", D].details["min"], rows["hr_day", D].details["max"]) == (60, 150)
    stages = (await db_session.execute(select(HealthSample).order_by(HealthSample.start_at))).scalars().all()
    assert [s.kind for s in stages] == ["awake", "core", "deep", "core", "rem", "awake"]
    assert stages[0].start_at == START and stages[-1].end_at == END
    before = len(fake.paths)
    assert (await polar.run_sync(db_session, conn))["ok"]  # again: nothing doubled, three days of heart rate only
    assert set(await _rows(db_session, test_user.id)) == set(rows)
    assert len([p for p in fake.paths[before:] if "continuous" in p]) == polar.RECENT_DAYS


async def test_sante_reads_the_night_as_any_other_source(db_session, test_user, fake):
    from app.services import sante

    await polar.run_sync(db_session, await _link(db_session, test_user), backfill=True)
    page = await sante.health_page(db_session, test_user.id)
    assert page["has_watch_data"] and page["providers"] == ["Polar"]  # the agreement's credit (§3.1.5)
    assert page["dials"][0]["value"]


async def test_a_device_without_stages_and_unreadable_nights():
    bare = night(light_sleep=None, deep_sleep=None, rem_sleep=None, unrecognized_sleep_stage=None, hypnogram=None)
    rows, samples = polar.night_rows(bare, None)
    assert [r.metric for r in rows] == ["sleep", "hr_night"] and rows[0].value == 400 and not samples
    assert "stages" not in rows[0].details and rows[1].details["scope"] == "main_window_v1"
    for bad in (night(sleep_end_time=None), night(sleep_end_time=night()["sleep_start_time"]), {}):
        assert polar.night_rows(bad, recharge()) == ([], [])
    assert polar.day_hr({"date": "x", "heart_rate_samples": day_of_hr(D)["heart_rate_samples"]}) is None
    assert polar.day_hr({"date": D.isoformat(), "heart_rate_samples": [{"heart_rate": 60, "sample_time": "bad"}]}) is None


async def test_without_the_consent_no_health_data_is_even_asked_for(db_session, test_user, fake):
    test_user.health_consent_at = None
    conn = await _link(db_session, test_user)
    assert (await polar.run_sync(db_session, conn, backfill=True))["ok"]
    assert fake.paths == ["/exercises"] and not await _rows(db_session, test_user.id)


async def test_a_consent_missing_at_polar_is_said_and_keeps_the_link(db_session, test_user, fake):
    conn = await _link(db_session, test_user)
    fake.health_status = 403
    outcome = await polar.run_sync(db_session, conn)
    assert outcome == {"ok": False, "error": polar.NO_CONSENT_AT_POLAR} and conn.status == base.ACTIVE


async def test_an_access_withdrawn_at_polar_asks_to_reconnect(db_session, test_user, fake):
    conn = await _link(db_session, test_user)
    fake.health_status = 401
    await polar.run_sync(db_session, conn)
    assert conn.status == base.REAUTH


async def test_health_pushes_are_queued_for_a_consenting_athlete_and_read_their_day(client, db_session, test_user, fake,
                                                                                    monkeypatch):
    from app.tasks import official_connectors as tasks

    queued: list = []
    monkeypatch.setattr(tasks.polar_push, "apply_async", lambda args, **k: queued.append(args))
    conn = await _link(db_session, test_user)

    async def push(**body):
        raw = json.dumps({"user_id": int(USER), "timestamp": "2026-12-23T07:00:00Z", **body}).encode()
        sig = hmac.new(b"polar-hook-key", raw, hashlib.sha256).hexdigest()
        return (await client.post("/webhook/polar", content=raw, headers={"Polar-Webhook-Signature": sig})).status_code

    assert await push(event="SLEEP", date="../users") == 400
    assert await push(event="ACTIVITY_SUMMARY", date=D.isoformat()) == 200 and not queued
    for event in polar.HEALTH_EVENTS:
        assert await push(event=event, date=D.isoformat()) == 200
    items = [q[0][0]["item"] for q in queued]
    assert items == [{"event": e, "date": D.isoformat()} for e in polar.HEALTH_EVENTS]
    await polar.process_push(db_session, conn, items)
    assert sorted(fake.paths) == sorted(f"/users/{k}/{D}" for k in ("sleep", "nightly-recharge", "continuous-heart-rate"))
    assert {m for m, _ in await _rows(db_session, test_user.id)} == {"sleep", "hrv", "hr_night", "resp_night", "hr_day"}
    fake.paths.clear()
    await polar.process_push(db_session, conn, [{"event": "SLEEP", "date": "2020-01-01"}])  # too old: not read
    assert not fake.paths
    test_user.health_consent_at = None
    await db_session.flush()
    assert await push(event="SLEEP", date=D.isoformat()) == 200 and len(queued) == 3
