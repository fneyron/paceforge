"""Santé's larger charts (owner, 2026-12-18: « des radars, nuages, courbes de points, barres »): sante_charts."""
from datetime import date, datetime, timedelta, timezone

from app.services import athlete_profile as ap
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


def test_the_profile_radar_places_each_measured_quality_on_three_levels():
    q = [ap.Quality("vitesse", "Vitesse au-dessus du seuil", ap.FORCE, "190 m"),
         ap.Quality("durabilite", "Endurance", ap.FAIBLESSE, "1,12"),
         ap.Quality("regularite", "Régularité", ap.MOYENNE, "4 séances"),
         ap.Quality("lactate", "Seuils lactate", None, missing="un test")]
    r = ch.profile_radar(ap.Profile(None, q))
    assert [(a["label"], a["v01"]) for a in r["axes"]] == [
        ("Vitesse", 1.0), ("Endurance", 1 / 3), ("Régularité", 2 / 3), ("Lactate", None)]
    assert r["axes"][3]["dot"] is None  # not measured: no point, never a guess
    assert ch.profile_radar(ap.Profile(None, q[:2])) is None
    assert ch.profile_radar(ap.Profile(None, [ap.Quality(k, k, None) for k in "abc"])) is None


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
