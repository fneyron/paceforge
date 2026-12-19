"""Santé's larger charts (owner, 2026-12-18: « des radars, nuages, courbes de points, barres »): sante_charts."""
from datetime import date, datetime, timedelta, timezone

from app.services import sante_charts as ch
from app.services.sante_training import Session

D = date(2026, 12, 18)


def _page(hrv=1.0, hr=0.8, sleep="96", train="57", train_unit="%"):
    return {"score": {"parts": [{"key": "hrv", "s": hrv}, {"key": "hr", "s": hr}]},
            "dials": [{"key": "sommeil", "value": sleep, "unit": "%"},
                      {"key": "recup", "value": "80", "unit": "%"},
                      {"key": "entrainement", "value": train, "unit": train_unit}]}


def test_the_recovery_radar_reads_the_rings_numbers_and_never_a_new_score():
    r = ch.radar(_page())
    assert [a["label"] for a in r["axes"]] == ["VFC", "FC de nuit", "Sommeil", "Charge"]
    assert [a["value"] for a in r["axes"]] == ["100 %", "80 %", "96 %", "57 %"]
    assert r["axes"][1]["tone"] == "ok" and ch.radar(_page(hr=0.6))["axes"][1]["tone"] == "warn"  # under 70
    assert [x["label"] for x in r["refs"]] == ["ton habituel", "seuil 70"]
    assert r["aria"] == "VFC : 100 % ; FC de nuit : 80 % ; Sommeil : 96 % ; Charge : 57 %"
    # 150 % is the edge: a heavy week stays inside the chart
    assert ch.radar(_page(train="240"))["axes"][3]["v01"] == 1.0
    # without a usual week the Entraînement ring prints a duration: no point on that axis
    no_week = ch.radar(_page(train="1h40", train_unit=None))
    assert no_week["axes"][3]["dot"] is None and no_week["axes"][3]["value"] is None
    # fewer than three signals: no radar
    assert ch.radar({"score": {"parts": []}, "dials": _page()["dials"]}) is None


def _run(day, minutes, hr=None, segs=None, sid=1):
    start = datetime.combine(day, datetime.min.time(), timezone.utc)
    return Session(id=sid, start=start, day=day, sport="Run", minutes=minutes, dplus=0, km=10, speed=3.0, hr=hr,
                   hr_peak=None, workout_type=None, temp=None, segs=segs)


def test_twelve_weeks_split_easy_and_intense_at_80_percent_of_the_max():
    monday = D - timedelta(days=D.weekday())
    sessions = [_run(monday, 60, hr=140, sid=1),  # easy (140 < 152)
                _run(monday - timedelta(weeks=1), 50, segs=((20, 130), (30, 160)), sid=2),  # 30 min intense
                _run(monday - timedelta(weeks=1), 40, hr=170, sid=3),  # all intense
                _run(monday - timedelta(weeks=20), 90, hr=140, sid=4)]  # outside the 12 weeks
    w = ch.weeks(sessions, D, 190)
    assert len(w["bars"]) == 12 and w["bars"][-1]["now"]
    assert w["bars"][-1]["title"] == f"Semaine du lun. {monday.day} déc. : 1h00"
    assert w["bars"][-2]["title"].endswith(": 1h30, dont 1h10 intense")
    assert w["easy"] == round(100 * (1 - 70 / 150)) and w["split"]
    assert ch.weeks(sessions, D, None)["split"] is False and ch.weeks([], D, 190) is None


def test_the_phase_ring_shares_its_circle_by_minutes_and_skips_empty_phases():
    parts = [{"key": "light", "name": "Léger", "min": 240, "hm": "4h00"},
             {"key": "deep", "name": "Profond", "min": 120, "hm": "2h00"},
             {"key": "rem", "name": "Paradoxal", "min": 120, "hm": "2h00"},
             {"key": "awake", "name": "Éveil", "min": 0, "hm": "0 min"}]
    d = ch.donut({"parts": parts})
    assert [(a["key"], a["pct"]) for a in d["arcs"]] == [("light", 50), ("deep", 25), ("rem", 25)]
    assert d["arcs"][1]["offset"] == f"{-d['c'] / 2:.2f}"
    assert ch.donut({"parts": []}) is None and ch.donut(None) is None


