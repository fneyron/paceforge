"""Santé's larger charts (owner, 2026-12-18: « des radars, nuages, courbes de points, barres »): sante_charts."""
from datetime import date, datetime, timedelta, timezone

from app.services import sante_charts as ch
from app.services.sante_training import Session

D = date(2026, 12, 18)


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


def test_the_volume_mean_starts_with_the_first_session_and_needs_four_active_weeks():
    monday = D - timedelta(days=D.weekday())
    runs = [_run(monday - timedelta(weeks=k), 60, sid=k) for k in range(1, 5)]
    assert ch.weeks(runs[:1], D, None)["mean"] is None and ch.weeks(runs[:3], D, None)["ec"]["mean"] is None
    assert ch.weeks(runs, D, None)["ec"]["mean"] == 60  # not 4 h spread over 11 weeks
    assert ch.weeks([*runs, _run(monday - timedelta(weeks=8), 60, sid=9)], D, None)["ec"]["mean"] == round(300 / 8)


def test_the_phase_ring_shares_its_circle_by_minutes_and_skips_empty_phases():
    parts = [{"key": "light", "name": "Léger", "min": 240, "hm": "4h00"},
             {"key": "deep", "name": "Profond", "min": 120, "hm": "2h00"},
             {"key": "rem", "name": "Paradoxal", "min": 120, "hm": "2h00"},
             {"key": "awake", "name": "Éveil", "min": 0, "hm": "0 min"}]
    d = ch.donut({"parts": parts})
    assert [(a["key"], a["pct"]) for a in d["arcs"]] == [("light", 50), ("deep", 25), ("rem", 25)]
    assert d["arcs"][1]["offset"] == f"{-d['c'] / 2:.2f}"
    assert ch.donut({"parts": []}) is None and ch.donut(None) is None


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
    trend = {"mean": {d: 58.0 for d in nights}, "watch": {d: "COROS" for d in nights}, "bad": "below"}
    return nights, hrv_days, trend, sessions


def test_the_month_aligns_sleep_hrv_and_training_on_the_same_30_days_today_last(monkeypatch):
    nights, hrv_days, trend, sessions = _fused(monkeypatch, lambda d: 450)
    ec = ch.orbit(nights, hrv_days, trend, sessions, D)["ec"]
    for key in ("labels", "ticks", "sleep", "hrv", "mean", "lo", "hi", "side", "load", "sleep_hm", "load_hm"):
        assert len(ec[key]) == 30, key
    assert ec["ticks"][-1] == f"{D.day}/{D.month}" and ec["sleep"][-1] == 7.5 and ec["sleep_hm"][-1] == "7h30"
    # the last night (54) is under the band, its week (58) is not: the VFC card's mean is what is judged
    assert ec["hrv"][-1] == 54.0 and set(ec["side"]) == {"in"} and ec["bad"] == "below"
    assert sum(bool(m) for m in ec["load"]) == 10 and ec["load_hm"].count(None) == 20
    assert ch.orbit({}, {}, ch.hrv_trend(None), [], D) is None


def test_insights_compare_the_athlete_s_own_nights_and_stay_quiet_under_a_small_gap(monkeypatch):
    nights, hrv_days, trend, sessions = _fused(monkeypatch, lambda d: 450 if (D - d).days % 2 else 360)
    by = {i["key"]: i for i in ch.insights(nights, hrv_days, trend, sessions, D)}
    assert by["load"]["big"] == "−10 %"  # after a 90-min day, against after a rest day
    assert "sleep" not in by  # sleep and HRV unrelated here: no number said
    assert by["usual"]["big"] == "30/30"  # single low nights are not low days
    low = {**trend, "mean": {d: 50.0 if (D - d).days < 10 else 70.0 for d in nights}}
    by = {i["key"]: i for i in ch.insights(nights, hrv_days, low, sessions, D)}
    assert by["usual"]["big"] == "20/30"  # above the band is fine, as the VFC card draws it
    nights, hrv_days, trend, sessions = _fused(monkeypatch, lambda d: None)
    assert "sleep" not in {i["key"] for i in ch.insights(nights, hrv_days, trend, [], D)}


