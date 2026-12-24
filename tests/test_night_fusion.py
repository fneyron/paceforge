"""Every device's nights merged into one (services/night_fusion; owner, 24 Dec 2026)."""
import math
import random
from datetime import date, datetime, timedelta

import pytest

from app.models.health import HealthMetric
from app.services import night_fusion as nf
from app.services import nights as nt
from app.services import sante
from app.services.health import HRV_METHOD, WHOOP_HRV_METHOD

D = date(2026, 12, 24)


def _night(source, k, hrv=None, hr=None, asleep=450, start="23:00", hours=8.0, resp=None, stages=None, **det):
    """One device's rows for the night waking on D − k."""
    day = D - timedelta(days=k)
    a = datetime.fromisoformat(f"{day - timedelta(days=1)}T{start}")
    b = a + timedelta(hours=hours)
    window = {"main_start": a.isoformat(timespec="minutes"), "main_end": b.isoformat(timespec="minutes"),
              "timeline": False, **({"stages": stages} if stages else {}), **det}
    rows = [HealthMetric(date=day, metric="sleep", value=asleep, source=source, details=window)]
    method = WHOOP_HRV_METHOD if source == "WHOOP" else HRV_METHOD
    for metric, value, m in (("hrv", hrv, method), ("hr_night", hr, "x"), ("resp_night", resp, "x")):
        if value is not None:
            rows.append(HealthMetric(date=day, metric=metric, value=value, source=source, details={"method": m}))
    return rows


def _coros(days, seed=1):
    rng = random.Random(seed)
    return [r for k in days for r in _night("COROS", k, hrv=73 * math.exp(rng.gauss(0, 0.11)), hr=40.5 + rng.gauss(0, 1.8))]


def _assess(rows, d=D):
    return sante._assess(nt.build_nights(nf.fuse(rows, d), d), [], [], d)


def test_the_first_night_of_a_new_device_has_a_score():
    """The owner's morning of 24 Dec 2026: 60 COROS nights, a few missing, the last one on WHOOP alone. It read « Pas
    de score ce matin : dernière nuit mesurée par une autre montre que d'habitude »."""
    rows = _coros([k for k in range(2, 70) if k not in (3, 5, 6, 7)]) + _night("WHOOP", 0, hrv=66.4, asleep=537)
    day = _assess(rows)
    assert day["score"]["value"] is not None and day["score"]["missing"] is None
    assert day["trends"]["hrv"]["source"] == "COROS + WHOOP" and day["trends"]["hrv"]["last"]
    assert day["tst24"] == 537


def test_one_device_reads_exactly_as_stored():
    rows = _coros(range(30))
    got = nf.fuse(rows, D)
    for r in rows:
        assert got[r.metric][r.date] == (r.value, r.details, "COROS")


def test_an_offset_is_learnt_from_the_nights_two_devices_share():
    """WHOOP reads 15 % lower than COROS on 20 shared nights: its later nights come back to COROS's scale, and the
    doubt left is small. With one shared night, only part of the gap is taken for an offset."""
    rng = random.Random(3)
    ln = {k: math.log(70) + rng.gauss(0, 0.1) for k in range(60)}
    coros = {D - timedelta(days=k): v for k, v in ln.items() if k >= 10}
    whoop = {D - timedelta(days=k): v + math.log(0.85) for k, v in ln.items() if k < 30}
    ref, found = nf.offsets({"COROS": coros, "WHOOP": whoop}, "hrv", D)
    assert ref == "COROS" and found["COROS"] == (0.0, 0.0)
    shift, sd = found["WHOOP"]
    assert shift == pytest.approx(math.log(0.85), abs=0.02) and sd < 0.03
    one = nf.offsets({"COROS": coros, "WHOOP": {d: v for d, v in whoop.items() if d == D - timedelta(days=12)}}, "hrv", D)
    assert math.log(0.85) < one[1]["WHOOP"][0] < 0 and one[1]["WHOOP"][1] > 0.05


def test_a_week_judged_never_sets_its_own_scale():
    """A new device alone for 5 low nights: they stay low, none of it is taken for the device's offset."""
    coros = {D - timedelta(days=k): math.log(70) for k in range(6, 60)}
    whoop = {D - timedelta(days=k): math.log(45) for k in range(5)}
    assert nf.offsets({"COROS": coros, "WHOOP": whoop}, "hrv", D)[1]["WHOOP"] == (0.0, nf.TAU["hrv"])


