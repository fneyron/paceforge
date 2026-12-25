"""The night's skin temperature (owner, 2026-12-25): its usual range, its part in the night-HR alert, its card, and the
consent asked for it alone. docs/sante-estimates.md › C4."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.connectors import whoop
from app.models.official_connection import OfficialConnection
from app.services import health_consent as hc
from app.services import nights as nt
from app.services import sante
from app.services import sante_today as td
from app.services.health import Daily, store_daily
from tests import test_coros
from tests.test_official_connectors_oura_whoop import whoop_recovery, whoop_sleep
from tests.test_sante_score import _day, _nights, night_rows

as_user, no_commit = test_coros.as_user, test_coros.no_commit
D = date(2026, 10, 8)


def _temp(rows, value=lambda k: 34.0 + (k % 3) * 0.1, days=range(0, 30)):
    rows["skin_temp"] = {D - timedelta(days=k): (value(k), {"method": whoop.WHOOP_TEMP}, "WHOOP") for k in days}
    return rows


def _hot_hr(rows):
    for k in (0, 1):
        v, det, src = rows["hr_night"][D - timedelta(days=k)]
        rows["hr_night"][D - timedelta(days=k)] = (v + 15, det, src)
    return rows


def test_whoop_gives_the_skin_temperature_and_never_the_oxygen():
    rows = {r.metric: r for r in whoop.nights([whoop_sleep()], [whoop_recovery()])}
    assert rows["skin_temp"].value == 33.7 and "spo2" not in rows
    odd = whoop_recovery()
    odd["score"]["skin_temp_celsius"] = 0.0
    assert "skin_temp" not in {r.metric for r in whoop.nights([whoop_sleep()], [odd])}


def test_the_usual_range_is_half_a_degree_or_2_sd():
    b = nt.band(_nights(_temp(night_rows(range(0, 30)))), "temp", D)
    assert b["center"] == pytest.approx(34.1)
    assert b["hi"] - b["center"] == pytest.approx(b["center"] - b["lo"]) == pytest.approx(max(0.5, 2 * b["sd"]))


def test_a_warm_skin_adds_to_the_alert_and_never_raises_one():
    hot = lambda k: 35.5 if k < 2 else 34.0 + (k % 3) * 0.1  # noqa: E731
    alone = _day(_temp(night_rows(range(0, 30)), hot))
    assert alone["alert"] is None and alone["score"] == _day(night_rows(range(0, 30)))["score"]
    both = _day(_temp(_hot_hr(night_rows(range(0, 30))), hot))
    assert both["alert"]["temp_up"] is True and both["state"]["text"] == f"{td.ILL} {td.ILL_TEMP}"
    usual = _day(_temp(_hot_hr(night_rows(range(0, 30)))))
    assert usual["alert"]["temp_up"] is False and usual["state"]["text"] == td.ILL
    new = _day(_temp(_hot_hr(night_rows(range(0, 30))), hot, range(0, 3)))
    assert new["alert"]["temp_up"] is None and new["state"]["text"] == td.ILL


def test_the_card_draws_its_range_once_known_and_flags_last_night_only():
    building = sante.temperature_card(_nights(_temp(night_rows(range(0, 30)), days=range(0, 2))), D)
    assert not building["ready"] and building["flag"] is None and building["chart"]["ec"]["v"][-1] == 34.0
    hot = sante.temperature_card(_nights(_temp(night_rows(range(0, 30)), lambda k: 34.0 if k else 35.5)), D)
    assert hot["ready"] and hot["flag"]["text"] == "plus chaude" and hot["chart"]["read"][0].startswith("35,5")
    past = sante.temperature_card(_nights(_temp(night_rows(range(0, 30)), lambda k: 34.0 if k != 1 else 35.5,
                                                range(1, 30))), D)
    assert past["flag"] is None  # last night was not measured
    assert sante.temperature_card(_nights(night_rows(range(0, 30))), D) is None


async def _stored(db, user):
    rows = [Daily("skin_temp", D, 34.1, {}), Daily("resp_night", D, 15.0, {})]
    return set((await store_daily(db, user.id, rows, "WHOOP"))["by_metric"])


async def test_only_the_temperature_waits_for_the_new_consent(as_user, db_session, test_user, no_commit, monkeypatch):
    queued = []
    monkeypatch.setattr("app.routers.sante._queue_backfill", lambda provider, conn_id: queued.append(provider))
    test_user.health_consent_version = hc.PREVIOUS_VERSION
    await db_session.flush()
    assert hc.given(test_user) and await _stored(db_session, test_user) == {"resp_night"}
    assert "more-card-title" not in (await as_user.get("/sante")).text  # nothing linked measures it
    db_session.add(OfficialConnection(user_id=test_user.id, provider="whoop", provider_user_id="7",
                                      access_token_encrypted=b"x", expires_at=datetime.now(timezone.utc)))
    await db_session.flush()
    page = (await as_user.get("/sante")).text
    assert "more-card-title" in page and "consent-card-title" not in page
    r = await as_user.post("/sante/consentement", data={"next": "/sante", "accept": "0"})
    assert r.status_code == 303 and test_user.health_consent_version == hc.DECLINED and hc.given(test_user)
    assert "more-card-title" not in (await as_user.get("/sante")).text  # asked once
    assert await _stored(db_session, test_user) == {"resp_night"}
    assert (await as_user.get("/sante/consentement")).status_code == 200  # still there to change one's mind
    await as_user.post("/sante/consentement", data={"next": "/sante", "accept": "1"})
    assert hc.current(test_user) and await _stored(db_session, test_user) == {"skin_temp", "resp_night"}
    assert queued == ["whoop"]  # its nights read again


async def test_refusing_says_nothing_of_an_account_that_never_consented(as_user, db_session, test_user, no_commit):
    test_user.health_consent_at = test_user.health_consent_version = None
    await db_session.flush()
    r = await as_user.post("/sante/consentement", data={"next": "/sante", "accept": "0"})
    assert r.status_code == 400 and not hc.given(test_user)
