"""Android's nights (Health Connect) follow the iPhone's path: reduced, stored under their own source, merged with every
other device's (owner, 24 Dec 2026: « les données qui viennent de toutes les apps »)."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models.health import HealthMetric
from app.services import apple_nights, night_fusion, nights
from app.services.health import HRV_METHOD, hrv_same_scale
from app.services.night_measurements import series_source
from app.services.sante import health_page, providers
from app.services.viz import source_label
from tests.test_apple_nights import packet
from tests.test_mobile import bearer, paired

SOURCE = "Health Connect:" + "a" * 64


def night(**changes):
    p = packet()
    rmssd = p.pop("hrv_sdnn")
    return {**p, "source_name": "com.google.android.apps.fitness", "hrv_rmssd": rmssd, **changes}


async def test_an_android_night_is_stored_and_read_as_an_rmssd(client, db_session, test_user):
    account, _ = await paired(client, test_user, platform="android")
    p = night()
    answer = await client.post("/api/mobile/nights", json=p, headers=bearer(account["token"]))
    assert answer.status_code == 200, answer.text
    rows = {r.metric: r for r in (await db_session.scalars(select(HealthMetric))).all()}
    assert {r.source for r in rows.values()} == {SOURCE} and set(rows) == {"sleep", "hr_night", "hrv", "resp_night"}
    assert rows["hrv"].details["method"] == apple_nights.RMSSD_METHOD and rows["hrv"].value == pytest.approx(40)
    day = date.fromisoformat(p["date"])
    read = await nights.read_rows(db_session, test_user.id, day, day, ("sleep", "hrv", "hr_night"), lambda r: True)
    assert read["hrv"][day][0] == pytest.approx(40) and read["hr_night"][day][0] == 50
    page = await health_page(db_session, test_user.id, day)
    assert page["has_data"] and page["providers"] == ["Health Connect"]


async def test_each_phone_sends_its_own_hrv(client, test_user):
    android, _ = await paired(client, test_user, platform="android")
    assert (await client.post("/api/mobile/nights", json=packet(), headers=bearer(android["token"]))).status_code == 422
    both = night(hrv_sdnn=packet()["hrv_sdnn"])
    assert (await client.post("/api/mobile/nights", json=both, headers=bearer(android["token"]))).status_code == 422


def test_its_names_never_show_the_digest_nor_say_sdnn():
    series = series_source(SOURCE, {}, "hrv")
    assert "SDNN" not in series and source_label(series) == "Health Connect"
    assert providers([SOURCE]) == ["Health Connect"]
    d = date(2026, 12, 24)
    assert hrv_same_scale({d: 40.0, d - timedelta(days=1): 41.0}, {d: SOURCE, d - timedelta(days=1): "COROS"}).keys() == {
        d, d - timedelta(days=1)}, "both are RMSSD"


def _row(metric, value, source, d, **details):
    return HealthMetric(user_id=1, date=d, metric=metric, value=value, source=source, details=details)


def test_the_phone_copy_of_a_linked_watch_goes_and_another_device_is_merged():
    d = date(2026, 12, 24)
    window = dict(main_start=datetime(2026, 12, 23, 23).isoformat(), main_end=datetime(2026, 12, 24, 7).isoformat())
    direct = [_row("sleep", 450, "COROS", d, **window), _row("hrv", 60, "COROS", d, method=HRV_METHOD)]

    def phone(writer):
        return [_row("sleep", 430, SOURCE, d, writer=writer, **window),
                _row("hrv", 70, SOURCE, d, writer=writer, method=apple_nights.RMSSD_METHOD)]

    assert night_fusion.fuse(direct + phone("com.yf.smart.coros.dist"), d)["hrv"][d][0] == 60
    merged = night_fusion.fuse(direct + phone("com.fitbit.FitbitMobile"), d)["hrv"][d]
    assert 60 < merged[0] < 70 and merged[1]["devices"] == "COROS + Health Connect"