def test_the_charts_use_the_vendored_echarts_with_its_licence():
    """A real chart library (owner, 2026-12-19: « utilise une vraie bibliothèque »), served from the site like the
    other vendored libraries, its Apache-2.0 licence and NOTICE beside it."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app/static"
    js = (root / "js/sante-charts.js").read_text()
    assert "/static/vendor/echarts-6.1.0-pf.min.js" in js and "cdn" not in js.lower()
    # only the parts the charts use (scripts/web-assets/echarts.mjs): lighter than the full 1.1 MB build
    assert 400_000 < (root / "vendor/echarts-6.1.0-pf.min.js").stat().st_size < 900_000
    assert not (root / "vendor/echarts-6.1.0.min.js").exists()
    licence = (root / "vendor/licenses/echarts-6.1.0.txt").read_text()
    assert "Apache License" in licence and "Apache ECharts" in licence


class _Night(_N):
    def __init__(self, hrv, start=None, end=None, naps=()):
        super().__init__(hrv)
        self.start, self.end, self.naps, self.asleep = start, end, list(naps), 420 if start else None


def test_hrv_stability_is_the_cv_of_ln_rmssd_over_7_nights_against_the_athlete_s_own_usual():
    import math
    import statistics
    nights = {D - timedelta(days=k): _Night(60.0 if k % 2 else 50.0) for k in range(70)}
    week = [math.log(60.0 if k % 2 else 50.0) for k in range(7)]
    s = ch.hrv_stability(nights, D)
    assert s["value"] == round(100 * statistics.stdev(week) / (sum(week) / 7), 2)  # Plews 2012
    assert s["usual"] is not None and s["sub"].startswith("d’habitude")
    nights = {d: _Night(n.hrv) for d, n in list(nights.items())[:4]}  # 4 nights: nothing said
    assert ch.hrv_stability(nights, D) is None


def test_sleep_regularity_is_100_for_the_same_hours_and_drops_when_they_move():
    def night(d, shift=0):
        bed = datetime(d.year, d.month, d.day) - timedelta(hours=1) + timedelta(hours=shift)
        return _Night(55.0, bed, bed + timedelta(hours=8))
    same = {D - timedelta(days=k): night(D - timedelta(days=k)) for k in range(14)}
    assert ch.sleep_regularity(same, D)["value"] == 100
    moving = {D - timedelta(days=k): night(D - timedelta(days=k), 4 * (k % 2)) for k in range(14)}
    # 4 h of 24 differ twice a day (bed and wake): 1 − 8/24 agree → 200 × 2/3 − 100 = 33 (Phillips 2017)
    assert ch.sleep_regularity(moving, D)["value"] == 33
    assert ch.sleep_regularity(dict(list(same.items())[:5]), D) is None  # fewer than 7 pairs


def test_monotony_is_the_week_s_mean_daily_load_over_its_sd_with_rest_days_at_zero():
    import statistics
    sessions = [_run(D - timedelta(days=k), 60, sid=k) for k in (0, 2, 4)]
    load = {s.id: (100.0, True) for s in sessions}
    vals = [100.0, 0, 100.0, 0, 100.0, 0, 0]
    m = ch.monotony(sessions, load, D)
    assert m["value"] == round(sum(vals) / 7 / statistics.pstdev(vals), 2) and m["tone"] == "load"  # Foster 1998
    every = [_run(D - timedelta(days=k), 60, sid=k) for k in range(7)]
    uneven = {s.id: (100.0 + (5 if s.id == 0 else 0), True) for s in every}  # the same day after day
    assert ch.monotony(every, uneven, D)["tone"] == "warn"
    assert ch.monotony(sessions[:2], load, D) is None  # 2 training days: nothing said


def test_the_hypnogram_gives_echarts_its_minutes_lanes_and_even_hours():
    from app.services import viz
    bed = datetime(2026, 12, 18, 23, 0)
    stages = [("core", bed, bed + timedelta(hours=2)), ("deep", bed + timedelta(hours=2), bed + timedelta(hours=3)),
              ("awake", bed + timedelta(hours=3), bed + timedelta(hours=3, minutes=10))]
    ec = viz.timeline(bed, bed + timedelta(hours=3, minutes=10), stages=stages)["ec"]
    assert ec["lanes"] == ["Éveil", "Paradoxal", "Léger", "Profond"]
    assert [s[2:] for s in ec["segs"]] == [[2, "light"], [3, "deep"], [0, "awake"]]
    assert ec["segs"][0][1] - ec["segs"][0][0] == 120
    assert all(int(label[:2]) % 2 == 0 for _, label in ec["ticks"])


def test_sri_counts_a_nap_whatever_day_stores_it_and_monotony_buckets_by_end_day():
    def night(d, naps=()):
        bed = datetime(d.year, d.month, d.day) - timedelta(hours=1)
        return _Night(55.0, bed, bed + timedelta(hours=8), naps)
    days = {D - timedelta(days=k): night(D - timedelta(days=k)) for k in range(14)}
    base = ch.sleep_regularity(days, D)["value"]
    y = D - timedelta(days=1)
    nap = (datetime(y.year, y.month, y.day, 14), datetime(y.year, y.month, y.day, 15), 60)
    days[y] = night(y, [nap])  # an afternoon nap stored under its own day: in the window ending on D
    assert ch.sleep_regularity(days, D)["value"] < base
    late = _run(D - timedelta(days=7), 60, sid=9)  # started at 23:00 7 days ago, ended the next day
    late.start = late.start + timedelta(hours=23)
    late.elapsed = 120
    assert late.end_day == D - timedelta(days=6)
    sessions = [late] + [_run(D - timedelta(days=k), 60, sid=k) for k in (0, 2)]
    m = ch.monotony(sessions, {s.id: (100.0, True) for s in sessions}, D)
    assert m is not None  # 3 training days in the week once counted by their end day


def test_every_santé_card_gives_echarts_its_values_and_the_template_draws_them():
    from pathlib import Path
    from app.services import viz
    days = [D - timedelta(days=k) for k in range(29, -1, -1)]
    vals = [60.0 if k % 5 else None for k in range(30)]
    c = viz.night_card("vfc", days, vals, band=[(55.0, 65.0)] * 30, prov=[False] * 30, mean=[60.0] * 30,
                       unit="ms", unit_long="millisecondes", name="VFC")
    assert c["ec"]["kind"] == "night" and c["ec"]["v"] == vals and len(c["ec"]["lo"]) == 30
    assert c["ec"]["lohi"][0] < 55 < 65 < c["ec"]["lohi"][1] and c["ec"]["ticks"]
    b = viz.day_bars("sommeil-30", days, [420.0] * 30, readouts=[["7h", "", ""]] * 30, arias=[""] * 30)
    assert b["ec"]["kind"] == "bars" and b["ec"]["v"] == [420.0] * 30
    root = Path(__file__).resolve().parents[1]
    macro = (root / "app/templates/partials/_viz.html").read_text()
    assert 'data-ec="viz"' in macro and "{% if card and c.ec %}" in macro  # Santé's cards only (Activités: card=False)
    assert "pfviz:selected" in (root / "app/static/js/pf-viz.js").read_text()


def test_a_chart_left_empty_says_so_and_offers_to_try_again():
    """Owner, 2026-12-21 evening: « de nouveau bug affichage », 30 jours blank under its legend. ECharts is tried
    again for about a minute, and a box still without a drawing shows « Réessayer » rather than a blank card."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app/static"
    js = (root / "js/sante-charts.js").read_text()
    assert "var RETRY = [1000, 3000, 8000, 15000, 30000];" in js
    assert '"Graphique non chargé · Réessayer"' in js and "failed(boxes[i], true)" in js
    assert ".pf-ec-retry {" in (root / "css/interface.css").read_text()