def test_the_gauge_places_band_mean_and_dot_and_says_which_side():
    g = ch.gauge(70, 64, (62, 66))
    assert g["side"] == "above" and g["band"]["x"] < g["mean"] < g["band"]["x"] + g["band"]["w"] < g["dot"] <= 100
    assert ch.gauge(64, None, (62, 66))["side"] == "in" and ch.gauge(64, None, (62, 66))["mean"] is None
    assert ch.gauge(None, 64, (62, 66)) is None and ch.gauge(64, 64, None) is None


def test_the_calendar_shades_each_day_by_its_minutes_over_twelve_weeks():
    c = ch.calendar([_run(D, 45, sid=1), _run(D - timedelta(days=1), 100, sid=2),
                     _run(D - timedelta(weeks=20), 60, sid=3)], D)
    by_day = {cell["title"].split(" : ")[0]: cell for cell in c["cells"]}
    assert len(c["cells"]) == 11 * 7 + D.weekday() + 1
    assert [cell["level"] for cell in c["cells"][-2:]] == [4, 2] and c["cells"][-1]["today"]
    assert "2 jours" in c["aria"] and len(by_day) == len(c["cells"])
    assert ch.calendar([_run(D - timedelta(weeks=20), 60)], D) is None


class _N:
    def __init__(self, hrv):
        self.hrv = hrv

    def value(self, k):
        return self.hrv if k == "hrv" else None

    def source_of(self, k):
        return "COROS"


def _fused(monkeypatch, tst):
    """60 nights: a 90-min run every 3rd day; the night after it 10 % lower; `tst(day)` its sleep."""
    from app.services import nights as nt
    monkeypatch.setattr(nt, "night_value", lambda nights, d, metric: tst(d))
    nights, sessions = {}, []
    for k in range(60):
        d = D - timedelta(days=k)
        if k % 3 == 1:
            sessions.append(_run(d, 90, sid=k))
        nights[d] = _N(54.0 if k % 3 == 0 else 60.0)
    hrv_days = {d: (n.hrv, (57.0, 63.0)) for d, n in nights.items()}
    return nights, hrv_days, sessions


def test_the_month_aligns_sleep_hrv_and_training_on_the_same_30_days_today_last(monkeypatch):
    nights, hrv_days, sessions = _fused(monkeypatch, lambda d: 450)
    ec = ch.orbit(nights, hrv_days, sessions, D)["ec"]
    for key in ("labels", "ticks", "sleep", "hrv", "lo", "hi", "side", "load", "sleep_hm", "load_hm"):
        assert len(ec[key]) == 30, key
    assert ec["ticks"][-1] == f"{D.day}/{D.month}" and ec["sleep"][-1] == 7.5 and ec["sleep_hm"][-1] == "7h30"
    assert ec["side"][-1] == "below"  # the VFC card's band, the one the state reads
    assert sum(bool(m) for m in ec["load"]) == 10 and ec["load_hm"].count(None) == 20
    assert ch.orbit({}, {}, [], D) is None


def test_insights_compare_the_athlete_s_own_nights_and_stay_quiet_under_a_small_gap(monkeypatch):
    nights, hrv_days, sessions = _fused(monkeypatch, lambda d: 450 if (D - d).days % 2 else 360)
    by = {i["key"]: i for i in ch.insights(nights, hrv_days, sessions, D)}
    assert by["load"]["big"] == "−10 %"  # after a 90-min day, against after a rest day
    assert "sleep" not in by  # sleep and HRV unrelated here: no number said
    assert by["usual"]["big"] == "20/30"
    nights, hrv_days, sessions = _fused(monkeypatch, lambda d: None)
    assert "sleep" not in {i["key"] for i in ch.insights(nights, hrv_days, [], D)}


def test_the_charts_use_the_vendored_echarts_with_its_licence():
    """A real chart library (owner, 2026-12-19: « utilise une vraie bibliothèque »), served from the site like the
    other vendored libraries, its Apache-2.0 licence and NOTICE beside it."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app/static"
    js = (root / "js/sante-charts.js").read_text()
    assert "/static/vendor/echarts-6.1.0.min.js" in js and "cdn" not in js.lower()
    assert (root / "vendor/echarts-6.1.0.min.js").stat().st_size > 500_000
    licence = (root / "vendor/licenses/echarts-6.1.0.txt").read_text()
    assert "Apache License" in licence and "Apache ECharts" in licence
