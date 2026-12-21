"""Santé › Forme de coureur (services/runner_form): critical speed week after week, and the times it gives."""
from datetime import date, datetime, time, timedelta, timezone

import pytest

from app.models.activity import Activity
from app.models.user import User
from app.services import coaching_pace as cpace
from app.services import runner_form as rf


def test_times_follow_the_published_rules():
    c = cpace.Critical(cs=4.0, d_prime=150.0, points=(), runs=30)  # 4:10 /km
    got = {x["label"]: x["seconds"] for x in rf.times(c)}
    assert got["5 km"] == round((5000 - 150) / 4.0)  # 20:12
    assert got["10 km"] == round((5000 - 150) / 4.0 * 2 ** 1.06)  # Riegel 1981
    m = got["Marathon"]
    share = 42195 / m / 4.0
    assert abs(share - rf.marathon_share(m / 60)) < 0.002, "the time agrees with its own share of CS"
    assert 0.789 <= share <= 0.93
    assert got["5 km"] < got["10 km"] < got["Semi"] < got["Marathon"]


@pytest.mark.parametrize("minutes,share", [(100, 0.93), (150, 0.93), (255, 0.8595), (360, 0.789), (500, 0.789)])
def test_marathon_share(minutes, share):
    assert rf.marathon_share(minutes) == pytest.approx(share, abs=1e-4)


def test_clock_and_pace():
    assert rf.clock(1290) == "21:30" and rf.clock(6000) == "1h40" and rf.pace(4.0) == "4:10"


def _efforts(fast: float) -> list[dict]:
    # 400 m, 800 m and 5 km on the line distance = 150 + cs × t, cs = fast
    return [{"distance": d, "elapsed_time": round((d - 150) / fast)} for d in (400, 800, 5000)]


async def test_card_from_the_runs(db_session):
    user = User(email="r@example.org", email_verified=True, firstname="R", timezone="UTC")
    db_session.add(user)
    await db_session.flush()
    today = date(2026, 12, 20)
    for i in range(160):  # a run every 1-2 days over 23 weeks, getting faster
        day = today - timedelta(days=i)
        if i % 3 == 2:
            continue
        cs = 4.0 - i * 0.002
        db_session.add(Activity(user_id=user.id, strava_activity_id=50000 + i, name="Sortie", sport_type="Run",
                                start_date=datetime.combine(day, time(7), timezone.utc), distance=10000,
                                moving_time=2700, elapsed_time=2700, average_speed=3.7, raw_data={"utc_offset": 0},
                                best_efforts=_efforts(cs)))
    await db_session.flush()
    cpace.forget()
    rf.forget()
    card = await rf.runner_form(db_session, user.id, today, "v1")
    assert card is not None
    assert card["pace"] == "4:10" and card["tone"] == "up" and card["change_text"].startswith("+")
    assert len(card["chart"]["pace"]) == rf.WEEKS and card["chart"]["pace"][-1] == 250
    assert [x["label"] for x in card["times"]] == ["5 km", "10 km", "Semi", "Marathon"]


async def test_no_card_without_enough_runs(db_session):
    user = User(email="s@example.org", email_verified=True, firstname="S", timezone="UTC")
    db_session.add(user)
    await db_session.flush()
    assert await rf.runner_form(db_session, user.id, date(2026, 12, 20), "v") is None


async def test_no_trend_without_an_earlier_estimate(db_session, monkeypatch):
    user = User(email="t@example.org", email_verified=True, firstname="T", timezone="UTC")
    db_session.add(user)
    await db_session.flush()
    today = date(2026, 12, 20)
    now = cpace.Critical(cs=4.0, d_prime=150.0, points=(), runs=30)

    async def only_today(db, user_id, day):
        return now if day == today else None

    monkeypatch.setattr(rf.cpace, "for_athlete", only_today)
    rf.forget()
    card = await rf.runner_form(db_session, user.id, today, "v")
    assert card["change"] is None and card["tone"] == "flat" and "stable" not in card["change_text"]