def test_the_charts_are_drawn_again_after_the_apps_refresh():
    """Owner, 2026-12-22, « Pas les graphs »: the app's refresh (refresh.js) puts a new page in and says so with
    pf:refreshed; the charts listened only to the tab events, so 30 jours stayed blank, without « Réessayer »."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app/static/js"
    assert "new CustomEvent('pf:refreshed')" in (root / "refresh.js").read_text()
    assert 'document.addEventListener("pf:refreshed", all);' in (root / "sante-charts.js").read_text()


def test_no_chart_animates_its_entrance():
    # WebKit does not repaint what ECharts' widening clip uncovers: the owner's iPhone kept « 30 jours » in pieces on
    # the first load (2026-12-24)
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "app/static/js/sante-charts.js").read_text()
    base = js[js.index("function base(t)"):js.index("function axisText(t)")]
    assert "animation: false" in base
    assert "animation: true" not in js and "animationDuration" not in js


def test_the_charts_are_drawn_one_by_one_those_on_the_screen_first():
    """Drawn in one go, the page ignored the finger until the last chart (owner, 2026-12-24: « est-ce que c'est
    fluide »)."""
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "app/static/js/sante-charts.js").read_text()
    scan = js[js.index("function scan()"):js.index("window.PFCharts")]
    assert "inOrder(boxes)" in scan and "setTimeout(next, 0)" in scan
    assert "mine !== run" in scan, "a later scan takes over from the one still drawing"


def test_the_month_and_the_vfc_card_draw_one_line_with_one_colour_rule():
    """« La vfc est bonne sur un graph mauvaise sur l’autre ? » (owner, 2026-12-25): the same mean, band and side."""
    from app.services import nights as nt
    from app.services import sante
    nights = {}
    for k in range(80):
        d = D - timedelta(days=k)
        n = nt.Night(day=d)
        n.hrv, n.hr = (90.0 if k % 5 == 0 else 72.0 + k % 3), 45.0
        n.hrv_source = n.hr_source = "COROS"
        nights[d] = n
    card = sante._night_card(nights, "hrv", D, sante._assess(nights, [], [], D))
    ec = ch.orbit(nights, card["by_day"], ch.hrv_trend(card), [], D)["ec"]
    for key in ("mean", "bad", "bridges"):
        assert ec[key] == card["ec"][key], key
    assert ec["hrv"][-1] == 90.0 and ec["side"][-1] != "below"
