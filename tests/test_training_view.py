"""The list of activities (its week headings, its « plus longue que d'habitude » tag) and « FC en footing »
(Santé's card): pure functions on synthetic sessions, then the page itself."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace


from app.services.viz import MOIS_L
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_user
from app.models.activity import Activity
from app.models.route import Route
from app.models.user import User
from app.services import race_prep as rp
from app.services import training_view as tv
from app.services.sante_training import Session

ROOT = Path(__file__).resolve().parent.parent

T = date(2026, 10, 7)  # a Wednesday
NOW = datetime(2026, 10, 7, 12, tzinfo=timezone.utc)


def S(days_ago: int, minutes: float = 60, km: float = 10, dplus: float = 50, hr: float | None = 140,
      sport: str = "Run", i: int = 0, **kw) -> Session:
    day = T - timedelta(days=days_ago)
    start = datetime(day.year, day.month, day.day, 7, 0, tzinfo=timezone.utc) + timedelta(minutes=i)
    return Session(id=kw.pop("id", days_ago * 100 + i), start=start, day=day, sport=sport, minutes=minutes,
                   dplus=dplus, km=km, speed=km * 1000 / (minutes * 60) if km else None, hr=hr,
                   hr_peak=kw.pop("hr_peak", 185), workout_type=kw.pop("workout_type", 0),
                   temp=kw.pop("temp", None), name=kw.pop("name", "Footing"), **kw)


def race(days: int, name: str = "Transjeju 100M", rid: int = 7, km: float = 160, hour: int = 21,
         target: int | None = None, result=None):
    return SimpleNamespace(id=rid, name=name, race_date=(T + timedelta(days=days)).isoformat(), start_hour=hour,
                           start_minute=0, total_distance_km=km, total_elevation_gain=6000, target_time_s=target,
                           sport_type="trail", result_json=result)


def steady(days: int = 200) -> list[Session]:
    """Four outings a week, 1h50 each (7h20 a week), 10 km."""
    return [S(k, minutes=110, km=18, i=k) for k in range(1, days) if (T - timedelta(days=k)).weekday() in (1, 3, 5, 6)]


# ── the longest run of the month ─────────────────────────────────────────────────────────────

def test_a_run_more_than_10_percent_longer_than_the_months_longest_is_a_spike_races_never():
    base = [S(k, km=18, minutes=100, i=k) for k in range(5, 35, 3)]
    since = T - timedelta(days=9)
    assert tv.spikes(base + [S(1, km=19.5, minutes=110)], since) == []  # +8 %
    sp = tv.spikes(base + [S(1, km=22, minutes=125, id=1)], since)
    assert [s.id for s, _ in sp] == [1] and round((sp[0][1] - 1) * 100) == 22
    assert tv.spikes(base + [S(1, km=40, minutes=300, workout_type=1)], since) == []  # a race on Strava
    # an ultra neither marked on Strava nor planned in the app (a COROS import: no workout_type) is a race too: an
    # effort of 6 h or more is marked ◆, never flagged (OWN-2 / OWN-C: from the activity alone, no Route read)
    ultra = S(5, km=150, minutes=935, elapsed=1013, workout_type=None, id=9, name="Ultra du Mont")
    assert tv.spikes(base + [ultra], since) == [] and tv.is_race(ultra)
    assert tv.spikes(base + [S(1, km=40, minutes=300)], since)  # 5 h, not a race: flagged, whatever the plan
    assert tv.spikes(base + [S(1, km=40, sport="Ride", minutes=90)], since) == []  # runs only
    new = [S(k, km=5 + k % 3, minutes=40, i=k) for k in range(1, 20)]  # 3 weeks of history: nothing to compare with
    assert tv.spikes(new, T - timedelta(days=30)) == []


# ── FC en footing ────────────────────────────────────────────────────────

def easy(days_ago: int, hr: float, temp: float | None = None, i: int = 0) -> Session:
    return S(days_ago, minutes=60, km=10, dplus=40, hr=hr, temp=temp, i=i, id=50_000 + days_ago * 10 + i)


def test_easy_pace_hr_dots_hollow_hot_runs_and_a_band_from_the_28_days_before():
    runs = [easy(k, 140 + (k % 3) - 1) for k in range(3, 200, 4)] + [easy(6, 150, temp=29, i=1)]
    c = tv.footing(runs, T, 185)
    d = json.loads(c["data"].replace("<\\/", "</"))
    assert c["pace"] == "6:00/km" and not c["flagged"] and c["line"] is None
    hot = [p for p in c["dots"] if p["hot"]]
    assert len(hot) == 1
    i = next(k for k, r in enumerate(d["r"]) if "journée chaude" in r[2])
    assert d["r"][i][1] == "150 bpm" and "d'habitude 137–143" in d["r"][i][2]
    assert d["h"][i] == {"href": f"/activity/{50_000 + 6 * 10 + 1}", "label": "Ouvrir la sortie"}
    assert c["trend_line"] and not c["band"]  # the rolling normal is a line now (owner, 2026-11-19), the band gone


def test_easy_pace_hr_is_flagged_after_two_runs_3_bpm_above():
    runs = [easy(k, 140) for k in range(10, 200, 3)]
    assert not tv.footing(runs + [easy(2, 144)], T, 185)["flagged"]  # one run
    c = tv.footing(runs + [easy(5, 144), easy(2, 146)], T, 185)
    assert c["flagged"] and c["line"] == ("Tes 2 dernières sorties faciles : cœur plus haut que d'habitude, à la même "
                                          "allure.")
    assert not tv.footing(runs + [easy(5, 144), easy(2, 142)], T, 185)["flagged"]  # +2: within the band
    assert not tv.footing(runs + [easy(5, 150, temp=30), easy(2, 150, temp=30)], T, 185)["flagged"]  # hot
    assert tv.footing([easy(k, 140) for k in range(3, 17, 3)], T, 185) is None  # under 6 runs (H)
    # 6 runs in 6 weeks draw the line; 8 spread over a year with 1 in the last 6 weeks do not (row 16)
    assert tv.footing([easy(k, 140) for k in range(3, 20, 3)], T, 185) is not None
    assert tv.footing([easy(k, 140) for k in (3, 60, 100, 150, 200, 250, 300, 350)], T, 185) is None


def test_easy_pace_hr_leads_with_the_normal_and_its_change_since_the_chart_began():
    """« FC à allure comparable, je comprends pas trop » (2026-11-07), « le graphique de forme n'est pas très clair »
    (2026-11-19): the chart leads with today's normal and the change its own line shows since its first normal (the
    word once said 8 weeks under a 6-month chart), named by the 3 bpm edge (H)."""
    since = "depuis " + MOIS_L[(T - timedelta(days=tv.EASY_DAYS - 1)).month - 1]
    older = [easy(k, 146) for k in range(31, 200, 3)]
    t = tv.footing(older + [easy(k, 141) for k in range(1, 30, 3)], T, 185)["trend"]
    assert (t["value"], t["word"]) == ("141\u202fbpm", "en progrès")
    assert t["line"] == t["status"] == f"\u22125\u202fbpm {since} · en progrès"
    t = tv.footing([easy(k, 140) for k in range(1, 200, 3)], T, 185)["trend"]
    assert (t["word"], t["line"]) == ("stable", f"stable {since}")
    t = tv.footing([easy(k, 141) for k in range(31, 200, 3)] + [easy(k, 143) for k in range(1, 30, 3)], T, 185)
    assert t["trend"]["line"] == f"+2\u202fbpm {since} · stable"  # under 3 bpm: stable, the change said
    t = tv.footing([easy(k, 140) for k in range(31, 200, 3)] + [easy(k, 145) for k in range(1, 30, 3)], T, 185)["trend"]
    assert t["line"] == f"+5\u202fbpm {since} · en hausse" and t["word"] == "en hausse"
    young = tv.footing([easy(k, 140) for k in range(1, 21, 3)], T, 185)  # a line of under 4 weeks: no change said
    assert young["trend"]["status"] is None and young["trend"]["line"] == "ces 4 dernières semaines"
    assert "La ligne suit ta FC habituelle" in young["help"] and young["pace"] in young["help"]


# ── the page ────────────────────────────────────────────────────────────────

async def _add_runs(db: AsyncSession, user: User, today: date, n: int = 140):
    user.max_heart_rate = 190  # explicit fixture reference, no invented default
    for k in range(1, n):
        d = today - timedelta(days=k)
        if d.weekday() not in (1, 3, 5, 6):
            continue
        start = datetime(d.year, d.month, d.day, 6, 0, tzinfo=timezone.utc)
        db.add(Activity(user_id=user.id, strava_activity_id=880_000 + k, sport_type="Run", name=f"Footing {k}",
                        start_date=start, distance=10_000, moving_time=3600, elapsed_time=3700,
                        total_elevation_gain=40, average_speed=10_000 / 3600, average_heartrate=140 + k % 3,
                        max_heartrate=185, raw_data={"utc_offset": 7200}))
    await db.flush()


async def test_a_week_heading_prints_its_totals(client: AsyncClient, db_session: AsyncSession, test_user: User):
    """L-F11 / UX9: 2 runs of 8 990 s (a 50 s remainder: 4h59m40s) and 2 400.6 m D+: « 5h00 », « 60 km »,
    « +2 401 m ». The heading is the only place a week's totals are printed: no chart above the list (owner, 23 Dec
    2026: « supprime les doublons »)."""
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user  # type: ignore[attr-defined]
    today = datetime.now(timezone.utc).date()
    await _add_runs(db_session, test_user, today - timedelta(days=21), n=120)  # weeks before for the average
    last_monday = today - timedelta(days=today.weekday() + 7)
    for i, day in enumerate((last_monday, last_monday + timedelta(days=2))):
        db_session.add(Activity(user_id=test_user.id, strava_activity_id=990_000 + i, sport_type="TrailRun",
                                name=f"Long {i}", start_date=datetime(day.year, day.month, day.day, 6,
                                                                      tzinfo=timezone.utc),
                                distance=30_000, moving_time=8990, elapsed_time=9000, total_elevation_gain=1200.3,
                                average_speed=30_000 / 8990, raw_data={"utc_offset": 7200}))
    await db_session.flush()
    html = (await client.get("/activities")).text
    heading = re.search(r'<section id="week-' + last_monday.isoformat() + r'">.*?<p class="pf-label[^>]*>(.*?)</p>',
                        html, re.S).group(1)
    heading = re.sub(r"[ \n]+", " ", re.sub(r"<[^>]+>", "", heading)).strip()
    assert heading == "5h00 · 60 km · +2\u202f401\u202fm"
    assert 'id="semaines"' not in html and "pf-viz-data" not in html


async def test_one_activites_load_reads_the_athletes_clock_once(client: AsyncClient, db_session: AsyncSession,
                                                                test_user: User, monkeypatch):
    """The page resolves the athlete's clock once (sante_training.athlete_clock, Santé's) and passes it to the 7 /
    28 days, the list and the spikes (the second back-end review, 2026-10-14: without a zone set, one
    load read the activities' offsets four times, 23 statements against 15)."""
    from app.services import sante_training as st

    calls = []
    real = st.athlete_clock

    async def counted(*a, **k):
        calls.append(a[1])
        return await real(*a, **k)
    monkeypatch.setattr(st, "athlete_clock", counted)
    await _add_runs(db_session, test_user, datetime.now(timezone.utc).date() - timedelta(days=3), n=12)
    html = await _week_page(client, db_session, test_user)
    assert 'id="activity-list"' in html and calls == [test_user.id]
    calls.clear()
    await _week_page(client, db_session, test_user, "/activities?sport=run")
    assert calls == [test_user.id]


async def test_the_races_are_read_without_their_course(db_session: AsyncSession, test_user: User):
    """R1: Activités, Santé and the race page list the races without loading
    the course, plan or weather JSON (≈ 1 MB a 100-mile course)."""
    from sqlalchemy import inspect

    db_session.add(Route(user_id=test_user.id, name="UTMB", total_distance_km=171, race_date="2026-08-28",
                         course_json={"points": [[0, 0]] * 10}, sport_type="trail"))
    await db_session.flush()
    db_session.expunge_all()
    [r] = await rp.load_races(db_session, test_user.id, date(2026, 10, 7))
    unloaded = inspect(r).unloaded
    assert {"course_json", "weather_json", "live_json"} <= unloaded
    assert r.name == "UTMB" and rp.race_day(r) == date(2026, 8, 28) and "result_json" not in unloaded


def test_the_spike_is_a_tag_on_its_row_never_a_mark_on_the_chart():
    """v4.3: the single-run spike (> 10 % longer, on distance, than the longest of the 30 days before it; never a
    race nor an effort of 6 h or more: Frandsen 2025) leaves the chart: the run's row in the list says « plus
    longue que d'habitude »."""
    ss = steady() + [S(2, minutes=150, km=26, id=3)]  # +44 % on the 30-day longest (18 km)
    ss += [S(40, minutes=300, km=40, dplus=2400, id=4, workout_type=1, name="Trail des Crêtes")]  # a Strava race
    assert [s.id for s, _ in tv.spikes(ss, T - timedelta(days=60))] == [3]
    assert tv.SPIKE_TAG == "plus longue que d'habitude"
    assert not hasattr(tv, "a1_line")
    row = (ROOT / "app/templates/partials/activity_row.html").read_text()
    assert ("{% if spikes and activity.id in spikes %}<span class=\"pf-item-flag\">plus longue que d'habitude</span>"
            "{% endif %}") in row


def test_an_ultra_is_never_a_spike_nor_a_recovery_line():
    """v4.1 (owner: « ce ne doit pas être redondant »): no « Récupération après ta sortie … » (Santé's), no
    « Affûtage pour … » (the race page's); an unflagged ultra is an outing of its week like any other."""
    ss = steady()
    ultra = S(5, minutes=935, km=160, dplus=6000, id=77, workout_type=None, elapsed=1013, name="Transjeju 100M")
    assert tv.spikes(ss + [ultra], T - timedelta(days=9)) == [] and tv.is_race(ultra)
    assert not hasattr(tv, "fond_fatigue")


async def _week_page(client, db_session, user, url="/activities"):
    client._transport.app.dependency_overrides[get_current_user] = lambda: user  # type: ignore[attr-defined]
    return (await client.get(url)).text


async def test_the_spike_tag_is_on_its_row(client: AsyncClient, db_session: AsyncSession, test_user: User):
    """The list: the run more than 10 % longer than the longest of its 30 days says « plus longue que
    d'habitude » under its date; the others nothing."""
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user  # type: ignore[attr-defined]
    today = datetime.now(timezone.utc).date()
    await _add_runs(db_session, test_user, today - timedelta(days=3), n=60)  # 10 km runs
    d = today - timedelta(days=1)
    db_session.add(Activity(user_id=test_user.id, strava_activity_id=880_999, sport_type="Run", name="Grande sortie",
                            start_date=datetime(d.year, d.month, d.day, 6, tzinfo=timezone.utc), distance=14_000,
                            moving_time=5000, elapsed_time=5100, total_elevation_gain=40, average_speed=2.8,
                            average_heartrate=141, max_heartrate=185, raw_data={"utc_offset": 7200}))
    await db_session.flush()
    html = (await client.get("/activities")).text
    rows = re.findall(r'<a href="/activity/\d+"\s+id="activity-row-\d+".*?</a>', html, re.S)
    tagged = [r for r in rows if "plus longue que d'habitude" in r]
    assert len(tagged) == 1 and "Grande sortie" in tagged[0]
    assert '<span class="pf-item-flag">plus longue que d\'habitude</span>' in tagged[0]
    assert "▲" not in html
