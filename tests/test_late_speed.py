"""Santé › Fin de sortie longue (app/services/late_speed.py, docs/fin-de-sortie-longue.md)."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import late_speed as ls

TODAY = date(2026, 12, 21)
REF = 190.0  # HR reference: « Soutenue » from 152 bpm


def easy_then(late, n_easy=18, easy=(330, 140), grade=0.0):
    """18 easy km at 5:30 (99 min), then the `late` km splits: ((seconds, HR), …)."""
    return tuple([(easy[0] / 60, 1.0, easy[1], grade)] * n_easy + [(s / 60, 1.0, hr, grade) for s, hr in late])


def run(splits, day=TODAY - timedelta(days=3), minutes=120, ident=1, **kw):
    base = dict(id=ident, sport="Run", minutes=minutes, day=day, km=22.0, dplus=50.0,
                start=datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc), hr=150, indoor=False,
                feels=12.0, temp=None, splits=splits)
    base.update(kw)
    return SimpleNamespace(**base)


def test_minetti_cost():
    assert ls.FLAT_COST == pytest.approx(3.6)
    assert ls.minetti_cost(0.05) > ls.FLAT_COST > ls.minetti_cost(-0.05)


def test_the_fastest_two_km_after_90_min_run_hard():
    splits = easy_then([(300, 150), (270, 160), (264, 165), (300, 158)])
    speed, hr = ls.late_effort(splits, 0.8 * REF)
    assert speed == pytest.approx(2000 / (270 + 264))  # km 2 and 3 of the end
    assert hr == pytest.approx((270 * 160 + 264 * 165) / (270 + 264))


def test_no_effort_before_90_min_nor_easy():
    # the fast km come before 90 min: nothing after
    early = tuple([(4.5, 1.0, 165, 0.0)] * 4 + [(5.5, 1.0, 140, 0.0)] * 16)
    assert ls.late_effort(early, 0.8 * REF) is None
    # after 90 min but easy (HR under the « Soutenue » floor): not a hard effort
    assert ls.late_effort(easy_then([(320, 145), (318, 148)]), 0.8 * REF) is None


def test_steep_or_ungraded_splits_break_the_effort():
    steep = easy_then([(270, 165)]) + ((270 / 60, 1.0, 165, 0.08),)
    assert ls.late_effort(steep, 0.8 * REF) is None
    ungraded = easy_then([(270, 165), (270, 165)], grade=None)
    assert ls.late_effort(ungraded, 0.8 * REF) is None
    assert ls.late_effort(ungraded, 0.8 * REF, flat_run=True) is not None


def test_grade_adjusted():
    up = easy_then([(300, 165), (300, 165)], grade=0.04)
    flat = easy_then([(300, 165), (300, 165)])
    assert ls.late_effort(up, 0.8 * REF)[0] > ls.late_effort(flat, 0.8 * REF)[0]


def test_measures_and_card():
    runs = [run(easy_then([(s, 165), (s, 165)]), day=TODAY - timedelta(days=70 - 10 * k), ident=k)
            for k, s in enumerate((280, 278, 276, 268, 266, 264))]
    found = ls.measures(runs, REF, lambda day: 4.0)
    assert len(found) == 6 and found[0].share == pytest.approx(100 * (1000 / 280) / 4.0)
    c = ls.card(found)
    assert c["ready"] and c["tone"] == "up" and c["change_text"].startswith("+")
    assert c["share"] == f"{100 * (1000 / 264) / 4.0:.0f}" and len(c["chart"]["share"]) == 6
    assert c["chart"]["days"][-1] == found[-1].day.isoformat()  # each point at its date
    # without an HR reference or a critical speed: nothing
    assert ls.measures(runs, None, lambda day: 4.0) == []
    assert ls.measures(runs, REF, lambda day: None) == []
    assert ls.card([]) == {"ready": False}


def test_few_measures_have_no_trend():
    found = ls.measures([run(easy_then([(270, 165), (270, 165)]))], REF, lambda day: 4.0)
    c = ls.card(found)
    assert c["tone"] == "flat" and c["change_text"] == "1 mesure en 16 semaines"


def test_long_runs_leave_out_short_hot_indoor():
    keep = run(())
    short = run((), minutes=95, ident=2)
    hot = run((), feels=30.0, ident=3)
    indoor = run((), indoor=True, ident=4)
    old = run((), day=TODAY - timedelta(days=200), ident=5)
    assert ls.long_runs([keep, short, hot, indoor, old], TODAY) == [keep]


# ── the page ────────────────────────────────────────────────────────────────

async def test_santé_shows_the_card(client, db_session, test_user, same_today, monkeypatch):
    from app.models.activity import Activity
    from app.services import coaching_pace as cpace
    from app.services import runner_form
    from tests.test_mobile import login

    async def critical(db, user_id, day, **k):
        return cpace.Critical(cs=4.0, d_prime=150.0, points=(), runs=30)

    monkeypatch.setattr(cpace, "for_athlete", critical)
    test_user.max_heart_rate = 190
    for k, late in enumerate((270, 265)):
        day = same_today - timedelta(days=3 + 7 * k)
        laps = [{"distance": 1000, "moving_time": 330, "average_heartrate": 140, "elevation_difference": 0}] * 18
        laps += [{"distance": 1000, "moving_time": late, "average_heartrate": 165, "elevation_difference": 0}] * 2
        db_session.add(Activity(
            user_id=test_user.id, sport_type="Run", name="Longue", strava_activity_id=990 + k,
            start_date=datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8),
            distance=20000.0, moving_time=18 * 330 + 2 * late, elapsed_time=18 * 330 + 2 * late,
            total_elevation_gain=10.0, average_speed=1000 / 320, average_heartrate=145.0, max_heartrate=170.0,
            raw_data={}, splits_metric=laps))
    await db_session.flush()
    runner_form.forget()
    ls.forget()
    login(client, test_user)
    r = await client.get("/sante")
    assert r.status_code == 200 and 'id="fin-sortie-longue"' in r.text
    assert f"{100 * (1000 / 270) / 4.0:.0f} %" in r.text and "2 mesures en 16 semaines" in r.text