def test_a_new_device_widens_the_threshold_until_its_scale_is_known():
    """The athlete unchanged, a device that reads 10 % lower takes over: its first week is not read as fatigue."""
    rows = _coros(range(7, 70)) + [r for k in range(7) for r in _night("WHOOP", k, hrv=66)]
    t = _assess(rows)["trends"]["hrv"]
    plain = nt.threshold(range(0, -7, -1), t["baseline"]["n"])
    assert plain < t["T"] <= nt.T_MAX and t["status"] == "in"
    # a deep, lasting drop is still said
    low = _coros(range(7, 70)) + [r for k in range(7) for r in _night("WHOOP", k, hrv=45)]
    assert _assess(low)["trends"]["hrv"]["status"] == "below"


def test_an_unknown_scale_never_fires_the_illness_alert():
    high = [r for k in (0, 1) for r in _night("WHOOP", k, hr=52)]
    assert _assess(_coros(range(2, 70)) + high)["alert"] is None
    same = [r for k in (0, 1) for r in _night("COROS", k, hr=52)]
    assert _assess(_coros(range(2, 70)) + same)["alert"] is not None


def test_a_fragment_an_impossible_value_and_a_phone_copy_are_cleaned():
    """COROS taken off after 2 h, a 0 bpm, and the phone's copy of the COROS night: only what is sound is merged."""
    rows = (_night("COROS", 0, hrv=120, hr=55, asleep=110, hours=2) + _night("WHOOP", 0, hrv=66, asleep=470)
            + _night("Withings", 0, hr=0))
    got = nf.fuse(rows, D)
    assert got["hrv"][D][0] == 66 and got["sleep"][D][0] == 460  # WHOOP's 470 and Withings's 450
    assert "hr_night" not in got
    phone = _night("Apple Santé:" + "a" * 64, 0, hr=60)
    for r in phone:
        r.details = {**r.details, "writer": "COROS"}
    assert nf.fuse(_night("COROS", 0, hr=42) + phone, D)["hr_night"][D][0] == 42


def test_three_devices_leave_the_odd_one_out():
    rows = _night("COROS", 0, hrv=70) + _night("Oura", 0, hrv=72) + _night("WHOOP", 0, hrv=150)
    value, det, source = nf.fuse(rows, D)["hrv"][D]
    assert 70 < value < 73 and det["devices"] == "COROS + Oura" and source == "COROS + Oura + WHOOP"


def test_the_sleep_is_the_devices_mean_with_stages_that_add_up():
    rows = (_night("COROS", 0, asleep=440, stages={"light": 240, "deep": 100, "rem": 100, "awake": 20})
            + _night("WHOOP", 0, asleep=460, stages={"light": 230, "deep": 120, "rem": 110, "awake": 10}))
    n = nt.build_nights(nf.fuse(rows, D), D)[D]
    assert n.asleep == 450 and n.stages["awake"] == 15 and n.source_of("tst24") == "COROS + WHOOP"
    assert abs(n.stages["light"] + n.stages["deep"] + n.stages["rem"] - 450) <= 1


def test_a_nap_two_devices_saw_counts_once_and_one_only_one_saw_counts():
    def nap(source, a, b, m):
        return HealthMetric(date=D, metric="nap", value=m, source=source,
                            details={"windows": [[f"{D}T{a}", f"{D}T{b}"]]})
    rows = _night("COROS", 0) + _night("WHOOP", 0) + [
        nap("COROS", "13:00", "13:40", 35), nap("WHOOP", "13:05", "13:45", 38), ]
    assert nt.build_nights(nf.fuse(rows, D), D)[D].nap_min == 35
    rows = _night("COROS", 0) + _night("WHOOP", 0) + [nap("WHOOP", "13:05", "13:45", 38)]
    assert nt.build_nights(nf.fuse(rows, D), D)[D].nap_min == 38


def test_an_apple_sdnn_history_gives_way_to_an_rmssd_worn_this_week():
    apple = [HealthMetric(date=D - timedelta(days=k), metric="hrv", value=50, source="Apple Santé:x",
                          details={"method": "apple_sleep_sdnn_v1"}) for k in range(1, 40)]
    nights = nt.build_nights(nf.fuse(apple + _night("WHOOP", 0, hrv=66), D), D)
    assert nt.mean_source(nights, "hrv", D) == "WHOOP"
    assert nights[D - timedelta(days=1)].hrv_source == "Apple Santé:x (SDNN sommeil)"  # never on the RMSSD's scale


async def test_the_page_gives_the_score_and_no_longer_speaks_of_another_watch(db_session, test_user):
    for r in _coros(range(1, 70)) + _night("WHOOP", 0, hrv=66.4, asleep=537):
        r.user_id = test_user.id
        db_session.add(r)
    await db_session.flush()
    page = await sante.health_page(db_session, test_user.id, today=D)
    assert page["dials"][1]["value"] != "—" and page["vfc"]["measurement"]["is_current"]
    assert "autre montre" not in str(page)
    assert "COROS + WHOOP" in str(page["explanations"]) and page["providers"] == ["COROS", "WHOOP"]
